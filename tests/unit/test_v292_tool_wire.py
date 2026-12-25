"""v2.9.2: tool calling in each provider's own format (no network: a stand-in wire)."""
from __future__ import annotations

import json

import pytest

from application.ai_studio.consent import ConsentToken
from contracts.errors import AppError, PermissionDeniedError
from test_v292_provider_reliability import KEY, _Wire, _http, _make

KINDS = ["openai", "anthropic", "gemini", "ollama"]
TOOL = {
    "name": "add_slide",
    "description": "Add a slide.",
    "parameters": {"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"], "additionalProperties": False},
}


def _calls_reply(kind, arguments=None):
    args = {"title": "Why sort?"} if arguments is None else arguments
    if kind == "openai":
        raw = args if isinstance(args, str) else json.dumps(args)
        message = {"role": "assistant", "content": None, "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "add_slide", "arguments": raw}}]}
        return {"choices": [{"message": message, "finish_reason": "tool_calls"}], "usage": {"prompt_tokens": 11, "completion_tokens": 7}}
    if kind == "anthropic":
        content = [{"type": "thinking", "thinking": "", "signature": "sig"}, {"type": "tool_use", "id": "toolu_1", "name": "add_slide", "input": args}]
        return {"content": content, "stop_reason": "tool_use", "usage": {"input_tokens": 11, "output_tokens": 7}}
    if kind == "gemini":
        parts = [{"functionCall": {"name": "add_slide", "args": args, "id": "fc1"}, "thoughtSignature": "abc"}]
        return {"candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": "STOP"}], "usageMetadata": {"promptTokenCount": 11, "candidatesTokenCount": 7}}
    message = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "add_slide", "arguments": args}}]}
    return {"message": message, "done": True, "done_reason": "stop", "prompt_eval_count": 11, "eval_count": 7}


def _chat(provider, messages, **kw):
    token = ConsentToken("d", provider.provider_id, True)
    return provider.chat(system="You edit lessons.", messages=messages, tools=[TOOL], consent_token=token, **kw)


def _sent(wire, i=-1):
    return json.loads(wire.sent[i][2])


USER = [{"role": "user", "text": "add a slide"}]


@pytest.mark.parametrize("kind", KINDS)
def test_a_tool_call_is_read(kind):
    wire = _Wire(_calls_reply(kind))
    reply = _chat(_make(kind, wire), USER)
    [call] = reply.calls
    assert (call.name, call.args, call.problem) == ("add_slide", {"title": "Why sort?"}, "")
    assert (reply.input_tokens, reply.output_tokens) == (11, 7)
    assert "add_slide" in json.dumps(_sent(wire)["tools"])


@pytest.mark.parametrize("kind", KINDS)
def test_the_models_turn_goes_back_unchanged_with_the_result(kind):
    wire = _Wire(_calls_reply(kind))
    provider = _make(kind, wire)
    first = _chat(provider, USER)
    history = USER + [
        {"role": "assistant", "text": first.text, "calls": first.calls, "raw": first.raw},
        {"role": "tool", "results": [{"id": first.calls[0].id, "name": "add_slide", "content": "added slide 3", "error": False}]},
    ]
    _chat(provider, history)
    body = _sent(wire)
    turns = body["contents"] if kind == "gemini" else body["messages"]
    assert first.raw in turns or first.raw in [t.get("content") for t in turns]
    last = json.dumps(turns[-1])
    assert "added slide 3" in last
    if kind == "openai":
        assert turns[-1] == {"role": "tool", "tool_call_id": "call_1", "content": "added slide 3"}
    if kind == "anthropic":
        assert turns[-1]["content"][0] == {"type": "tool_result", "tool_use_id": "toolu_1", "content": "added slide 3", "is_error": False}
    if kind == "gemini":
        assert turns[-1]["parts"][0]["functionResponse"]["id"] == "fc1"
    if kind == "ollama":
        assert turns[-1] == {"role": "tool", "tool_name": "add_slide", "content": "added slide 3"}


@pytest.mark.parametrize("kind", ["openai", "ollama"])
def test_arguments_that_are_not_an_object_are_reported_not_guessed(kind):
    wire = _Wire(_calls_reply(kind, arguments="{not json" if kind == "openai" else ["x"]))
    [call] = _chat(_make(kind, wire), USER).calls
    assert call.args == {} and "not" in call.problem


def test_a_plain_answer_has_no_calls():
    wire = _Wire({"choices": [{"message": {"role": "assistant", "content": "Done."}, "finish_reason": "stop"}]})
    reply = _chat(_make("openai", wire), USER)
    assert reply.text == "Done." and reply.calls == []


def test_a_cut_off_turn_is_an_error():
    wire = _Wire({"content": [{"type": "text", "text": "a"}], "stop_reason": "max_tokens"})
    with pytest.raises(AppError) as err:
        _chat(_make("anthropic", wire), USER)
    assert err.value.info.code == "PROVIDER_CUT_OFF"


def test_gpt6_on_openai_is_told_not_to_reason_so_it_can_call_tools():
    wire = _Wire(_calls_reply("openai"))
    _chat(_make("openai", wire, model_id="gpt-6-luna"), USER)
    assert _sent(wire)["reasoning_effort"] == "none"
    other = _Wire(_calls_reply("openai"))
    _chat(_make("openai", other, model_id="llama-70b", endpoint="https://api.example.com/v1/chat/completions"), USER)
    assert "reasoning_effort" not in _sent(other)


def test_a_server_that_asks_for_no_reasoning_is_asked_again():
    wire = _Wire(_http(400, {"error": {"message": "set reasoning_effort to none to use tools"}}), _calls_reply("openai"))
    reply = _chat(_make("openai", wire, model_id="o-model"), USER)
    assert reply.calls and _sent(wire)["reasoning_effort"] == "none"


def test_gemini_is_sent_only_the_schema_it_accepts():
    wire = _Wire(_calls_reply("gemini"))
    _chat(_make("gemini", wire), USER)
    declared = _sent(wire)["tools"][0]["functionDeclarations"][0]
    assert "additionalProperties" not in json.dumps(declared) and declared["parameters"]["required"] == ["title"]


def test_no_call_is_made_without_consent():
    wire = _Wire(_calls_reply("anthropic"))
    provider = _make("anthropic", wire)
    with pytest.raises(PermissionDeniedError):
        provider.chat(system="s", messages=USER, tools=[TOOL], consent_token=None)
    assert wire.sent == [] and KEY
