"""Free picture services (Cloudflare Workers AI, Pollinations), a separate picture service,
fallbacks, and the API-key-in-the-model-box guard. No network: fake openers only."""
from __future__ import annotations

import base64
import io
import json
import urllib.error

import pytest

from application.ai_studio.consent import ConsentToken
from application.ai_studio.service import PICTURE_SECRET_NAMES, AIStudioService
from contracts.errors import AppError, PermissionDeniedError, ValidationError
from domain.ai_studio.models import StudioRequest, StudioSettings, looks_like_api_key
from infrastructure.ai_studio.image_gen import (
    CLOUDFLARE_ACCOUNT_KEY,
    CLOUDFLARE_IMAGE_MODEL,
    CLOUDFLARE_TOKEN_KEY,
    POLLINATIONS_KEY,
    generate_image,
    image_support,
)
from infrastructure.ai_studio.secrets_store import MemorySecretStore
from infrastructure.powerpoint.pptx_builder import _minimal_png_bytes

PNG = _minimal_png_bytes(320, 180)
ACCOUNT = "0123456789abcdef0123456789abcdef"
TOK = ConsentToken("d", "x", confirmed_by_user=True)


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOpener:
    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        ans = self.answers.pop(0)
        if isinstance(ans, Exception):
            raise ans
        return _Resp(ans)


def _cf_secrets() -> MemorySecretStore:
    sec = MemorySecretStore()
    sec.set_secret(CLOUDFLARE_ACCOUNT_KEY, ACCOUNT)
    sec.set_secret(CLOUDFLARE_TOKEN_KEY, "cf-token")
    return sec


def test_api_key_lookalikes_are_caught_and_model_names_pass() -> None:
    fake_google = "AIza" + "Sy" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7"
    for key in (fake_google, "sk-" + "a1B2" * 10, "gsk_" + "x9Y8" * 8, "a1B2c3D4" * 5):
        assert looks_like_api_key(key)
    for name in ("", "gemini-2.5-flash", "gpt-4o-mini", "claude-sonnet-5-5", "models/gemini-2.0-flash", "llama3.1:8b"):
        assert not looks_like_api_key(name)


def test_settings_round_trip_the_new_choices() -> None:
    s = StudioSettings(image_provider="cloudflare", image_fallback="pollinations", fallback_provider="local_offline")
    back = StudioSettings.from_dict(s.to_dict())
    assert (back.image_provider, back.image_fallback, back.fallback_provider) == ("cloudflare", "pollinations", "local_offline")
    old = StudioSettings.from_dict({"provider_id": "gemini"})  # saved before this change
    assert (old.image_provider, old.image_fallback, old.fallback_provider) == ("same_as_text", "none", "none")


def test_free_services_are_supported_with_their_hosts() -> None:
    cf, po = image_support("cloudflare"), image_support("pollinations")
    assert cf.supported and cf.destination_host == "api.cloudflare.com" and cf.model_id == CLOUDFLARE_IMAGE_MODEL
    assert po.supported and po.destination_host == "image.pollinations.ai"
    assert image_support("pollinations", keyed=True).destination_host == "gen.pollinations.ai"


def test_cloudflare_request_shape_and_answer() -> None:
    sec = _cf_secrets()
    op = FakeOpener(json.dumps({"result": {"image": base64.b64encode(PNG).decode()}, "success": True}).encode())
    data, model = generate_image("cloudflare", "a  grid of arrows", secrets=sec, consent_token=TOK, opener=op)
    assert data == PNG and model == CLOUDFLARE_IMAGE_MODEL
    req = op.requests[0]
    assert req.full_url == f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/ai/run/{CLOUDFLARE_IMAGE_MODEL}"
    assert req.get_header("Authorization") == "Bearer cf-token"
    assert json.loads(req.data) == {"prompt": "a grid of arrows", "steps": 4}


def test_cloudflare_needs_both_secrets_and_a_real_account_id() -> None:
    sec = MemorySecretStore()
    sec.set_secret(CLOUDFLARE_TOKEN_KEY, "cf-token")
    with pytest.raises(PermissionDeniedError):
        generate_image("cloudflare", "grid", secrets=sec, consent_token=TOK, opener=FakeOpener())
    sec.set_secret(CLOUDFLARE_ACCOUNT_KEY, "../../evil")
    with pytest.raises(ValidationError):
        generate_image("cloudflare", "grid", secrets=sec, consent_token=TOK, opener=FakeOpener())


def test_cloudflare_errors_are_plain() -> None:
    err = urllib.error.HTTPError("u", 401, "no", {}, None)
    with pytest.raises(PermissionDeniedError):
        generate_image("cloudflare", "grid", secrets=_cf_secrets(), consent_token=TOK, opener=FakeOpener(err))
    with pytest.raises(AppError):  # an answer without a picture
        generate_image("cloudflare", "grid", secrets=_cf_secrets(), consent_token=TOK, opener=FakeOpener(b'{"result": {}}'))


def test_pollinations_keyless_then_with_key() -> None:
    sec = MemorySecretStore()
    op = FakeOpener(PNG, PNG)
    data, _ = generate_image("pollinations", "matrix & grid / arrows", secrets=sec, consent_token=TOK, opener=op)
    assert data == PNG
    url = op.requests[0].full_url
    assert url.startswith("https://image.pollinations.ai/prompt/matrix%20%26%20grid%20%2F%20arrows?")
    assert op.requests[0].get_method() == "GET" and op.requests[0].get_header("Authorization") is None
    sec.set_secret(POLLINATIONS_KEY, "sk_poll")
    generate_image("pollinations", "grid", secrets=sec, consent_token=TOK, opener=op)
    assert op.requests[1].get_header("Authorization") == "Bearer sk_poll"
    assert op.requests[1].full_url.startswith("https://gen.pollinations.ai/image/grid?")


def test_pollinations_page_instead_of_picture_and_consent() -> None:
    with pytest.raises(AppError):
        generate_image("pollinations", "grid", secrets=MemorySecretStore(), consent_token=TOK, opener=FakeOpener(b"<html>busy</html>"))
    with pytest.raises(PermissionDeniedError):
        generate_image("pollinations", "grid", secrets=MemorySecretStore(), consent_token=None, opener=FakeOpener(PNG))


def test_service_draws_with_the_picture_service_not_the_text_provider(tmp_path) -> None:
    svc = AIStudioService(secrets=MemorySecretStore())
    req = StudioRequest(prompt="x", settings=StudioSettings(provider_id="anthropic", image_provider="pollinations", allow_external_transmission=True))
    assert svc.picture_service(req) == "pollinations" and svc.picture_support(req).supported
    man = svc.image_manifest(req, "a binary tree")
    assert man.destination_host == "image.pollinations.ai"
    path = svc.generate_image(req, "a binary tree", consent_token=ConsentToken(man.digest, "pollinations", confirmed_by_user=True), output_dir=tmp_path, opener=FakeOpener(PNG))
    assert path.exists()
    assert svc.state.extra["images"][0]["provenance"].startswith("AI-generated by pollinations")
    assert [p.provider_id for p in svc.state.provenance if p.artifact_kind == "image"] == ["pollinations"]
    same = StudioRequest(prompt="x", settings=StudioSettings(provider_id="gemini"))
    assert svc.picture_service(same) == "gemini"


def test_picture_and_text_fallbacks() -> None:
    svc = AIStudioService(secrets=MemorySecretStore())
    req = StudioRequest(prompt="x", settings=StudioSettings(provider_id="gemini", model_id="gemini-2.5-flash", endpoint="https://proxy.example/v1",
                                                            image_provider="cloudflare", image_fallback="pollinations", fallback_provider="openai_compatible"))
    assert svc.picture_fallback(req, "cloudflare") == "pollinations"
    assert svc.picture_fallback(req, "pollinations") is None  # no loop
    alt = svc.fallback_request(req)
    assert alt is not None and alt.settings.provider_id == "openai_compatible"
    assert alt.settings.model_id == "" and alt.settings.endpoint == "" and alt.prompt == "x"
    assert svc.fallback_request(alt) is None  # the fallback has no fallback of its own
    assert req.settings.provider_id == "gemini"  # original untouched
    none = StudioRequest(prompt="x", settings=StudioSettings(provider_id="gemini"))
    assert svc.fallback_request(none) is None and svc.picture_fallback(none, "gemini") is None


def test_picture_secrets_are_limited_and_removable() -> None:
    svc = AIStudioService(secrets=MemorySecretStore())
    with pytest.raises(ValueError):
        svc.save_picture_secret("gemini_api_key", "x")
    for name in PICTURE_SECRET_NAMES:
        svc.save_picture_secret(name, f"  v-{name}  ")
        assert svc.has_picture_secret(name)
    assert svc._secrets.get_secret(CLOUDFLARE_TOKEN_KEY) == f"v-{CLOUDFLARE_TOKEN_KEY}"
    svc.save_picture_secret(POLLINATIONS_KEY, "   ")  # blank does not wipe
    assert svc.has_picture_secret(POLLINATIONS_KEY)
    assert set(svc.remove_picture_secrets()) == set(PICTURE_SECRET_NAMES)
    assert not any(svc.has_picture_secret(n) for n in PICTURE_SECRET_NAMES)
