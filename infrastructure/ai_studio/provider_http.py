"""Official AI provider adapters behind a replaceable boundary (network isolated here)."""
from __future__ import annotations

import http.client
import json
import logging
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Protocol, Tuple, runtime_checkable

from application.ai_studio.agent import ChatReply
from application.ai_studio.consent import ConsentToken
from contracts.errors import AppError, PermissionDeniedError, TimeoutOrCancelError, ValidationError
from infrastructure.ai_studio.ollama import IDLE_TIMEOUT_S, num_ctx_for, read_stream, usage_of
from infrastructure.ai_studio.provider_chat import (
    anthropic_body,
    anthropic_chat,
    gemini_body,
    gemini_chat,
    ollama_body,
    ollama_chat,
    openai_body,
    openai_chat,
)
from infrastructure.ai_studio.provider_errors import error_body, http_error, retry_wait, wait
from infrastructure.ai_studio.provider_replies import anthropic_reply, checked, gemini_reply, ollama_reply, openai_reply
from infrastructure.ai_studio.secrets_store import SecretStore

logger = logging.getLogger(__name__)

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
CONNECT_TIMEOUT_S = 10.0
#: Anthropic models that accept server-side refusal fallbacks ("fallbacks": "default").
_ANTHROPIC_FALLBACK_MODELS = {
    "claude-opus-5-6", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-6", "claude-sonnet-5-5",
    "claude-fable-5-2", "claude-fable-5-1", "claude-fable-5", "claude-mythos-5-2", "claude-mythos-5-1",
}


def _payload_of(content: str) -> Dict[str, Any]:
    """The reply's JSON object (a ```json fence is accepted), else {"text": content}."""
    from application.ai_studio.outline import payload_from_text

    data = payload_from_text(content)
    return data if data else {"text": content}


def _wants_json(*prompts: str) -> bool:
    """JSON mode is only asked for when the prompt itself asks for JSON (OpenAI refuses it otherwise)."""
    return any("json" in p.lower() for p in prompts)


@dataclass(frozen=True)
class ProviderResult:
    provider_id: str
    model_id: str
    payload: Dict[str, Any]
    raw_text: str = ""
    used_network: bool = False
    input_tokens: int = 0
    output_tokens: int = 0


@runtime_checkable
class AIProviderAdapter(Protocol):
    provider_id: str
    requires_network: bool
    destination_host: str

    def health_check(self) -> Tuple[bool, str]:
        ...

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        consent_token: Optional[ConsentToken] = None,
        timeout_s: float = 30.0,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> ProviderResult:
        ...


class LocalOfflineProvider:
    """Zero-network deterministic provider used by default for offline ReplSlide operation."""

    provider_id = "local_offline"
    requires_network = False
    destination_host = "localhost (offline)"

    def health_check(self) -> Tuple[bool, str]:
        return True, "Local offline pedagogical engine ready (no internet required)."

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        consent_token: Optional[ConsentToken] = None,
        timeout_s: float = 30.0,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> ProviderResult:
        if cancelled():
            raise ValidationError("AI_CANCELLED", "Operation cancelled.")
        return ProviderResult(
            provider_id=self.provider_id,
            model_id="deterministic-pedagogy-v1",
            payload={"mode": "offline_synthesized", "prompt": user_prompt},
            raw_text="",
            used_network=False,
        )


def friendly_network_error(exc: BaseException, context: str = "service") -> str:
    """Turn raw socket, DNS, or connect-timeout failures into plain English."""
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    text = str(reason or "").lower()
    errno = getattr(reason, "errno", None)
    if (
        isinstance(reason, (socket.gaierror, TimeoutError, socket.timeout))
        or errno in (10051, 10060, 10061, 10065, 11001, 11002)
        or any(
            tok in text
            for tok in (
                "getaddrinfo",
                "timed out",
                "unreachable",
                "name or service not known",
                "nodename nor servname",
            )
        )
    ):
        return "No internet connection — check the Wi-Fi."
    return f"Could not reach {context}."


class _SplitTimeoutHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host, port=None, timeout=None, *, connect_timeout=CONNECT_TIMEOUT_S, **kwargs):
        if timeout is None:
            super().__init__(host, port=port, **kwargs)
            self._read_timeout = None
        else:
            super().__init__(host, port=port, timeout=timeout, **kwargs)
            self._read_timeout = timeout
        self._connect_timeout = connect_timeout

    def connect(self):
        orig = self.timeout
        self.timeout = self._connect_timeout
        try:
            super().connect()
        finally:
            self.timeout = orig
        if self.sock is not None and self._read_timeout is not None:
            self.sock.settimeout(self._read_timeout)


class _SplitTimeoutHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, port=None, timeout=None, *, connect_timeout=CONNECT_TIMEOUT_S, **kwargs):
        if timeout is None:
            super().__init__(host, port=port, **kwargs)
            self._read_timeout = None
        else:
            super().__init__(host, port=port, timeout=timeout, **kwargs)
            self._read_timeout = timeout
        self._connect_timeout = connect_timeout

    def connect(self):
        orig = self.timeout
        self.timeout = self._connect_timeout
        try:
            super().connect()
        finally:
            self.timeout = orig
        if self.sock is not None and self._read_timeout is not None:
            self.sock.settimeout(self._read_timeout)


class _SplitTimeoutHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, connect_timeout: float = CONNECT_TIMEOUT_S) -> None:
        super().__init__()
        self._connect_timeout = connect_timeout

    def http_open(self, req):
        return self.do_open(
            lambda host, **kw: _SplitTimeoutHTTPConnection(host, connect_timeout=self._connect_timeout, **kw),
            req,
        )


class _SplitTimeoutHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, connect_timeout: float = CONNECT_TIMEOUT_S) -> None:
        super().__init__()
        self._connect_timeout = connect_timeout

    def https_open(self, req):
        return self.do_open(
            lambda host, **kw: _SplitTimeoutHTTPSConnection(
                host, connect_timeout=self._connect_timeout, context=self._context, **kw
            ),
            req,
        )


def urlopen_with_connect_timeout(
    req: urllib.request.Request,
    *,
    read_timeout_s: float,
    connect_timeout_s: float = CONNECT_TIMEOUT_S,
    opener: Optional[Callable[..., Any]] = None,
):
    """Open ``req`` using a bounded connect timeout separate from ``read_timeout_s``."""
    if opener is not None:
        return opener(req, timeout=read_timeout_s)
    eff_connect = min(float(connect_timeout_s), float(read_timeout_s)) if read_timeout_s else float(connect_timeout_s)
    url_opener = urllib.request.build_opener(
        _SplitTimeoutHTTPHandler(eff_connect),
        _SplitTimeoutHTTPSHandler(eff_connect),
    )
    return url_opener.open(req, timeout=read_timeout_s)


def _tokens(data: Dict[str, Any]) -> Tuple[int, int]:
    """(input, output) token counts, whichever way the provider names them; 0 when unsaid."""
    used = data.get("usage") or data.get("usageMetadata") or data

    def first(*names: str) -> int:
        return next((int(used[n]) for n in names if isinstance(used.get(n), int)), 0)

    return first("prompt_tokens", "input_tokens", "promptTokenCount", "prompt_eval_count"), first(
        "completion_tokens", "output_tokens", "candidatesTokenCount", "eval_count"
    )


def _post_json(
    url: str,
    headers: Dict[str, str],
    body: Dict[str, Any],
    *,
    timeout_s: float,
    opener: Optional[Callable[..., Any]] = None,
    cancelled: Callable[[], bool] = lambda: False,
    sleep: Callable[[float], None] = time.sleep,
    model: str = "",
    secret: str = "",
    read: Optional[Callable[[Any], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("https", "http"):
        raise ValidationError("INVALID_ENDPOINT", f"Unsupported endpoint scheme '{parsed.scheme}'.")
    if parsed.scheme == "http" and (parsed.hostname or "").lower() not in _LOOPBACK_HOSTS:
        # Plain http would send the prompt (and any API key) readable on the network.
        raise ValidationError(
            "INSECURE_ENDPOINT",
            f"Refusing to send over plain http to {parsed.hostname}: use https (http is allowed only for this computer, e.g. a local Ollama).",
        )
    payload = json.dumps(body).encode("utf-8")
    attempt = 0
    while True:
        attempt += 1
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json", **headers}, method="POST")
        try:
            with urlopen_with_connect_timeout(req, read_timeout_s=timeout_s, opener=opener) as resp:
                data = read(resp) if read is not None else json.loads(resp.read().decode("utf-8", errors="replace"))
            if not isinstance(data, dict):
                raise ValueError("not a JSON object")
            return data
        except (json.JSONDecodeError, ValueError) as exc:
            raise AppError("PROVIDER_BAD_RESPONSE", "The provider's reply was not valid JSON.") from exc
        except urllib.error.HTTPError as exc:
            detail = error_body(exc)
            pause = retry_wait(exc.code, exc.headers, detail, attempt)
            if pause is None:
                raise http_error(exc.code, detail, model=model, secret=secret, attempts=attempt) from exc
            logger.info("Provider answered HTTP %s; trying again in %.1f s", exc.code, pause)
            wait(pause, sleep=sleep, cancelled=cancelled)
        except urllib.error.URLError as exc:
            raise AppError(
                "PROVIDER_UNREACHABLE",
                f"{friendly_network_error(exc, 'the AI provider')} ReplSlide continues to work in local offline mode.",
            ) from exc
        except TimeoutError as exc:
            # Not sent again: the provider may still be working on it, and billing for it.
            raise TimeoutOrCancelError("PROVIDER_TIMEOUT", "Provider request timed out.") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise AppError("PROVIDER_UNREACHABLE", "The connection to the AI provider dropped. Try again.") from exc


def _confirmed(consent_token: Optional[ConsentToken], cancelled: Callable[[], bool]) -> None:
    if cancelled():
        raise ValidationError("AI_CANCELLED", "Operation cancelled.")
    if consent_token is None or not consent_token.confirmed_by_user:
        raise PermissionDeniedError("EXTERNAL_CONSENT_REQUIRED", "External transmission not confirmed.")


def _allowed(consent_token: Optional[ConsentToken], cancelled: Callable[[], bool], secrets: SecretStore, name: str) -> str:
    """The API key, once the teacher has confirmed the transmission."""
    _confirmed(consent_token, cancelled)
    api_key = secrets.get_secret(name)
    if not api_key:
        raise PermissionDeniedError("MISSING_API_KEY", f"Missing API key '{name}' in OS credential store.")
    return api_key


class OpenAICompatibleProvider:
    """Official OpenAI-compatible Chat Completions REST adapter."""

    provider_id = "openai_compatible"
    requires_network = True

    def __init__(
        self,
        *,
        secrets: SecretStore,
        model_id: str = "gpt-6-luna",
        endpoint: str = "https://api.openai.com/v1/chat/completions",
        secret_key: str = "openai_api_key",
        opener: Optional[Callable[..., Any]] = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._sleep = sleep
        self._secrets = secrets
        self._model = model_id or "gpt-6-luna"
        self._endpoint = endpoint or "https://api.openai.com/v1/chat/completions"
        self._secret_key = secret_key
        self._opener = opener
        self.destination_host = urllib.parse.urlparse(self._endpoint).netloc or "api.openai.com"

    def health_check(self) -> Tuple[bool, str]:
        if not self._secrets.get_secret(self._secret_key):
            return False, f"No API key stored in OS credential store under '{self._secret_key}'."
        return True, f"Configured for {self.destination_host} ({self._model})."

    def chat(self, *, system: str, messages: list, tools: list, consent_token: Optional[ConsentToken] = None,
             timeout_s: float = 30.0, cancelled: Callable[[], bool] = lambda: False) -> ChatReply:
        api_key = _allowed(consent_token, cancelled, self._secrets, self._secret_key)
        body = openai_body(self._model, system, messages, tools)
        if self.destination_host == "api.openai.com" and self._model.startswith("gpt-6"):
            body["reasoning_effort"] = "none"  # these call functions on this endpoint only without reasoning

        def send() -> Dict[str, Any]:
            return _post_json(
                self._endpoint, {"Authorization": f"Bearer {api_key}"}, body, timeout_s=timeout_s, opener=self._opener,
                cancelled=cancelled, sleep=self._sleep, model=self._model, secret=api_key,
            )

        try:
            data = send()
        except AppError as exc:
            if "reasoning_effort" not in str(exc) or body.get("reasoning_effort") == "none":
                raise
            body["reasoning_effort"] = "none"
            data = send()
        return openai_chat(data)

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        consent_token: Optional[ConsentToken] = None,
        timeout_s: float = 30.0,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> ProviderResult:
        if cancelled():
            raise ValidationError("AI_CANCELLED", "Operation cancelled.")
        if consent_token is None or not consent_token.confirmed_by_user:
            raise PermissionDeniedError("EXTERNAL_CONSENT_REQUIRED", "External transmission not confirmed.")
        api_key = self._secrets.get_secret(self._secret_key)
        if not api_key:
            raise PermissionDeniedError("MISSING_API_KEY", f"Missing API key '{self._secret_key}' in OS credential store.")
        body: Dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        # No temperature: newer models answer it with HTTP 400. JSON mode only where it is known to exist.
        if self.destination_host == "api.openai.com" and _wants_json(system_prompt, user_prompt):
            body["response_format"] = {"type": "json_object"}
        data = _post_json(
            self._endpoint,
            {"Authorization": f"Bearer {api_key}"},
            body,
            timeout_s=timeout_s,
            opener=self._opener,
            cancelled=cancelled,
            sleep=self._sleep,
            model=self._model,
            secret=api_key,
        )
        content = checked(openai_reply(data))
        used = _tokens(data)
        payload = _payload_of(content)
        return ProviderResult(self.provider_id, self._model, payload, content, True, *used)


class AnthropicProvider:
    """Official Anthropic Messages API REST adapter."""

    provider_id = "anthropic"
    requires_network = True

    def __init__(
        self,
        *,
        secrets: SecretStore,
        model_id: str = "claude-opus-5-5",
        endpoint: str = "https://api.anthropic.com/v1/messages",
        secret_key: str = "anthropic_api_key",
        opener: Optional[Callable[..., Any]] = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._sleep = sleep
        self._secrets = secrets
        self._model = model_id or "claude-opus-5-5"
        self._endpoint = endpoint or "https://api.anthropic.com/v1/messages"
        self._secret_key = secret_key
        self._opener = opener
        self.destination_host = urllib.parse.urlparse(self._endpoint).netloc or "api.anthropic.com"

    def health_check(self) -> Tuple[bool, str]:
        if not self._secrets.get_secret(self._secret_key):
            return False, f"No API key stored in OS credential store under '{self._secret_key}'."
        return True, f"Configured for {self.destination_host} ({self._model})."

    def chat(self, *, system: str, messages: list, tools: list, consent_token: Optional[ConsentToken] = None,
             timeout_s: float = 30.0, cancelled: Callable[[], bool] = lambda: False) -> ChatReply:
        api_key = _allowed(consent_token, cancelled, self._secrets, self._secret_key)
        headers, body = self._headers(api_key), anthropic_body(self._model, system, messages, tools)
        if "anthropic-beta" in headers:
            body["fallbacks"] = "default"
        return anthropic_chat(
            _post_json(
                self._endpoint, headers, body, timeout_s=timeout_s, opener=self._opener,
                cancelled=cancelled, sleep=self._sleep, model=self._model, secret=api_key,
            )
        )

    def _headers(self, api_key: str) -> Dict[str, str]:
        headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
        if self._model in _ANTHROPIC_FALLBACK_MODELS:
            # A policy decline is re-run on a fallback model inside the same call.
            headers["anthropic-beta"] = "server-side-fallback-2026-07-01"
        return headers

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        consent_token: Optional[ConsentToken] = None,
        timeout_s: float = 30.0,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> ProviderResult:
        if cancelled():
            raise ValidationError("AI_CANCELLED", "Operation cancelled.")
        if consent_token is None or not consent_token.confirmed_by_user:
            raise PermissionDeniedError("EXTERNAL_CONSENT_REQUIRED", "External transmission not confirmed.")
        api_key = self._secrets.get_secret(self._secret_key)
        if not api_key:
            raise PermissionDeniedError("MISSING_API_KEY", f"Missing API key '{self._secret_key}' in OS credential store.")
        headers = self._headers(api_key)
        body: Dict[str, Any] = {
            "model": self._model,
            "max_tokens": 16000,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        if "anthropic-beta" in headers:
            body["fallbacks"] = "default"
        data = _post_json(
            self._endpoint, headers, body, timeout_s=timeout_s, opener=self._opener,
            cancelled=cancelled, sleep=self._sleep, model=self._model, secret=api_key,
        )
        content = checked(anthropic_reply(data))
        used = _tokens(data)
        payload = _payload_of(content)
        return ProviderResult(self.provider_id, self._model, payload, content, True, *used)


class GeminiProvider:
    """Official Google Gemini generateContent REST adapter."""

    provider_id = "gemini"
    requires_network = True

    def __init__(
        self,
        *,
        secrets: SecretStore,
        model_id: str = "gemini-3.5-flash-lite",
        endpoint: str = "",
        secret_key: str = "gemini_api_key",
        opener: Optional[Callable[..., Any]] = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._sleep = sleep
        self._secrets = secrets
        self._model = model_id or "gemini-3.5-flash-lite"
        self._endpoint = endpoint or f"https://generativelanguage.googleapis.com/v1beta/models/{self._model}:generateContent"
        self._secret_key = secret_key
        self._opener = opener
        self.destination_host = urllib.parse.urlparse(self._endpoint).netloc or "generativelanguage.googleapis.com"

    def health_check(self) -> Tuple[bool, str]:
        if not self._secrets.get_secret(self._secret_key):
            return False, f"No API key stored in OS credential store under '{self._secret_key}'."
        return True, f"Configured for {self.destination_host} ({self._model})."

    def chat(self, *, system: str, messages: list, tools: list, consent_token: Optional[ConsentToken] = None,
             timeout_s: float = 30.0, cancelled: Callable[[], bool] = lambda: False) -> ChatReply:
        api_key = _allowed(consent_token, cancelled, self._secrets, self._secret_key)
        return gemini_chat(
            _post_json(
                self._endpoint, {"x-goog-api-key": api_key}, gemini_body(self._model, system, messages, tools),
                timeout_s=timeout_s, opener=self._opener, cancelled=cancelled, sleep=self._sleep,
                model=self._model, secret=api_key,
            )
        )

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        consent_token: Optional[ConsentToken] = None,
        timeout_s: float = 30.0,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> ProviderResult:
        if cancelled():
            raise ValidationError("AI_CANCELLED", "Operation cancelled.")
        if consent_token is None or not consent_token.confirmed_by_user:
            raise PermissionDeniedError("EXTERNAL_CONSENT_REQUIRED", "External transmission not confirmed.")
        api_key = self._secrets.get_secret(self._secret_key)
        if not api_key:
            raise PermissionDeniedError("MISSING_API_KEY", f"Missing API key '{self._secret_key}' in OS credential store.")
        body: Dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"parts": [{"text": user_prompt}]}],
        }
        if _wants_json(system_prompt, user_prompt):
            body["generationConfig"] = {"responseMimeType": "application/json"}
        data = _post_json(
            self._endpoint,
            {"x-goog-api-key": api_key},
            body,
            timeout_s=timeout_s,
            opener=self._opener,
            cancelled=cancelled,
            sleep=self._sleep,
            model=self._model,
            secret=api_key,
        )
        content = checked(gemini_reply(data))
        used = _tokens(data)
        payload = _payload_of(content)
        return ProviderResult(self.provider_id, self._model, payload, content, True, *used)


class OllamaLocalProvider:
    """Local Ollama REST adapter (loopback by default)."""

    provider_id = "ollama_local"
    requires_network = True

    def __init__(
        self,
        *,
        model_id: str = "llama3.1",
        endpoint: str = "http://127.0.0.1:11434/api/chat",
        opener: Optional[Callable[..., Any]] = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._sleep = sleep
        self._model = self.model_id = model_id or "llama3.1"
        self._endpoint = endpoint or "http://127.0.0.1:11434/api/chat"
        self._opener = opener
        self.destination_host = urllib.parse.urlparse(self._endpoint).netloc or "127.0.0.1:11434"
        self.last_usage: Dict[str, Any] = {}

    def health_check(self) -> Tuple[bool, str]:
        return True, f"Configured for local Ollama at {self.destination_host} ({self._model})."

    def chat(self, *, system: str, messages: list, tools: list, consent_token: Optional[ConsentToken] = None,
             timeout_s: float = 30.0, cancelled: Callable[[], bool] = lambda: False) -> ChatReply:
        _confirmed(consent_token, cancelled)
        return ollama_chat(self._stream(ollama_body(self._model, system, messages, tools), timeout_s, cancelled))

    def _stream(self, body: Dict[str, Any], timeout_s: float, cancelled: Callable[[], bool]) -> Dict[str, Any]:
        """Send and read a streamed reply: a window big enough for the prompt, patient between words."""
        body["stream"] = True
        body["keep_alive"] = "10m"  # so the next change does not wait for the model to load again
        body["options"] = {"num_ctx": num_ctx_for(len(json.dumps(body)))}
        data = _post_json(
            self._endpoint, {}, body, timeout_s=max(timeout_s, IDLE_TIMEOUT_S), opener=self._opener,
            cancelled=cancelled, sleep=self._sleep, model=self._model,
            read=lambda resp: read_stream(resp, cancelled),
        )
        self.last_usage = usage_of(data)
        return data

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        consent_token: Optional[ConsentToken] = None,
        timeout_s: float = 30.0,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> ProviderResult:
        if cancelled():
            raise ValidationError("AI_CANCELLED", "Operation cancelled.")
        if consent_token is None or not consent_token.confirmed_by_user:
            raise PermissionDeniedError("EXTERNAL_CONSENT_REQUIRED", "Transmission not confirmed.")
        body: Dict[str, Any] = {
            "model": self._model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if _wants_json(system_prompt, user_prompt):
            body["format"] = "json"
        data = self._stream(body, timeout_s, cancelled)
        content = checked(ollama_reply(data))
        return ProviderResult(self.provider_id, self._model, _payload_of(content), content, True, *_tokens(data))


def build_provider_adapter(
    provider_id: str,
    *,
    secrets: SecretStore,
    model_id: str = "",
    endpoint: str = "",
) -> AIProviderAdapter:
    pid = (provider_id or "local_offline").strip().lower()
    if pid == "openai_compatible":
        return OpenAICompatibleProvider(secrets=secrets, model_id=model_id, endpoint=endpoint)
    if pid == "anthropic":
        return AnthropicProvider(secrets=secrets, model_id=model_id, endpoint=endpoint)
    if pid == "gemini":
        return GeminiProvider(secrets=secrets, model_id=model_id, endpoint=endpoint)
    if pid == "ollama_local":
        return OllamaLocalProvider(model_id=model_id, endpoint=endpoint)
    return LocalOfflineProvider()
