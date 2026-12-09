"""AI image generation for slides (network isolated here; nothing runs without consent).

Two providers can draw pictures with the key the teacher already stored:
* OpenAI (openai_compatible on api.openai.com): POST /v1/images/generations, base64 PNG back;
* Google Gemini (gemini): Imagen through the Generative Language API :predict endpoint.
Anthropic models and local Ollama models do not generate images, so they report that plainly.

The returned bytes are checked to really be a PNG/JPEG before anything is saved. The request
shapes follow the providers' public REST documentation; they have not been exercised against
the live services from this code base (no key was available), so failures are reported, not hidden.
"""
from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

from application.ai_studio.consent import ConsentToken
from contracts.errors import AppError, PermissionDeniedError, ValidationError
from infrastructure.ai_studio.secrets_store import SecretStore

OPENAI_IMAGES_URL = "https://api.openai.com/v1/images/generations"
OPENAI_IMAGE_MODEL = "gpt-image-1"
GEMINI_IMAGE_MODEL = "imagen-4.0-generate-001"
GEMINI_PREDICT_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:predict"


@dataclass(frozen=True)
class ImageSupport:
    provider_id: str
    supported: bool
    model_id: str
    destination_host: str
    note: str


def image_support(provider_id: str, endpoint: str = "") -> ImageSupport:
    pid = (provider_id or "").strip().lower()
    if pid == "openai_compatible":
        host = urllib.parse.urlparse(endpoint).netloc if endpoint else "api.openai.com"
        if host and host != "api.openai.com":
            return ImageSupport(pid, False, "", host, f"Image generation is only wired for api.openai.com, not {host}.")
        return ImageSupport(pid, True, OPENAI_IMAGE_MODEL, "api.openai.com", "OpenAI image model (uses your OpenAI key; billed by OpenAI).")
    if pid == "gemini":
        return ImageSupport(pid, True, GEMINI_IMAGE_MODEL, "generativelanguage.googleapis.com", "Google Imagen (uses your Gemini key; may need a paid tier).")
    if pid == "anthropic":
        return ImageSupport(pid, False, "", "api.anthropic.com", "Claude models write text, not pictures: use OpenAI or Gemini for images.")
    if pid == "ollama_local":
        return ImageSupport(pid, False, "", "localhost", "Local Ollama text models do not draw pictures.")
    return ImageSupport(pid or "local_offline", False, "", "", "Offline mode draws no pictures: search free-licensed images instead.")


def _is_picture(data: bytes) -> bool:
    return data[:8] == b"\x89PNG\r\n\x1a\n" or data[:2] == b"\xff\xd8"


def _post(url: str, headers: Dict[str, str], body: Dict[str, Any], *, timeout_s: float, opener: Optional[Callable[..., Any]]) -> Dict[str, Any]:
    if urllib.parse.urlparse(url).scheme != "https":
        raise ValidationError("INSECURE_ENDPOINT", "Image generation only uses https.")
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json", **headers}, method="POST")
    try:
        with (opener or urllib.request.urlopen)(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise PermissionDeniedError("PROVIDER_AUTH_FAILED", f"The image service refused the key (HTTP {exc.code}). Check the key, or whether your plan includes images.") from exc
        if exc.code == 429:
            raise AppError("PROVIDER_QUOTA", "Image quota or rate limit reached (HTTP 429).") from exc
        if exc.code == 400:
            raise AppError("IMAGE_REJECTED", "The image service rejected the request (HTTP 400): the prompt may break its content policy, or the model is not available to this key.") from exc
        raise AppError("PROVIDER_HTTP_ERROR", f"The image service returned HTTP {exc.code}.") from exc
    except urllib.error.URLError as exc:
        raise AppError("PROVIDER_UNREACHABLE", f"Could not reach the image service ({exc.reason}).") from exc
    except TimeoutError as exc:
        raise AppError("PROVIDER_TIMEOUT", "The image service did not answer in time.") from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise AppError("PROVIDER_BAD_RESPONSE", "The image service's reply was not JSON.") from exc
    if not isinstance(data, dict):
        raise AppError("PROVIDER_BAD_RESPONSE", "The image service's reply was not a JSON object.")
    return data


def generate_image(
    provider_id: str,
    prompt: str,
    *,
    secrets: SecretStore,
    consent_token: Optional[ConsentToken],
    endpoint: str = "",
    timeout_s: float = 120.0,
    opener: Optional[Callable[..., Any]] = None,
) -> tuple[bytes, str]:
    """(PNG/JPEG bytes, model id). Raises with a plain message when anything is off."""
    support = image_support(provider_id, endpoint)
    if not support.supported:
        raise ValidationError("IMAGES_NOT_SUPPORTED", support.note)
    if consent_token is None or not consent_token.confirmed_by_user:
        raise PermissionDeniedError("EXTERNAL_CONSENT_REQUIRED", "Confirm sending the picture description first.")
    text = " ".join(str(prompt).split())
    if not text:
        raise ValidationError("EMPTY_IMAGE_PROMPT", "Describe the picture first.")
    if support.provider_id == "openai_compatible":
        key = secrets.get_secret("openai_api_key")
        if not key:
            raise PermissionDeniedError("MISSING_API_KEY", "Save an OpenAI API key first.")
        data = _post(OPENAI_IMAGES_URL, {"Authorization": f"Bearer {key}"}, {"model": OPENAI_IMAGE_MODEL, "prompt": text, "size": "1536x1024", "n": 1}, timeout_s=timeout_s, opener=opener)
        items = data.get("data") or []
        b64 = items[0].get("b64_json", "") if items and isinstance(items[0], dict) else ""
    else:
        key = secrets.get_secret("gemini_api_key")
        if not key:
            raise PermissionDeniedError("MISSING_API_KEY", "Save a Gemini API key first.")
        data = _post(
            GEMINI_PREDICT_URL.format(model=GEMINI_IMAGE_MODEL),
            {"x-goog-api-key": key},
            {"instances": [{"prompt": text}], "parameters": {"sampleCount": 1, "aspectRatio": "16:9"}},
            timeout_s=timeout_s,
            opener=opener,
        )
        preds = data.get("predictions") or []
        b64 = preds[0].get("bytesBase64Encoded", "") if preds and isinstance(preds[0], dict) else ""
    try:
        img = base64.b64decode(b64, validate=True) if b64 else b""
    except (ValueError, TypeError):
        img = b""
    if not _is_picture(img):
        raise AppError("IMAGE_EMPTY", "The image service answered without a picture (it may have refused the prompt).")
    return img, support.model_id
