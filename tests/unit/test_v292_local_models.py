"""v2.9.2: models on this computer: streamed, cancellable, honestly slow."""
from __future__ import annotations

import json
import urllib.error

import pytest

from application.ai_studio.consent import ConsentToken
from application.ai_studio.local_models import LocalModel, speed_note
from application.ai_studio.service import AIStudioService
from contracts.errors import AppError
from domain.ai_studio.models import StudioRequest, StudioSettings
from infrastructure.ai_studio.ollama import list_models, model_info, num_ctx_for
from infrastructure.ai_studio.provider_http import OllamaLocalProvider
from infrastructure.ai_studio.secrets_store import MemorySecretStore

LESSON = '{"objectives": ["Explain why the window halves"]}'


class _Stream:
    """A reply that arrives a line at a time, like Ollama's."""

    def __init__(self, *chunks):
        self.chunks = chunks
        self.read_so_far = 0
        self.closed = False

    def __iter__(self):
        for chunk in self.chunks:
            self.read_so_far += 1
            yield (json.dumps(chunk) + "\n").encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        self.closed = True
        return False


class _One:
    def __init__(self, data):
        self.data = data

    def read(self):
        return json.dumps(self.data).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def _opener(reply, sent=None):
    def open_(req, timeout=None):
        if sent is not None:
            sent.append((req.full_url, req.get_method(), json.loads(req.data) if req.data else None, timeout))
        if isinstance(reply, BaseException):
            raise reply
        return reply

    return open_


def _done(**extra):
    return {"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop",
            "prompt_eval_count": 100, "eval_count": 50, "eval_duration": 10_000_000_000, **extra}


def _part(text="", calls=None):
    message = {"role": "assistant", "content": text}
    if calls:
        message["tool_calls"] = calls
    return {"message": message, "done": False}


def _ask(provider, user="u", **kw):
    return provider.generate_structured(system_prompt="Answer as JSON.", user_prompt=user,
                                        consent_token=ConsentToken("d", "ollama_local", True), **kw)


def test_a_streamed_answer_is_put_together_and_timed():
    sent: list = []
    half = len(LESSON) // 2
    provider = OllamaLocalProvider(opener=_opener(_Stream(_part(LESSON[:half]), _part(LESSON[half:]), _done()), sent))
    assert _ask(provider, timeout_s=30).payload["objectives"] == ["Explain why the window halves"]
    _url, _method, body, timeout = sent[0]
    assert body["stream"] is True and body["options"]["num_ctx"] >= 8192 and body["keep_alive"]
    assert timeout >= 600  # a slow machine is not a failed request
    assert provider.last_usage == {"input": 100, "output": 50, "tps": 5.0}


def test_streamed_tool_calls_are_collected():
    call = {"function": {"name": "read_lesson", "arguments": {}}}
    provider = OllamaLocalProvider(opener=_opener(_Stream(_part(calls=[call]), _done())))
    reply = provider.chat(system="s", messages=[{"role": "user", "text": "x"}], tools=[],
                          consent_token=ConsentToken("d", "ollama_local", True))
    assert [c.name for c in reply.calls] == ["read_lesson"] and reply.raw["tool_calls"] == [call]


def test_cancel_stops_a_long_answer_between_pieces():
    stream = _Stream(_part("a"), _part("b"), _part("c"), _done())
    provider = OllamaLocalProvider(opener=_opener(stream))
    with pytest.raises(AppError) as err:
        _ask(provider, cancelled=lambda: stream.read_so_far >= 2)
    assert err.value.info.code == "AI_CANCELLED" and stream.read_so_far == 2 and stream.closed


@pytest.mark.parametrize(
    "chunks,code",
    [((_part("{"),), "PROVIDER_CUT_OFF"), (({"error": "model requires more system memory"},), "PROVIDER_HTTP_ERROR")],
)
def test_a_stream_that_breaks_says_so(chunks, code):
    with pytest.raises(AppError) as err:
        _ask(OllamaLocalProvider(opener=_opener(_Stream(*chunks))))
    assert err.value.info.code == code


def test_the_memory_window_grows_with_the_prompt_and_stops_growing():
    assert num_ctx_for(1_000) == 8192
    assert num_ctx_for(40_000) > 8192
    assert num_ctx_for(900_000) == 32768


def test_installed_models_are_listed_and_cloud_ones_marked():
    tags = {"models": [
        {"name": "llama3.2:3b", "size": 2_000_000_000, "details": {"parameter_size": "3.2B", "quantization_level": "Q4_K_M"}},
        {"name": "gpt-oss:120b-cloud", "size": 400, "remote_model": "gpt-oss:120b"},
    ]}
    sent: list = []
    models = list_models(opener=_opener(_One(tags), sent))
    assert [m.name for m in models] == ["llama3.2:3b", "gpt-oss:120b-cloud"]
    assert [m.remote for m in models] == [False, True] and models[0].parameters == "3.2B"
    assert sent[0][0] == "http://127.0.0.1:11434/api/tags" and sent[0][1] == "GET"


def test_a_model_says_whether_it_can_use_tools():
    shown = {"capabilities": ["completion", "tools"], "model_info": {"llama.context_length": 131072}}
    assert model_info("llama3.2:3b", opener=_opener(_One(shown))) == (True, 131072)
    assert model_info("old", opener=_opener(_One({}))) == (None, 0)


def test_no_ollama_is_said_plainly():
    with pytest.raises(AppError) as err:
        list_models(opener=_opener(urllib.error.URLError(ConnectionRefusedError())))
    assert err.value.info.code == "LOCAL_MODEL_UNAVAILABLE" and "Ollama" in str(err.value)


def test_the_speed_warning_is_general_until_measured_then_specific():
    small = LocalModel("llama3.2:3b", 2_000_000_000)
    assert "slow" in speed_note(small, None, ram_bytes=8 * 2**30)
    measured = speed_note(small, 5.0, ram_bytes=8 * 2**30)
    assert "about 8 minutes" in measured and "llama3.2:3b" in measured
    big = speed_note(LocalModel("qwen:32b", 20_000_000_000), None, ram_bytes=8 * 2**30)
    assert "memory" in big
    cloud = speed_note(LocalModel("x:cloud", 400, remote=True), None, ram_bytes=8 * 2**30)
    assert "leaves this computer" in cloud


def test_consent_says_when_a_local_model_is_really_in_the_cloud():
    svc = AIStudioService(secrets=MemorySecretStore({}))
    def manifest(model):
        settings = StudioSettings(provider_id="ollama_local", model_id=model, allow_external_transmission=True)
        return svc.prepare_transmission_manifest(StudioRequest("Teach heaps", settings=settings))
    assert "leaves this computer" in " ".join(manifest("gpt-oss:120b-cloud").data_categories)
    assert "leaves this computer" not in " ".join(manifest("llama3.2:3b").data_categories)
