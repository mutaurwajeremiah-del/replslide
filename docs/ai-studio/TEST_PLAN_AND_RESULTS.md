# Test plan and results

Machine:

- Windows 11 Pro 10.0.26300;
- Python 3.13.9 in `.venv`;
- MinGW-w64 g++ 14.2.0;
- PySide6 with the offscreen QPA, so no window was shown.

Date: 2026-12-09.

## Commands

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=<private temp dir> tests/unit tests/ui
.venv\Scripts\python.exe tools\benchmark_math_ink_stage5.py
.venv\Scripts\python.exe tools\build_ai_studio_demo.py
```

## Full suite

**1241 passed, 5 skipped, 0 failed** (460 s, after PR #5; PR #4 alone: 1240 passed). The skips are platform- or privilege-gated, for example "Off-Windows behaviour only" and "Symlink creation requires elevated privileges".

## Capability results (spec §12.3)

| Capability | Test or action | Expected | Actual | Result |
|---|---|---|---|---|
| Intent routing | `test_router_matches_whole_words`, `test_topic_is_the_subject_not_the_audience`, `test_ai_studio_router_and_contracts.py` | Whole-word intents; topic taken from the prompt | As expected | PASS |
| Contract parsing | `test_a_string_field_is_not_split_into_characters` | String is not split into a list | As expected | PASS |
| Offline research honesty | `test_offline_research_invents_no_verified_sources_videos_or_grounded_claims` | Only unverified library sources; video only if linked; no grounded claims | As expected | PASS |
| Unverified sources flagged | `test_unverified_sources_are_flagged_in_notes_slides_and_validation` | Marked in notes, citation slide and Validate | As expected | PASS |
| No invented media | `test_no_media_slide_is_made_up_without_a_teacher_link` | Media slide only for a teacher link | As expected | PASS |
| Provider outline used | `test_provider_outline_replaces_the_scaffold_after_consent` | Provider objectives and polls appear; provenance names the model | As expected (fake HTTP) | PASS |
| Bad provider reply | `test_unusable_provider_reply_keeps_the_offline_draft`, `test_outline_parsing_is_strict`, `test_malformed_json_reply_is_an_app_error` | Offline draft kept; warning recorded | As expected | PASS |
| Consent | `test_no_bytes_leave_without_matching_consent`, `test_ai_studio_consent_and_providers.py`, UI `test_ai_studio_dialog_tabs_plan_build_revise_and_consent` | No request without a matching token; dialog shows the exact message | As expected | PASS |
| Transport safety | `test_plain_http_only_to_this_computer`, `test_anthropic_refusal_is_reported_not_parsed` | `INSECURE_ENDPOINT`; `PROVIDER_REFUSED` | As expected | PASS |
| API key storage | `test_windows_credential_store_names_and_clears_entries`, `test_windows_credential_manager_roundtrip` (real Credential Manager) | Write, read and delete round trip | As expected; test entry removed | PASS |
| Generated code correct | `test_generated_python_demo_prints_the_true_dominant_eigenvalue`, `test_generated_cpp_demo_matches_python` | 3.879385 for n=8 | 3.879385 in both | PASS |
| Stage 5 optional | `test_controller_starts_without_numpy_and_skips_stage5`, `test_controller_enables_stage5_when_numpy_present` | App starts without NumPy | As expected | PASS |
| PPTX builder and QA | `test_pptx_builder_and_qa.py` | Valid package, native table and chart, builds, hidden slide, notes | As expected | PASS |
| Pedagogy and builders | `test_ai_studio_teaching_and_builders.py` | Lesson plan, lint, deck, notes | As expected | PASS |
| Skill manifest | `test_ai_studio_skill_manifest.py` | Contract validated | As expected | PASS |
| Math Ink Stage 5 | `test_math_ink_stage5.py`; benchmark tool | Recognises corpus; bounded geometry | 42/42 on the synthetic corpus; warm median 9.4 ms | PASS (synthetic only; see [MATH_INK_STAGE5_DESIGN.md](MATH_INK_STAGE5_DESIGN.md)) |
| End-to-end demo | `test_ai_studio_demo_e2e.py`; `tools/build_ai_studio_demo.py` | Deck QA ok, hidden and media slides, whiteboard, poll, benchmark, Math Ink, pack | 9 slides, hidden 7, media 8, 1 table, 1 chart, 11 whiteboard items, 3 poll votes, benchmark passed, 12 ink samples, pack zip | PASS |
| App integration | `test_main_window_opens_ai_studio_command` | Ctrl+Shift+A opens the seven-tab dialog | As expected (offscreen) | PASS |
| Deck in PowerPoint | Open the demo `.pptx` in PowerPoint | Builds, hidden slide and linked video work | Not run: PowerPoint is single-instance on the user's machine | BLOCKED |
| Live provider | Real request to a provider | Outline returned and applied | Not run: needs the user's key and consent | BLOCKED |
| Real handwriting | Teacher handwriting on a pen display | Recognised or abstains | Not run: no real corpus or device session | BLOCKED |

## Demo benchmark note

At the demo's sizes (N = 200, 800, 2000), Python power iteration took 0.39–0.98 s and C++ took about 0.15 s. Process start-up dominates, so Complexity Studio reports that the fitted curves are not meaningful. This is expected and honest. Larger N would show the growth, but would slow the demo test.
