# AI Studio implementation report

Date: 2026-12-09. Branch: `feature/ai-studio-rebuild`, built on `master` after PR #3.

## What was done

The `spec/ai-studio-master-build` branch (`3ac3451`) was imported onto current `master` as a baseline, reviewed against [the spec](REPLSLIDE_AI_STUDIO_MASTER_BUILD_SPEC.md), and reworked. The sound parts were kept:

- contracts, the pedagogy engine, the PPTX builder and QA;
- Math Ink Stage 5;
- the dialog and the skill manifest.

The following defects in the baseline were fixed. Each has a test in `tests/unit/test_ai_studio_rebuild.py`, unless another test is named.

| # | Defect in the baseline | Fix |
|---|---|---|
| 1 | The selected AI provider was called during research, but its reply was thrown away. Every build was the offline template, while provenance named the provider's model. | The provider drafts the lesson outline (one validated JSON request after consent). Provenance records the model actually used, or `offline-scaffold`. |
| 2 | The consent digest covered a summary, not the bytes sent. | The digest and preview cover the exact system and user prompts. The dialog shows the full message under Show Details (UI test). |
| 3 | "Research" marked its built-in sources `verified=True` though nothing checked them, inserted a fixed YouTube clip with timestamps whatever the topic, and marked claims `grounded`. | Research is an honest offline library marked unverified, plus teacher-linked videos. Claims default to `unverified`. There is no media slide or fixed citations unless they were supplied. |
| 4 | The power-iteration demo printed a wrong eigenvalue, because its start vector was orthogonal to the dominant eigenvector for even n. | The start vector is vᵢ = i+1 and the loop runs 400 steps. Python and C++ both print 3.879385 for n=8, checked against 2+2cos(π/9). |
| 5 | The router matched substrings ("poll" in "polling"), defaulted the topic question to eigenvalues, and took the audience as the topic. | Whole-word matching, topic extraction, and no default topic. |
| 6 | Contract parsing split a string into a list of characters. | `_is_list` excludes `str` and `bytes` (20 places). |
| 7 | API keys relied on `keyring`, which is not in `requirements.txt`. It happens to be installed in the dev `.venv`, but any install without it could not save a key. | Windows Credential Manager store via `ctypes`. Round trip verified on this machine; the test entry was deleted. |
| 8 | Plain `http://` to any host was allowed, and malformed JSON raised raw `JSONDecodeError`. | `INSECURE_ENDPOINT` for non-loopback `http`, and `PROVIDER_BAD_RESPONSE` for bad JSON. |
| 9 | Anthropic: a refusal was parsed as lesson content, and the default model was the outdated `claude-3-5-sonnet-latest`. | `PROVIDER_REFUSED` on refusal; only `text` blocks are read; the default model is `claude-opus-5-5`. |
| 10 | The app imported Stage 5 (NumPy) at start-up, but NumPy is not in `requirements.txt`. | Lazy, guarded import; the app starts without NumPy. |
| 11 | The provider timeout of 30 s was too short for a full outline from a large hosted model. | 120 s. |
| 12 | Code and deck provenance left `model_id` empty, and code was attributed to the provider although it always comes from local templates. | Code is `local_offline` / `offline-scaffold`; the deck records the model used. Found by the post-merge smoke test (PR #5). |
| 13 | The citation slide exceeded the density target (77–108 words against 40–65). | Short "[id] Authors (year)" lines, one "unverified" line, and the compression moved to the speaker notes (PR #5). |

Documentation was written: this folder, with the spec and the research dossier copied in under provenance headers.

## Deviations from the spec

| Spec | Requirement | What was built | Reason |
|---|---|---|---|
| §3 (Phase 1) | Research YouTube teaching methods and write the research files. | Not performed in this build. The dossier supplied with the spec is kept as reference material, not re-checked. | That research was delivered with the spec. Re-verifying 15 videos and 37 papers was out of scope for this rebuild. |
| §3, §10 | External research when allowed. | Research is always offline; `allow_external_research` only marks the plan as needing the network. | A search API and its own consent flow are not built. Honest offline output was preferred over invented results. |
| §2.2, §5 | AI-generated teaching artifacts. | The provider drafts the outline (objectives, misconceptions, polls, sources). Slides, code and diagrams are built locally from it. | Keeps one small, checkable, consented request (decision 2 in [ARCHITECTURE.md](ARCHITECTURE.md)). |
| §5 | Topic-specific content offline. | Hand-written content for two topics (eigenvalues, searching). Other topics get a generic scaffold and the binary-search sample code. | Offline mode has no model; use a provider for other topics. |
| §7.3–7.4 | Investigate and compare lightweight learned recognisers. | Not done. The baseline's template recogniser is kept. | Recorded as a deviation; see [MATH_INK_STAGE5_DESIGN.md](MATH_INK_STAGE5_DESIGN.md). |
| §7.7 | Accuracy on a representative handwriting corpus. | Accuracy is measured on a synthetic corpus derived from the recogniser's own templates (42/42). | No rights-cleared real corpus was available. The result is circular and documented as such. |
| §10 | Provider integration. | Raw HTTP (`urllib`) adapters, no vendor SDKs. | One provider-neutral file, with no new packaged dependencies. |
| §12.2 | Runtime comparison with a complexity discussion. | The demo runs the comparison. At the demo's sizes (N = 200–2000), process start-up dominates, and the report says the fitted curve is not meaningful. | An honest report was preferred over a fit that looks better than the data allows. |
| §4.5 | Visual render check. | Available but skipped by default (no renderer passed). | Needs LibreOffice or PowerPoint. |

## Not verified

- No provider has been called for real: that needs the user's API key and consent. All provider paths are tested with a fake HTTP opener.
- The generated `.pptx` has not been opened in PowerPoint (builds, hidden slide, linked video), because PowerPoint is single-instance on the user's machine. The stdlib QA passes.
- Math Ink on real handwriting, and pen input on the classroom display.
- The AI Studio dialog was exercised offscreen only, with no on-screen walkthrough.
- The packaged `.exe` was not rebuilt; that waits for the user's sign-off.

## Test results

See [TEST_PLAN_AND_RESULTS.md](TEST_PLAN_AND_RESULTS.md).
