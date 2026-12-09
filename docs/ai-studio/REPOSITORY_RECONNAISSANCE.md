# Repository reconnaissance (AI Studio rebuild)

Spec reference: [REPLSLIDE_AI_STUDIO_MASTER_BUILD_SPEC.md](REPLSLIDE_AI_STUDIO_MASTER_BUILD_SPEC.md) §1 and the "Architecture reconnaissance deliverable".

This rebuild started from `spec/ai-studio-master-build` (commit `3ac3451`). That commit was imported onto current `master` as one baseline commit and then reviewed and reworked file by file. This page records what already existed and what AI Studio reuses.

## Layering (unchanged)

| Layer | Folder | Rule |
|---|---|---|
| Contracts | `contracts/` | Settings schema, command registry, test fakes. No Qt. |
| Domain | `domain/` | Pure data and algorithms. No Qt, no I/O. |
| Application | `application/` | Services and the `WorkspaceController`. No widgets. |
| Infrastructure | `infrastructure/` | Files, processes, PowerPoint COM, HTTP, OS credential store. |
| UI | `ui/` | PySide6 widgets and dialogs. No hex colour literals (enforced by a test); colours come from `design/design_tokens.json`. |

`core/atomicio.py` provides atomic writes. All AI Studio artifacts are written through it.

## Existing services AI Studio reuses

| Need | Existing service | Used by |
|---|---|---|
| Two-language runtime and memory comparison | `application/benchmark_service.py` (`BenchmarkService`, Complexity Studio) | Generated Python/C++ code, `build_complexity_study_spec`, demo |
| Polls | `application/polls.py` (`PollService`) | Lesson plan polls, demo |
| Whiteboard | `domain/whiteboard.py` | `export_diagram_to_whiteboard` |
| Math Ink stages 1–4 and 6 | `domain/math_ink.py` (`Recogniser` protocol, `MathInkService`) | Stage 5 registers as a recogniser in front of the existing ones |
| Lesson/student packs | existing pack export (`tools/verify_pack.py` checks it) | `build_lesson_package_options` |
| PowerPoint control | `infrastructure/powerpoint/` (COM backend, static backend, fake backend) | Unchanged. AI Studio writes `.pptx` files; it does not drive PowerPoint. |
| Settings | `contracts/settings_schema.py` | 12 `ai_studio.*` keys |
| Commands | `contracts/commands.py` | `tools.ai_studio` (Ctrl+Shift+A) |

## What the baseline branch added (and what happened to it)

| Area | Files | Outcome in this rebuild |
|---|---|---|
| Domain contracts | `domain/ai_studio/models.py`, `deck_spec.py`, `skill_manifest.py` | Kept. Fixed: strings were accepted as lists and split into characters; claims defaulted to "grounded". |
| Router | `application/ai_studio/router.py` | Reworked: whole-word matching, topic extraction, no hard-coded default topic. |
| Pedagogy engine | `application/ai_studio/pedagogy_engine.py` | Kept. |
| Builders | `application/ai_studio/builders.py` | Kept, with fixes: the power-iteration demo printed a wrong eigenvalue; citations and a video were invented when none were supplied. |
| Service | `application/ai_studio/service.py` | Reworked: the provider is now actually used (outline), research makes no false claims, consent covers the exact prompt. |
| Consent | `application/ai_studio/consent.py` | Reworked: digest and preview cover the exact outbound text. |
| Providers | `infrastructure/ai_studio/provider_http.py` | Kept the five adapters; hardened (see [PROVIDER_INTEGRATION.md](PROVIDER_INTEGRATION.md)). |
| Secrets | `infrastructure/ai_studio/secrets_store.py` | Added a Windows Credential Manager store; the baseline needed the `keyring` package, which is not a dependency. |
| PPTX builder and QA | `infrastructure/powerpoint/pptx_builder.py`, `pptx_qa.py` | Kept. |
| Math Ink Stage 5 | `domain/math_ink_stage5.py`, `application/math_ink_stage5_service.py` | Kept; its import is now optional because it needs NumPy, which `requirements.txt` does not list. |
| UI | `ui/dialogs/ai_studio_dialog.py`, `math_ink_dialog.py`, `ui/main_window.py` | Kept; the consent prompt now shows the exact message. |
| Docs | none | Written in this rebuild (this folder). |
