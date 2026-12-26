"""v2.9.2: what happens when a real provider answers badly, slowly or not at all."""
from __future__ import annotations

import io
import json
import urllib.error

import pytest

from application.ai_studio.consent import ConsentToken
from contracts.errors import AppError, TimeoutOrCancelError, ValidationError
from infrastructure.ai_studio.provider_http import (
    AnthropicProvider,
    GeminiProvider,
    OllamaLocalProvider,
    OpenAICompatibleProvider,
)
from infrastructure.ai_studio.secrets_store import MemorySecretStore

KEY = "sk-test-0123456789abcdef"
LESSON = '{"objectives": ["a"]}'
KINDS = ["openai", "anthropic", "gemini", "ollama"]


class _Resp:
    def __init__(self, data):
        self.data = data

    def read(self):
        return json.dumps(self.data).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class _Wire:
    """A stand-in for the network: plays the listed replies in order (the last one repeats) and keeps what was sent."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.sent = []

    def __call__(self, req, timeout=None):
        self.sent.append((req.full_url, dict(req.header_items()), req.data))
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if callable(reply):
            reply = reply()
        if isinstance(reply, BaseException):
            raise reply
        return _Resp(reply)

    def body(self, i=0):
        return json.loads(self.sent[i][2])

    def header(self, name, i=0):
        return {k.lower(): v for k, v in self.sent[i][1].items()}.get(name.lower())


def _http(code, body=None, headers=None):
    def make():
        raw = b"" if body is None else json.dumps(body).encode("utf-8")
        return urllib.error.HTTPError("https://api.example/v1", code, "x", headers or {}, io.BytesIO(raw))

    return make


def _make(kind, wire, **kw):
    if kind == "ollama":
        return OllamaLocalProvider(opener=wire, **kw)
    secrets = MemorySecretStore({"openai_api_key": KEY, "anthropic_api_key": KEY, "gemini_api_key": KEY})
    cls = {"openai": OpenAICompatibleProvider, "anthropic": AnthropicProvider, "gemini": GeminiProvider}[kind]
    return cls(secrets=secrets, opener=wire, **kw)


def _ask(provider, system="Answer as JSON.", **kw):
    token = ConsentToken("d", provider.provider_id, True)
    return provider.generate_structured(system_prompt=system, user_prompt="u", consent_token=token, **kw)


def _reply(kind, text, stop=None):
    if kind == "openai":
        return {"choices": [{"message": {"content": text}, "finish_reason": stop or "stop"}]}
    if kind == "anthropic":
        return {"content": [{"type": "text", "text": text}], "stop_reason": stop or "end_turn"}
    if kind == "gemini":
        return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": stop or "STOP"}]}
    return {"message": {"content": text}, "done": True, "done_reason": stop or "stop"}


# -- what comes back ---------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_a_good_reply_reaches_the_lesson(kind):
    res = _ask(_make(kind, _Wire(_reply(kind, LESSON))))
    assert res.payload["objectives"] == ["a"]


@pytest.mark.parametrize("kind,stop", [("openai", "length"), ("anthropic", "max_tokens"), ("gemini", "MAX_TOKENS"), ("ollama", "length")])
def test_a_cut_off_reply_is_reported(kind, stop):
    with pytest.raises(AppError) as exc:
        _ask(_make(kind, _Wire(_reply(kind, '{"objectives": ["a', stop))))
    assert exc.value.info.code == "PROVIDER_CUT_OFF"
    assert "cut off" in exc.value.info.safe_message


@pytest.mark.parametrize(
    "kind,data",
    [
        ("openai", {"choices": [{"message": {"content": None, "refusal": "I can't help with that."}, "finish_reason": "stop"}]}),
        ("openai", {"choices": [{"message": {"content": ""}, "finish_reason": "content_filter"}]}),
        ("anthropic", {"content": [], "stop_reason": "refusal"}),
        ("gemini", {"candidates": [{"finishReason": "SAFETY"}]}),
        ("gemini", {"promptFeedback": {"blockReason": "SAFETY"}}),
    ],
)
def test_a_declined_request_is_reported(kind, data):
    with pytest.raises(AppError) as exc:
        _ask(_make(kind, _Wire(data)))
    assert exc.value.info.code == "PROVIDER_REFUSED"


@pytest.mark.parametrize("kind", KINDS)
def test_an_empty_reply_is_reported(kind):
    with pytest.raises(AppError) as exc:
        _ask(_make(kind, _Wire(_reply(kind, "   "))))
    assert exc.value.info.code == "PROVIDER_EMPTY_REPLY"


# -- errors say why ----------------------------------------------------------------


@pytest.mark.parametrize(
    "kind,body",
    [
        ("openai", {"error": {"message": "The model `gpt-x` does not exist", "type": "invalid_request_error"}}),
        ("anthropic", {"type": "error", "error": {"type": "not_found_error", "message": "model: claude-x"}}),
        ("gemini", {"error": {"code": 404, "message": "models/gemini-x is not found", "status": "NOT_FOUND"}}),
        ("ollama", {"error": "model 'llama9' not found, try pulling it first"}),
    ],
)
def test_an_error_says_what_the_provider_said(kind, body):
    with pytest.raises(AppError) as exc:
        _ask(_make(kind, _Wire(_http(404, body))))
    said = body["error"] if isinstance(body["error"], str) else body["error"]["message"]
    assert exc.value.info.code == "PROVIDER_HTTP_ERROR"
    assert said in exc.value.info.safe_message


def test_a_key_echoed_back_is_never_shown():
    body = {"error": {"message": f"bad request for key {KEY} (also sk-live-zzzzzzzzzzzz9999)"}}
    with pytest.raises(AppError) as exc:
        _ask(_make("openai", _Wire(_http(400, body))))
    assert KEY not in exc.value.info.safe_message
    assert "sk-live-zzzzzzzzzzzz9999" not in exc.value.info.safe_message


# -- trying again ------------------------------------------------------------------


@pytest.mark.parametrize("status", [429, 500, 502, 503, 529])
def test_a_busy_provider_is_tried_again_with_the_same_bytes(status):
    wire = _Wire(_http(status), _reply("anthropic", LESSON))
    waits: list = []
    res = _ask(_make("anthropic", wire, sleep=waits.append))
    assert res.payload["objectives"] == ["a"]
    assert len(wire.sent) == 2 and sum(waits) > 0
    assert wire.sent[0][2] == wire.sent[1][2]  # exactly what the teacher agreed to send


def test_it_gives_up_after_three_tries_and_says_so():
    wire = _Wire(_http(529))
    with pytest.raises(AppError) as exc:
        _ask(_make("anthropic", wire, sleep=lambda _s: None))
    assert len(wire.sent) == 3
    assert "3 times" in exc.value.info.safe_message


def test_it_waits_as_long_as_the_provider_asks():
    waits: list = []
    wire = _Wire(_http(429, headers={"retry-after": "7"}), _reply("openai", LESSON))
    _ask(_make("openai", wire, sleep=waits.append))
    assert sum(waits) == pytest.approx(7)


@pytest.mark.parametrize(
    "error",
    [
        _http(429, {"type": "error", "error": {"type": "rate_limit_error", "message": "limit", "details": {"error_code": "enforced_spend_limit_reached"}}}),
        _http(429, {"error": {"message": "You exceeded your current quota", "code": "insufficient_quota"}}),
        _http(429, headers={"x-should-retry": "false"}),
        _http(429, headers={"retry-after": "3600"}),
        _http(400, {"error": {"message": "bad"}}),
    ],
    ids=["spend-cap", "no-credit", "told-not-to", "an-hour-away", "bad-request"],
)
def test_it_does_not_retry_what_cannot_succeed(error):
    wire = _Wire(error)
    with pytest.raises(AppError):
        _ask(_make("openai", wire, sleep=lambda _s: None))
    assert len(wire.sent) == 1


def test_a_timeout_is_not_sent_twice():
    wire = _Wire(TimeoutError("timed out"))  # the provider may still be working, and billing
    with pytest.raises(TimeoutOrCancelError):
        _ask(_make("openai", wire, sleep=lambda _s: None))
    assert len(wire.sent) == 1


def test_a_dropped_connection_is_explained_and_not_sent_twice():
    wire = _Wire(ConnectionResetError("reset by peer"))
    with pytest.raises(AppError) as exc:
        _ask(_make("openai", wire, sleep=lambda _s: None))
    assert exc.value.info.code == "PROVIDER_UNREACHABLE"
    assert len(wire.sent) == 1


def test_cancel_stops_the_waiting():
    state = {"cancel": False}
    wire = _Wire(_http(529))
    with pytest.raises(ValidationError) as exc:
        _ask(_make("anthropic", wire, sleep=lambda _s: state.update(cancel=True)), cancelled=lambda: state["cancel"])
    assert exc.value.info.code == "AI_CANCELLED"
    assert len(wire.sent) == 1


# -- what is sent ------------------------------------------------------------------


def test_default_models_are_ones_the_vendors_still_serve():
    openai = _Wire(_reply("openai", LESSON))
    _ask(_make("openai", openai))
    assert openai.body()["model"] == "gpt-6-luna"  # gpt-4o-mini shuts down 2027-01-14
    gemini = _Wire(_reply("gemini", LESSON))
    _ask(_make("gemini", gemini))
    assert "models/gemini-3.5-flash-lite:generateContent" in gemini.sent[0][0]  # 2.5 Flash shut down 2026-12-01


def test_openai_is_not_sent_a_temperature():
    wire = _Wire(_reply("openai", LESSON))
    _ask(_make("openai", wire))
    assert "temperature" not in wire.body()


@pytest.mark.parametrize("model", ["claude-opus-5-6", "claude-sonnet-5-6", "claude-fable-5", "claude-mythos-5-2"])
def test_current_claude_models_ask_for_refusal_fallback(model):
    wire = _Wire(_reply("anthropic", LESSON))
    _ask(_make("anthropic", wire, model_id=model))
    assert wire.body()["fallbacks"] == "default"
    assert wire.header("anthropic-beta") == "server-side-fallback-2026-07-01"


@pytest.mark.parametrize(
    "kind,where",
    [
        ("openai", lambda b: b["response_format"] == {"type": "json_object"}),
        ("gemini", lambda b: b["generationConfig"]["responseMimeType"] == "application/json"),
        ("ollama", lambda b: b["format"] == "json"),
    ],
    ids=["openai", "gemini", "ollama"],
)
def test_a_provider_is_asked_for_json(kind, where):
    wire = _Wire(_reply(kind, LESSON))
    _ask(_make(kind, wire))
    assert where(wire.body())


def test_a_prompt_that_never_mentions_json_is_left_alone():
    wire = _Wire(_reply("openai", "hello"))
    _ask(_make("openai", wire), system="Say hello.")
    assert "response_format" not in wire.body()


def test_another_compatible_server_is_not_sent_openai_only_options():
    wire = _Wire(_reply("openai", LESSON))
    _ask(_make("openai", wire, endpoint="https://proxy.example/v1/chat/completions"))
    assert "response_format" not in wire.body()
