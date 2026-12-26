"""Read each provider's reply: its text, and whether it was cut off, declined or empty."""
from __future__ import annotations

from typing import Any, Dict, Tuple

from contracts.errors import AppError

CUT_OFF = "cut_off"
REFUSED = "refused"

_GEMINI_REFUSALS = {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"}


def _first(items: Any) -> Dict[str, Any]:
    return items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else {}


def openai_reply(data: Dict[str, Any]) -> Tuple[str, str]:
    choice = _first(data.get("choices"))
    message = choice.get("message") or {}
    text = str(message.get("content") or "")
    reason = choice.get("finish_reason")
    if message.get("refusal") or reason == "content_filter":
        return text, REFUSED
    return text, CUT_OFF if reason == "length" else ""


def anthropic_reply(data: Dict[str, Any]) -> Tuple[str, str]:
    blocks = data.get("content") or []
    text = "".join(str(b.get("text", "")) for b in blocks if isinstance(b, dict) and b.get("type", "text") == "text")
    reason = data.get("stop_reason")
    if reason == "refusal":
        return text, REFUSED
    return text, CUT_OFF if reason in ("max_tokens", "model_context_window_exceeded") else ""


def gemini_reply(data: Dict[str, Any]) -> Tuple[str, str]:
    candidate = _first(data.get("candidates"))
    parts = (candidate.get("content") or {}).get("parts") or []
    text = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict) and not p.get("thought"))
    reason = candidate.get("finishReason")
    if reason in _GEMINI_REFUSALS or (data.get("promptFeedback") or {}).get("blockReason"):
        return text, REFUSED
    return text, CUT_OFF if reason == "MAX_TOKENS" else ""


def ollama_reply(data: Dict[str, Any]) -> Tuple[str, str]:
    text = str((data.get("message") or {}).get("content") or "")
    return text, CUT_OFF if data.get("done_reason") == "length" else ""


def checked(reply: Tuple[str, str]) -> str:
    """The reply's text, or a plain-words error saying why there is none worth using."""
    text, problem = reply
    if problem == REFUSED:
        raise AppError("PROVIDER_REFUSED", "The provider declined this request. Rephrase it or use the offline draft.")
    if problem == CUT_OFF:
        raise AppError(
            "PROVIDER_CUT_OFF",
            "The answer was cut off before it finished. Ask for a shorter lesson, attach less, or choose a model with a longer answer.",
        )
    if not text.strip():
        raise AppError("PROVIDER_EMPTY_REPLY", "The provider answered with nothing. Try again, or use the offline draft.")
    return text
