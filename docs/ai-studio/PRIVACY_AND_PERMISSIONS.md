# Privacy and permissions

## Defaults

- The default provider is `local_offline`: nothing leaves the computer.
- `ai_studio.allow_external_transmission` is off by default. While it is off, no provider that needs the network can be used, whatever else is set.
- `ai_studio.allow_external_research` is off by default. Research is offline-only in this build, so this setting only marks the plan as needing the network (`requires_network`); see [ARCHITECTURE.md](ARCHITECTURE.md), decision 3.

## Consent gate

Every provider except `local_offline` has `requires_network = True`. That includes `ollama_local`, even though it talks to this computer. Before a request is made:

1. `AIStudioService.prepare_transmission_manifest(request)` builds a `TransmissionManifest` with:
   - the provider and destination host, the data categories and a summary;
   - `file_names = []`, because no files are ever sent;
   - `preview`: the exact user message;
   - `digest`: the first 16 hex digits of a SHA-256 over the exact system prompt, user prompt and any extra payload.
2. The AI Studio dialog shows the manifest. **Show Details** shows the full outbound message. The default button is **No**.
3. On **Yes**, a `ConsentToken(manifest_digest, provider_id, confirmed_by_user=True)` is created.
4. `ConsentGate.authorize` runs again immediately before the request. It refuses with:
   - `EXTERNAL_TRANSMISSION_DISABLED` if the setting is off;
   - `EXTERNAL_CONSENT_REQUIRED` if no confirmed token exists;
   - `EXTERNAL_CONSENT_STALE` if the request changed after confirmation, so the digest no longer matches.

The test `test_no_bytes_leave_without_matching_consent` checks that no HTTP request is opened without a token, or with a stale one.

## Transport

- Remote endpoints must use `https://`. Plain `http://` is allowed only to `localhost`, `127.0.0.1` or `::1`; anything else is refused (`INSECURE_ENDPOINT`) before connecting.
- API keys are sent only in the provider's auth header. They are never logged or written to project files.

## API keys

- They are stored with `default_secret_store()` (`infrastructure/ai_studio/secrets_store.py`):
  - On Windows: Windows Credential Manager, as generic credentials named `ReplSlide.AIStudio:<key name>`, persisted on the local machine only.
  - Elsewhere: the `keyring` package, if it is installed.
  - Otherwise: memory only, for this session, with a logged warning.
- They are entered in the AI Studio dialog's password field. The field is cleared after saving.
- A key can be removed from Windows Credential Manager (Control Panel → Credential Manager → Windows Credentials). The store's `delete_secret` also removes it.

## Classroom Share

AI Studio does not change Classroom Share. Its PIN and QR code stay on the private LAN as before.
