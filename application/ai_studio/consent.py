"""Consent gate and transmission disclosure for ReplSlide AI Studio."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from contracts.errors import PermissionDeniedError
from domain.ai_studio.models import StudioRequest


@dataclass(frozen=True)
class TransmissionManifest:
    provider_id: str
    destination_host: str
    data_categories: List[str]
    file_names: List[str]
    total_bytes: int
    digest: str
    summary: str
    preview: str = ""  # the exact user message that will be sent (shown before consent)
    rules: str = ""  # the teaching skill rules sent with it, as instructions to the model

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "destination_host": self.destination_host,
            "data_categories": list(self.data_categories),
            "file_names": list(self.file_names),
            "total_bytes": self.total_bytes,
            "digest": self.digest,
            "summary": self.summary,
            "preview": self.preview,
        }


@dataclass(frozen=True)
class ConsentToken:
    manifest_digest: str
    provider_id: str
    confirmed_by_user: bool = False


def build_transmission_manifest(
    request: StudioRequest,
    *,
    provider_id: str,
    destination_host: str,
    system_prompt: str = "",
    user_prompt: Optional[str] = None,
    extra_payload: Optional[Dict[str, Any]] = None,
    file_names: Optional[List[str]] = None,
    categories: Optional[List[str]] = None,
    rules: str = "",
) -> TransmissionManifest:
    """Describe exactly what one provider request will send; the digest covers those bytes.

    By default only the request text and lesson settings are sent. Excerpts of files the
    teacher attached are included only when ``file_names`` lists them (the preview shows the
    exact text). Project files, code, handwriting and notes are never included."""
    user = request.prompt if user_prompt is None else user_prompt
    categories = list(categories) if categories else ["teacher request text", "lesson settings (audience, level, duration, approach, language)"]
    if file_names:
        categories.append("excerpts of attached files")
    if extra_payload:
        categories.extend(sorted(str(k) for k in extra_payload.keys()))
    serialized = json.dumps(
        {"system": system_prompt, "user": user, "extra": extra_payload or {}},
        sort_keys=True,
        ensure_ascii=False,
    ).encode("utf-8")
    digest = hashlib.sha256(serialized).hexdigest()[:16]
    summary = (
        f"Send {len(serialized)} bytes ({', '.join(categories)}) "
        f"to provider '{provider_id}' ({destination_host})."
    )
    return TransmissionManifest(
        provider_id=provider_id,
        destination_host=destination_host,
        data_categories=categories,
        file_names=list(file_names or []),
        total_bytes=len(serialized),
        digest=digest,
        summary=summary,
        preview=user,
        rules=rules.strip(),
    )


def shown_before_sending(manifest: TransmissionManifest) -> str:
    """The text behind "Show Details" in the check before sending."""
    message = manifest.preview or "(nothing beyond the categories listed)"
    return f"{message}\n\n--- Sent with it, as instructions to the model ---\n{manifest.rules}" if manifest.rules else message


class ConsentGate:
    """Enforces explicit user confirmation before any outbound external transmission."""

    def authorize(
        self,
        manifest: TransmissionManifest,
        *,
        allow_external_transmission: bool,
        token: Optional[ConsentToken],
    ) -> ConsentToken:
        if not allow_external_transmission:
            raise PermissionDeniedError(
                "EXTERNAL_TRANSMISSION_DISABLED",
                "External AI transmission is disabled in settings. Use the local offline mode or enable transmission explicitly.",
                recovery_action="enable_external_transmission",
            )
        if token is None or not token.confirmed_by_user:
            raise PermissionDeniedError(
                "EXTERNAL_CONSENT_REQUIRED",
                f"User confirmation required before sending data: {manifest.summary}",
                recovery_action="confirm_transmission",
            )
        if token.manifest_digest != manifest.digest or token.provider_id != manifest.provider_id:
            raise PermissionDeniedError(
                "EXTERNAL_CONSENT_STALE",
                "Payload changed after confirmation; please review and confirm the updated transmission.",
                recovery_action="confirm_transmission",
            )
        return token
