"""Why a provider call failed, in words a teacher can act on, and whether trying again can help."""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Dict, Optional

from contracts.errors import AppError, PermissionDeniedError, ValidationError

#: Statuses where the server says it did not do the work, so sending again cannot bill twice.
RETRY_STATUSES = {429, 500, 502, 503, 504, 529}
MAX_ATTEMPTS = 3
#: Asked to wait longer than this, report it instead of freezing a lesson build.
MAX_WAIT_S = 30.0
_BACKOFF_S = (1.0, 2.0)
#: 429s that keep failing until the account changes.
_NEVER_RETRY_CODES = {"enforced_spend_limit_reached", "insufficient_quota"}
_KEY_LIKE = re.compile(r"\b(?:sk-|gsk_|xai-|AIza)[-_A-Za-z0-9*.]{8,}")


def error_body(exc: Any) -> Dict[str, Any]:
    """The JSON object in an HTTPError's body, or {}."""
    try:
        data = json.loads(exc.read().decode("utf-8", errors="replace"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def reason_of(body: Dict[str, Any], secret: str = "") -> str:
    """The provider's own message (both {"error": "..."} and {"error": {"message": ...}}), with keys masked."""
    error = body.get("error")
    text = error.get("message") if isinstance(error, dict) else error
    text = " ".join(str(text or "").split())
    if secret:
        text = text.replace(secret, "[key]")
    text = _KEY_LIKE.sub("[key]", text)
    return text[:300]


def retry_wait(status: int, headers: Any, body: Dict[str, Any], attempt: int) -> Optional[float]:
    """Seconds to wait before attempt ``attempt + 1``, or None when trying again cannot help."""
    if status not in RETRY_STATUSES or attempt >= MAX_ATTEMPTS:
        return None
    headers = headers or {}
    if str(headers.get("x-should-retry") or "").lower() == "false":
        return None
    error = body.get("error")
    if isinstance(error, dict):
        details = error.get("details")
        code = details.get("error_code") if isinstance(details, dict) else None
        if _NEVER_RETRY_CODES & {str(code), str(error.get("code")), str(error.get("type"))}:
            return None
    try:
        asked = float(headers.get("retry-after"))
    except (TypeError, ValueError):
        return _BACKOFF_S[min(attempt - 1, len(_BACKOFF_S) - 1)]
    return max(asked, 0.0) if asked <= MAX_WAIT_S else None


def wait(seconds: float, *, sleep: Callable[[float], None], cancelled: Callable[[], bool]) -> None:
    """Sleep in short slices so Cancel is answered at once."""
    left = seconds
    while True:
        if cancelled():
            raise ValidationError("AI_CANCELLED", "Operation cancelled.")
        if left <= 0:
            return
        step = min(0.25, left)
        sleep(step)
        left -= step


def http_error(status: int, body: Dict[str, Any], *, model: str, secret: str, attempts: int) -> AppError:
    reason = reason_of(body, secret)
    said = f" It said: {reason}" if reason else ""
    tried = f" Tried {attempts} times." if attempts > 1 else ""
    if status in (401, 403):
        return PermissionDeniedError(
            "PROVIDER_AUTH_FAILED",
            f"Provider authentication failed (HTTP {status}). Check your API key in credential storage."
            + (said if status == 403 else ""),
        )
    if status == 429:
        return AppError(
            "PROVIDER_QUOTA",
            f"Provider rate limit or quota exceeded (HTTP 429).{tried}{said} Retry later or use the offline draft.",
        )
    if status == 404:
        message = f"The provider did not find the model '{model}' or the address (HTTP 404). Check them in AI Studio's settings.{said}"
    elif status == 413:
        message = f"The request was too large for the provider (HTTP 413). Attach fewer or smaller files.{said}"
    elif status >= 500:
        message = f"The provider is busy or having trouble (HTTP {status}).{tried}{said} Try again shortly, or use the offline draft."
    else:
        message = f"The provider could not use this request (HTTP {status}).{said}"
    return AppError("PROVIDER_HTTP_ERROR", message)
