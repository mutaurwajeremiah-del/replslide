"""Tests for AI Studio external transmission consent gate, secret store, and provider adapters."""
from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path

import pytest

from application.ai_studio.consent import ConsentGate, ConsentToken, build_transmission_manifest
from application.ai_studio.service import AIStudioService
from contracts.errors import AppError, PermissionDeniedError, TimeoutOrCancelError
from domain.ai_studio.models import StudioRequest, StudioSettings
from infrastructure.ai_studio.provider_http import (
    AnthropicProvider,
    GeminiProvider,
    LocalOfflineProvider,
    OpenAICompatibleProvider,
)
from infrastructure.ai_studio.secrets_store import MemorySecretStore


class _FakeResp:
    def __init__(self, payload: dict) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def test_consent_gate_blocks_disabled_unconfirmed_and_stale_tokens() -> None:
    gate = ConsentGate()
    req = StudioRequest("Prepare lecture on sorting", attached_files=["src/sort.py"])
    manifest = build_transmission_manifest(req, provider_id="openai_compatible", destination_host="api.openai.com")

    with pytest.raises(PermissionDeniedError) as exc1:
        gate.authorize(manifest, allow_external_transmission=False, token=None)
    assert exc1.value.info.code == "EXTERNAL_TRANSMISSION_DISABLED"

    with pytest.raises(PermissionDeniedError) as exc2:
        gate.authorize(manifest, allow_external_transmission=True, token=None)
    assert exc2.value.info.code == "EXTERNAL_CONSENT_REQUIRED"

    stale = ConsentToken(manifest_digest="0000deadbeef", provider_id="openai_compatible", confirmed_by_user=True)
    with pytest.raises(PermissionDeniedError) as exc3:
        gate.authorize(manifest, allow_external_transmission=True, token=stale)
    assert exc3.value.info.code == "EXTERNAL_CONSENT_STALE"

    good = ConsentToken(manifest_digest=manifest.digest, provider_id="openai_compatible", confirmed_by_user=True)
    assert gate.authorize(manifest, allow_external_transmission=True, token=good) == good


def test_local_offline_provider_works_without_network() -> None:
    p = LocalOfflineProvider()
    assert not p.requires_network
    ok, _ = p.health_check()
    assert ok
    res = p.generate_structured(system_prompt="sys", user_prompt="user")
    assert not res.used_network


def test_official_provider_adapters_handle_success_auth_quota_and_timeout() -> None:
    secrets = MemorySecretStore({"openai_api_key": "sk-test-secret", "anthropic_api_key": "ak-test", "gemini_api_key": "gk-test"})
    tok = ConsentToken("d", "openai_compatible", confirmed_by_user=True)

    oa = OpenAICompatibleProvider(
        secrets=secrets,
        opener=lambda _req, timeout=30.0: _FakeResp({"choices": [{"message": {"content": '{"ok": true}'}}]}),
    )
    res = oa.generate_structured(system_prompt="s", user_prompt="u", consent_token=tok)
    assert res.used_network and res.payload["ok"] is True

    ant = AnthropicProvider(
        secrets=secrets,
        opener=lambda _req, timeout=30.0: _FakeResp({"content": [{"text": '{"mode": "ant"}'}]}),
    )
    res_a = ant.generate_structured(system_prompt="s", user_prompt="u", consent_token=ConsentToken("d", "anthropic", True))
    assert res_a.payload["mode"] == "ant"

    gem = GeminiProvider(
        secrets=secrets,
        opener=lambda _req, timeout=30.0: _FakeResp({"candidates": [{"content": {"parts": [{"text": '{"mode": "gem"}'}]}}]}),
    )
    res_g = gem.generate_structured(system_prompt="s", user_prompt="u", consent_token=ConsentToken("d", "gemini", True))
    assert res_g.payload["mode"] == "gem"

    def _raise_401(_req, timeout=30.0):
        raise urllib.error.HTTPError("https://api.openai.com", 401, "Unauthorized", {}, io.BytesIO(b""))

    oa_auth = OpenAICompatibleProvider(secrets=secrets, opener=_raise_401)
    with pytest.raises(PermissionDeniedError) as exc_auth:
        oa_auth.generate_structured(system_prompt="s", user_prompt="u", consent_token=tok)
    assert exc_auth.value.info.code == "PROVIDER_AUTH_FAILED"

    def _raise_429(_req, timeout=30.0):
        raise urllib.error.HTTPError("https://api.openai.com", 429, "Too Many Requests", {}, io.BytesIO(b""))

    oa_quota = OpenAICompatibleProvider(secrets=secrets, opener=_raise_429)
    with pytest.raises(AppError) as exc_q:
        oa_quota.generate_structured(system_prompt="s", user_prompt="u", consent_token=tok)
    assert exc_q.value.info.code == "PROVIDER_QUOTA"

    def _raise_timeout(_req, timeout=30.0):
        raise TimeoutError("timed out")

    oa_to = OpenAICompatibleProvider(secrets=secrets, opener=_raise_timeout)
    with pytest.raises(TimeoutOrCancelError) as exc_to:
        oa_to.generate_structured(system_prompt="s", user_prompt="u", consent_token=tok)
    assert exc_to.value.info.code == "PROVIDER_TIMEOUT"


def test_secrets_are_never_written_to_project_files(tmp_path: Path) -> None:
    secret_val = "sk-super-secret-do-not-leak"
    secrets = MemorySecretStore({"openai_api_key": secret_val})
    svc = AIStudioService(secrets=secrets)
    svc.bind_project(tmp_path)
    req = StudioRequest(
        "Explain binary search",
        settings=StudioSettings(provider_id="local_offline"),
    )
    svc.create_plan(req)
    svc.gather_research(req)
    svc.build_artifacts(output_dir=tmp_path)

    for file in tmp_path.rglob("*"):
        if file.is_file() and file.suffix in (".json", ".md", ".py", ".cpp"):
            assert secret_val not in file.read_text(encoding="utf-8", errors="replace")
