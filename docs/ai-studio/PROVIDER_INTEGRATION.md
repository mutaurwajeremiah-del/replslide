# Provider integration

File: `infrastructure/ai_studio/provider_http.py`. All adapters implement `AIProviderAdapter`:

- `provider_id`, `destination_host` and `requires_network`;
- `check_ready()`, which returns `(ok, message)`;
- `generate_structured(system_prompt, user_prompt, consent_token, cancelled, timeout_s)`, which returns a `ProviderResult` (payload, model id, usage).

| Provider id | Default model | Default endpoint | Key name in the credential store |
|---|---|---|---|
| `local_offline` | none | none, no network | none |
| `openai_compatible` | `gpt-4o-mini` | `https://api.openai.com/v1/chat/completions`, or any compatible endpoint | `openai_api_key` |
| `anthropic` | `claude-opus-5-5` | `https://api.anthropic.com/v1/messages` | `anthropic_api_key` |
| `gemini` | `gemini-2.5-flash` | Google Generative Language API | `gemini_api_key` |
| `ollama_local` | `llama3.1` | `http://127.0.0.1:11434/api/chat` | none |

The model and endpoint can be overridden in settings (`ai_studio.model`, `ai_studio.endpoint`).

## What is sent

There is one request per build:

- **System prompt:** `application/ai_studio/outline.py: OUTLINE_SYSTEM_PROMPT`. It asks for one JSON object containing objectives, misconceptions, polls and sources.
- **User prompt:** `build_outline_user_prompt` assembles the teacher's prompt, the inferred topic and intent, audience, learner level, duration and teaching mode.

No files, project contents, code or API keys of other providers are sent. `AIStudioService.outbound_prompts(request)` is deterministic, so the text shown at consent is the text sent. See [PRIVACY_AND_PERMISSIONS.md](PRIVACY_AND_PERMISSIONS.md).

## What is done with the reply

`outline.parse_outline` is strict:

- The reply must be one JSON object. Fenced or surrounding text is tolerated by `payload_from_text`.
- Each item is type-checked. Bad items are dropped with `PROVIDER_OUTLINE_ITEM_DROPPED`.
- If nothing usable remains, the result is `PROVIDER_OUTLINE_INVALID`, and the offline draft stays in place.
- A poll whose `correct_option` is not one of its options is dropped.
- Sources become `model_suggested` with `verified=False`. URLs that are not `http(s)` are blanked.

`apply_outline` replaces the objectives, misconceptions and polls of the offline lesson plan. Slides, code, the diagram and the PPTX are then built from the result as usual. The provenance `model_id` is the model the provider reports.

## Hardening added in the rebuild

- **Plain `http://` only to this computer** (`localhost`, `127.0.0.1`, `::1`). Any other `http://` endpoint raises `INSECURE_ENDPOINT` before a connection is made.
- **Malformed JSON** from the server raises `PROVIDER_BAD_RESPONSE`. It no longer surfaces as a raw `JSONDecodeError`.
- **Anthropic:**
  - The adapter sends `anthropic-version: 2023-06-01` and `max_tokens` 16000, and no temperature.
  - For current Claude models it adds `anthropic-beta: server-side-fallback-2026-07-01` with `"fallbacks": "default"`.
  - `stop_reason == "refusal"` raises `PROVIDER_REFUSED`.
  - Only `type == "text"` content blocks are read.
- **Timeout:** the service passes 120 s (`PROVIDER_TIMEOUT_S`), because a full outline from a large hosted model can take longer than the adapters' 30 s default.
- **Cancellation:** `cancelled()` is checked before the request and after it returns. An in-flight HTTP request is not interrupted.

## Not verified

No adapter has been run against a live provider in this build: that needs the user's key and consent. All provider behaviour above is covered by tests with a fake HTTP opener (`tests/unit/test_ai_studio_rebuild.py`, `tests/unit/test_ai_studio_consent_and_providers.py`).
