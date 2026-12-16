"""AI image generation for slides (network isolated here; nothing runs without consent).

Four services can draw pictures:
* Cloudflare Workers AI (cloudflare): FLUX.1 [schnell] through the REST ``ai/run`` endpoint, with
  the teacher's account ID and API token; free daily allowance, no card needed;
* Pollinations.ai (pollinations): with a saved key, ``GET gen.pollinations.ai/image/{prompt}``
  (Bearer key); without one, the older keyless ``image.pollinations.ai/prompt/{prompt}``, which
  still drew pictures on 2026-12-10 while the new address answered 401 without a key;
* OpenAI (openai_compatible on api.openai.com): POST /v1/images/generations, base64 PNG back;
* Google Gemini (gemini): Imagen through the Generative Language API :predict endpoint.
Anthropic models and local Ollama models do not generate images, so they report that plainly.

The returned bytes are checked to really be a PNG/JPEG before anything is saved. The request
shapes follow each service's public documentation; only Pollinations' keyless request was tried
live from here, so the others report failures plainly rather than hide them.
"""
from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

from application.ai_studio.consent import ConsentToken
from contracts.errors import AppError, PermissionDeniedError, ValidationError
from infrastructure.ai_studio.provider_http import friendly_network_error, urlopen_with_connect_timeout
from infrastructure.ai_studio.secrets_store import SecretStore

OPENAI_IMAGES_URL = "https://api.openai.com/v1/images/generations"
OPENAI_IMAGE_MODEL = "gpt-image-1"
GEMINI_IMAGE_MODEL = "imagen-4.0-generate-001"
GEMINI_PREDICT_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:predict"
CLOUDFLARE_HOST = "api.cloudflare.com"
CLOUDFLARE_IMAGE_MODEL = "@cf/black-forest-labs/flux-1-schnell"
CLOUDFLARE_RUN_URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}"
POLLINATIONS_HOST = "gen.pollinations.ai"
POLLINATIONS_IMAGE_URL = "https://gen.pollinations.ai/image/{prompt}?width=1280&height=720"
POLLINATIONS_FREE_HOST = "image.pollinations.ai"
POLLINATIONS_FREE_URL = "https://image.pollinations.ai/prompt/{prompt}?width=1280&height=720"
POLLINATIONS_MODEL = "pollinations-default"
POLLINATIONS_TIMEOUT_S = 300.0  # free requests queue: one took 120 s on 2026-12-10
MAX_IMAGE_BYTES = 20 * 1024 * 1024

# where each picture service keeps its secrets (Windows Credential Manager entry names)
CLOUDFLARE_TOKEN_KEY = "cloudflare_api_token"
CLOUDFLARE_ACCOUNT_KEY = "cloudflare_account_id"
POLLINATIONS_KEY = "pollinations_api_key"


@dataclass(frozen=True)
class ImageSupport:
    provider_id: str
    supported: bool
    model_id: str
    destination_host: str
    note: str


def image_support(provider_id: str, endpoint: str = "", *, keyed: bool = False) -> ImageSupport:
    """``keyed``: a Pollinations key is saved (it changes which address is used)."""
    pid = (provider_id or "").strip().lower()
    if pid == "openai_compatible":
        host = urllib.parse.urlparse(endpoint).netloc if endpoint else "api.openai.com"
        if host and host != "api.openai.com":
            return ImageSupport(pid, False, "", host, f"Image generation is only wired for api.openai.com, not {host}.")
        return ImageSupport(pid, True, OPENAI_IMAGE_MODEL, "api.openai.com", "OpenAI image model (uses your OpenAI key; billed by OpenAI).")
    if pid == "gemini":
        return ImageSupport(pid, True, GEMINI_IMAGE_MODEL, "generativelanguage.googleapis.com", "Google Imagen (uses your Gemini key; may need a paid tier).")
    if pid == "cloudflare":
        return ImageSupport(pid, True, CLOUDFLARE_IMAGE_MODEL, CLOUDFLARE_HOST, "Cloudflare Workers AI, FLUX.1 schnell (free daily allowance; needs your account ID and an API token).")
    if pid == "pollinations":
        if keyed:
            return ImageSupport(pid, True, POLLINATIONS_MODEL, POLLINATIONS_HOST, "Pollinations.ai with your key.")
        return ImageSupport(pid, True, POLLINATIONS_MODEL, POLLINATIONS_FREE_HOST, "Pollinations.ai, free without a key (its keyless address may stop one day; a key from enter.pollinations.ai then helps). It can be slow or busy.")
    if pid == "anthropic":
        return ImageSupport(pid, False, "", "api.anthropic.com", "Claude models write text, not pictures: pick a picture service (Cloudflare or Pollinations are free).")
    if pid == "ollama_local":
        return ImageSupport(pid, False, "", "localhost", "Local Ollama text models do not draw pictures.")
    return ImageSupport(pid or "local_offline", False, "", "", "Offline mode draws no pictures: pick a picture service, or search free-licensed images.")


def _is_picture(data: bytes) -> bool:
    return data[:8] == b"\x89PNG\r\n\x1a\n" or data[:2] == b"\xff\xd8"


def _fetch(req: urllib.request.Request, *, timeout_s: float, opener: Optional[Callable[..., Any]], limit: int) -> bytes:
    """Send one request; HTTP and network failures become plain messages."""
    if urllib.parse.urlparse(req.full_url).scheme != "https":
        raise ValidationError("INSECURE_ENDPOINT", "Image generation only uses https.")
    try:
        with urlopen_with_connect_timeout(req, read_timeout_s=timeout_s, opener=opener) as resp:
            data = resp.read(limit + 1)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise PermissionDeniedError("PROVIDER_AUTH_FAILED", f"The image service refused the key (HTTP {exc.code}). Check the key, or whether your plan includes images.") from exc
        if exc.code == 402:
            raise AppError("PROVIDER_QUOTA", "The image service wants payment or a top-up (HTTP 402).") from exc
        if exc.code == 429:
            raise AppError("PROVIDER_QUOTA", "Image quota or rate limit reached (HTTP 429).") from exc
        if exc.code == 400:
            raise AppError("IMAGE_REJECTED", "The image service rejected the request (HTTP 400): the prompt may break its content policy, or the model is not available to this key.") from exc
        raise AppError("PROVIDER_HTTP_ERROR", f"The image service returned HTTP {exc.code}.") from exc
    except urllib.error.URLError as exc:
        raise AppError("PROVIDER_UNREACHABLE", friendly_network_error(exc, "the image service")) from exc
    except TimeoutError as exc:
        raise AppError("PROVIDER_TIMEOUT", "The image service did not answer in time.") from exc
    if len(data) > limit:
        raise AppError("PROVIDER_BAD_RESPONSE", "The image service sent back more data than a picture should be.")
    return data


def _post(url: str, headers: Dict[str, str], body: Dict[str, Any], *, timeout_s: float, opener: Optional[Callable[..., Any]]) -> Dict[str, Any]:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json", **headers}, method="POST")
    raw = _fetch(req, timeout_s=timeout_s, opener=opener, limit=4 * MAX_IMAGE_BYTES).decode("utf-8", errors="replace")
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
    support = image_support(provider_id, endpoint, keyed=bool(secrets.get_secret(POLLINATIONS_KEY)))
    if not support.supported:
        raise ValidationError("IMAGES_NOT_SUPPORTED", support.note)
    if consent_token is None or not consent_token.confirmed_by_user:
        raise PermissionDeniedError("EXTERNAL_CONSENT_REQUIRED", "Confirm sending the picture description first.")
    text = " ".join(str(prompt).split())
    if not text:
        raise ValidationError("EMPTY_IMAGE_PROMPT", "Describe the picture first.")
    if support.provider_id == "pollinations":
        key = secrets.get_secret(POLLINATIONS_KEY)
        timeout_s = max(timeout_s, POLLINATIONS_TIMEOUT_S)
        quoted = urllib.parse.quote(text[:1000], safe="")
        url = (POLLINATIONS_IMAGE_URL if key else POLLINATIONS_FREE_URL).format(prompt=quoted)
        headers = {"Accept": "image/*", "User-Agent": "ReplSlide"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        img = _fetch(urllib.request.Request(url, headers=headers, method="GET"), timeout_s=timeout_s, opener=opener, limit=MAX_IMAGE_BYTES)
        if not _is_picture(img):
            raise AppError("IMAGE_EMPTY", "Pollinations answered without a picture (it may be busy, or now need a key from enter.pollinations.ai).")
        return img, support.model_id
    if support.provider_id == "cloudflare":
        token = secrets.get_secret(CLOUDFLARE_TOKEN_KEY)
        account = (secrets.get_secret(CLOUDFLARE_ACCOUNT_KEY) or "").strip()
        if not token or not account:
            raise PermissionDeniedError("MISSING_API_KEY", "Save your Cloudflare account ID and API token first (Picture keys...).")
        if not re.fullmatch(r"[0-9a-fA-F]{32}", account):
            raise ValidationError("BAD_ACCOUNT_ID", "The Cloudflare account ID is 32 letters and digits (0-9, a-f): copy it from the Cloudflare dashboard.")
        data = _post(
            CLOUDFLARE_RUN_URL.format(account=account, model=CLOUDFLARE_IMAGE_MODEL),
            {"Authorization": f"Bearer {token}"},
            {"prompt": text[:2048], "steps": 4},
            timeout_s=timeout_s,
            opener=opener,
        )
        result = data.get("result") if isinstance(data.get("result"), dict) else data
        b64 = str(result.get("image") or "")
    elif support.provider_id == "openai_compatible":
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
