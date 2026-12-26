"""Ollama on this computer: what is installed, and reading its streamed answers."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from application.ai_studio.local_models import LocalModel
from contracts.errors import AppError, ValidationError

DEFAULT_ENDPOINT = "http://127.0.0.1:11434/api/chat"
#: A slow machine may take minutes to load a model and read the prompt before the first word.
IDLE_TIMEOUT_S = 900.0
_MIN_CTX, _MAX_CTX, _ANSWER_TOKENS = 8192, 32768, 4000


def num_ctx_for(prompt_chars: int) -> int:
    """Ollama's default window (4k without a large GPU) silently drops the start of a long prompt."""
    needed = prompt_chars // 3 + _ANSWER_TOKENS
    return min(_MAX_CTX, max(_MIN_CTX, -(-needed // 4096) * 4096))


def read_stream(resp: Any, cancelled: Callable[[], bool] = lambda: False) -> Dict[str, Any]:
    """The pieces of a streamed reply as one reply; cancel takes effect between pieces."""
    lines = iter(resp) if hasattr(resp, "__iter__") else iter(resp.read().splitlines())
    text: List[str] = []
    calls: List[Any] = []
    last: Dict[str, Any] = {}
    while True:
        if cancelled():
            raise ValidationError("AI_CANCELLED", "Operation cancelled.")
        raw = next(lines, None)
        if raw is None:
            break
        if not raw.strip():
            continue
        chunk = json.loads(raw)
        if not isinstance(chunk, dict):
            raise ValueError("not a JSON object")
        if chunk.get("error"):
            raise AppError("PROVIDER_HTTP_ERROR", f"Ollama could not answer: {str(chunk['error'])[:200]}")
        message = chunk.get("message") or {}
        text.append(str(message.get("content") or ""))
        calls.extend(message.get("tool_calls") or [])
        last = chunk
        if chunk.get("done"):
            break
    if not last or last.get("done") is False:  # a whole, unstreamed reply has no "done" at all
        raise AppError("PROVIDER_CUT_OFF", "The model on this computer stopped part-way. Try a smaller model or a shorter lesson.")
    message = {"role": "assistant", "content": "".join(text)}
    if calls:
        message["tool_calls"] = calls
    return {**last, "message": message}


def usage_of(data: Dict[str, Any]) -> Dict[str, Any]:
    output, nanos = data.get("eval_count") or 0, data.get("eval_duration") or 0
    return {"input": data.get("prompt_eval_count") or 0, "output": output, "tps": round(output / (nanos / 1e9), 2) if nanos else 0.0}


def _url(endpoint: str, path: str) -> str:
    parsed = urllib.parse.urlparse(endpoint or DEFAULT_ENDPOINT)
    if parsed.scheme == "http" and (parsed.hostname or "").lower() not in {"127.0.0.1", "localhost", "::1"}:
        raise ValidationError("INSECURE_ENDPOINT", "An Ollama on another computer needs https.")
    return f"{parsed.scheme}://{parsed.netloc}{path}"


def _call(url: str, body: Optional[dict], opener: Optional[Callable[..., Any]], timeout_s: float) -> Dict[str, Any]:
    req = urllib.request.Request(
        url, data=None if body is None else json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="GET" if body is None else "POST",
    )
    try:
        with (opener or urllib.request.urlopen)(req, timeout=timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise AppError(
            "LOCAL_MODEL_UNAVAILABLE",
            "Ollama is not running on this computer. Install it from ollama.com and start it, then try again.",
        ) from exc
    return data if isinstance(data, dict) else {}


def list_models(endpoint: str = "", opener: Optional[Callable[..., Any]] = None) -> List[LocalModel]:
    data = _call(_url(endpoint, "/api/tags"), None, opener, 5.0)
    out = []
    for m in data.get("models") or []:
        if not isinstance(m, dict) or not m.get("name"):
            continue
        details = m.get("details") or {}
        out.append(
            LocalModel(
                name=str(m["name"]), size_bytes=int(m.get("size") or 0), parameters=str(details.get("parameter_size") or ""),
                quantization=str(details.get("quantization_level") or ""), remote=bool(m.get("remote_model") or m.get("remote_host")),
            )
        )
    return out


def model_info(name: str, endpoint: str = "", opener: Optional[Callable[..., Any]] = None) -> Tuple[Optional[bool], int]:
    """(can it call tools: None when Ollama does not say, its largest context or 0)."""
    data = _call(_url(endpoint, "/api/show"), {"model": name}, opener, 10.0)
    capabilities = data.get("capabilities")
    tools = ("tools" in capabilities) if isinstance(capabilities, list) else None
    context = next((int(v) for k, v in (data.get("model_info") or {}).items() if k.endswith(".context_length")), 0)
    return tools, context
