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

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "destination_host": self.destination_host,
            "data_categories": list(self.data_categories),
            "file_names": list(self.file_names),
            "total_bytes": self.total_bytes,
            "digest": self.digest,
            "summary": self.summary,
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
    extra_payload: Optional[Dict[str, Any]] = None,
) -> TransmissionManifest:
    categories = ["prompt", "teaching_settings"]
    if request.attached_files:
        categories.append("attached_file_paths_or_snippets")
    if extra_payload:
        categories.extend(sorted(str(k) for k in extra_payload.keys()))

    serialized = json.dumps(
        {"prompt": request.prompt, "attached": request.attached_files, "extra": extra_payload or {}},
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
        file_names=list(request.attached_files),
        total_bytes=len(serialized),
        digest=digest,
        summary=summary,
    )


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
