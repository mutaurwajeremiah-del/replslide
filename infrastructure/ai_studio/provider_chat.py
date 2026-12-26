"""Tool calling in each provider's own wire format.

Each dialect turns neutral turns (see application.ai_studio.agent) into a request body and reads
the reply. The model's own turn is always sent back exactly as it came: Claude needs its
thinking blocks and Gemini its thought signatures.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Sequence

from application.ai_studio.agent import ChatReply, ToolCall
from infrastructure.ai_studio.provider_replies import CUT_OFF, REFUSED, anthropic_reply, checked, gemini_reply, ollama_reply, openai_reply


def _count(value: Any) -> int:
    return value if isinstance(value, int) else 0


def _finish(text: str, problem: str, calls: List[ToolCall], raw: Any, used: Sequence[Any]) -> ChatReply:
    """A reply, or the plain-words error for a turn that was cut off, declined or empty."""
    if problem in (CUT_OFF, REFUSED) or not calls:
        checked((text, problem))
    return ChatReply(text=text, calls=calls, raw=raw, input_tokens=_count(used[0]), output_tokens=_count(used[1]))


def _call(number: int, call_id: Any, name: Any, args: Any) -> ToolCall:
    call = ToolCall(id=str(call_id or f"call_{number}"), name=str(name or ""))
    if isinstance(args, str):
        try:
            args = json.loads(args or "{}")
        except (ValueError, RecursionError):
            call.problem = "the arguments were not valid JSON"
            return call
    if isinstance(args, dict):
        call.args = args
    else:
        call.problem = "the arguments were not a JSON object"
    return call


def _functions(tools: Sequence[dict]) -> List[dict]:
    return [{"type": "function", "function": dict(t)} for t in tools]


# -- OpenAI and compatible servers ------------------------------------------------


def openai_body(model: str, system: str, turns: Sequence[dict], tools: Sequence[dict]) -> Dict[str, Any]:
    messages: List[dict] = [{"role": "system", "content": system}]
    for t in turns:
        if t["role"] == "user":
            messages.append({"role": "user", "content": t["text"]})
        elif t["role"] == "assistant":
            messages.append(t["raw"])
        else:
            messages.extend({"role": "tool", "tool_call_id": r["id"], "content": r["content"]} for r in t["results"])
    return {"model": model, "messages": messages, "tools": _functions(tools)}


def openai_chat(data: Dict[str, Any]) -> ChatReply:
    text, problem = openai_reply(data)
    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    calls = [
        _call(i, c.get("id"), (c.get("function") or {}).get("name"), (c.get("function") or {}).get("arguments"))
        for i, c in enumerate(message.get("tool_calls") or [], start=1)
        if isinstance(c, dict)
    ]
    used = data.get("usage") or {}
    return _finish(text, problem, calls, message, (used.get("prompt_tokens"), used.get("completion_tokens")))


# -- Claude -----------------------------------------------------------------------


def anthropic_body(model: str, system: str, turns: Sequence[dict], tools: Sequence[dict]) -> Dict[str, Any]:
    messages: List[dict] = []
    for t in turns:
        if t["role"] == "user":
            messages.append({"role": "user", "content": t["text"]})
        elif t["role"] == "assistant":
            messages.append({"role": "assistant", "content": t["raw"]})
        else:
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "tool_result", "tool_use_id": r["id"], "content": r["content"], "is_error": r["error"]}
                        for r in t["results"]
                    ],
                }
            )
    declared = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools]
    return {"model": model, "max_tokens": 16000, "system": system, "messages": messages, "tools": declared}


def anthropic_chat(data: Dict[str, Any]) -> ChatReply:
    text, problem = anthropic_reply(data)
    content = data.get("content") or []
    blocks = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_use"]
    calls = [_call(i, b.get("id"), b.get("name"), b.get("input")) for i, b in enumerate(blocks, start=1)]
    used = data.get("usage") or {}
    return _finish(text, problem, calls, content, (used.get("input_tokens"), used.get("output_tokens")))


# -- Gemini -----------------------------------------------------------------------


def _plain_schema(node: Any) -> Any:
    """Gemini takes a subset of JSON Schema."""
    if isinstance(node, dict):
        return {k: _plain_schema(v) for k, v in node.items() if k != "additionalProperties"}
    return [_plain_schema(v) for v in node] if isinstance(node, list) else node


def gemini_body(model: str, system: str, turns: Sequence[dict], tools: Sequence[dict]) -> Dict[str, Any]:
    contents: List[dict] = []
    for t in turns:
        if t["role"] == "user":
            contents.append({"role": "user", "parts": [{"text": t["text"]}]})
        elif t["role"] == "assistant":
            contents.append(t["raw"])
        else:
            parts = []
            for r in t["results"]:
                response = {"name": r["name"], "response": {("error" if r["error"] else "result"): r["content"]}}
                if not r["id"].startswith("call_"):  # an id of our own would not be recognised
                    response["id"] = r["id"]
                parts.append({"functionResponse": response})
            contents.append({"role": "user", "parts": parts})
    declared = [{"name": t["name"], "description": t["description"], "parameters": _plain_schema(t["parameters"])} for t in tools]
    return {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents, "tools": [{"functionDeclarations": declared}]}


def gemini_chat(data: Dict[str, Any]) -> ChatReply:
    text, problem = gemini_reply(data)
    candidate = (data.get("candidates") or [{}])[0]
    content = candidate.get("content") or {}
    found = [p["functionCall"] for p in content.get("parts") or [] if isinstance(p, dict) and isinstance(p.get("functionCall"), dict)]
    calls = [_call(i, f.get("id"), f.get("name"), f.get("args") or {}) for i, f in enumerate(found, start=1)]
    used = data.get("usageMetadata") or {}
    return _finish(text, problem, calls, content, (used.get("promptTokenCount"), used.get("candidatesTokenCount")))


# -- Ollama -----------------------------------------------------------------------


def ollama_body(model: str, system: str, turns: Sequence[dict], tools: Sequence[dict]) -> Dict[str, Any]:
    messages: List[dict] = [{"role": "system", "content": system}]
    for t in turns:
        if t["role"] == "user":
            messages.append({"role": "user", "content": t["text"]})
        elif t["role"] == "assistant":
            messages.append(t["raw"])
        else:
            messages.extend({"role": "tool", "tool_name": r["name"], "content": r["content"]} for r in t["results"])
    return {"model": model, "stream": False, "messages": messages, "tools": _functions(tools)}


def ollama_chat(data: Dict[str, Any]) -> ChatReply:
    text, problem = ollama_reply(data)
    message = data.get("message") or {}
    calls = [
        _call(i, "", (c.get("function") or {}).get("name"), (c.get("function") or {}).get("arguments"))
        for i, c in enumerate(message.get("tool_calls") or [], start=1)
        if isinstance(c, dict)
    ]
    return _finish(text, problem, calls, message, (data.get("prompt_eval_count"), data.get("eval_count")))
