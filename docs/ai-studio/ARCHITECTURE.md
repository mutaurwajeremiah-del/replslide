# AI Studio architecture and decision log

## Flow

```
Teacher prompt + settings (StudioRequest)
   -> router.plan_from_request        intent, modules, topic, duration          (offline)
   -> service.gather_research         curated library + teacher-linked videos   (offline, no network)
   -> service.build_artifacts
        pedagogy_engine.build_lesson_plan   offline scaffold for the topic
        [provider needs network?] consent check -> provider.generate_structured(system, user)
                                   -> outline.parse_outline (strict) -> apply_outline
        builders: code (Python + C++), diagram -> whiteboard, DeckSpec, lesson notes
        pptx_builder.build_pptx_from_deck_spec -> .pptx
   -> service.validate_all            outline issues, pedagogy lint, DeckSpec validation, PPTX QA
   -> package (lesson/student pack)
```

State lives in `StudioProjectState` and is saved to `<project>/.pw/ai_studio/state.json` with numbered revisions (`infrastructure/ai_studio/storage.py`).

## Main modules

| Module | Responsibility |
|---|---|
| `application/ai_studio/router.py` | Classifies intent with whole-word keyword rules, picks modules, extracts the topic and duration. |
| `application/ai_studio/pedagogy_engine.py` | Builds the offline lesson-plan scaffold and lints it. |
| `application/ai_studio/outline.py` | The provider prompt, and strict parsing of the provider's JSON outline. |
| `application/ai_studio/research_library.py` | Curated teaching-method references and teacher-linked videos. |
| `application/ai_studio/consent.py` | Transmission manifest, digest and consent token. |
| `application/ai_studio/builders.py` | Code artifacts, diagram, DeckSpec, lesson markdown, pack options. |
| `application/ai_studio/service.py` | Orchestrates the flow above. |
| `domain/ai_studio/*` | Data contracts (see [ARTIFACT_CONTRACTS.md](ARTIFACT_CONTRACTS.md)). |
| `infrastructure/ai_studio/provider_http.py` | Provider adapters. |
| `infrastructure/ai_studio/secrets_store.py` | API key storage. |
| `infrastructure/powerpoint/pptx_builder.py`, `pptx_qa.py` | DeckSpec to PPTX, and PPTX inspection. |
| `ui/dialogs/ai_studio_dialog.py` | The seven-tab dialog: Create, Plan, Research, Build, Preview, Validate, Package. |

## Decision log

Each entry gives the affected requirement, the decision and the reason.

1. **Provider calls use raw HTTP (`urllib`), not vendor SDKs.** §10. One adapter file serves five providers, and adding SDKs would add dependencies to the packaged app. The Anthropic adapter follows the current API shape: model `claude-opus-5-5`, `anthropic-version: 2023-06-01`, `stop_reason == "refusal"` handling, and only `text` content blocks are read.
2. **The provider drafts only the lesson outline.** §2.2, §5. Objectives, misconceptions, polls and suggested sources come from the provider; slides, code, the diagram and the PPTX are still built locally from that outline. One small, validated JSON request keeps consent meaningful and output checkable. A reply that fails validation leaves the offline draft in place and records a warning.
3. **Research is offline only.** §3. `gather_research` makes no network request, even when `allow_external_research` is on. It returns five curated teaching-method papers (marked unverified, because nothing re-checks them at run time) and any video URL the teacher typed. Web or YouTube search would need a search API and its own consent flow; that is not built.
4. **No invented media or citations.** §3.2, §8.3. The baseline inserted a fixed YouTube clip and fixed citations when none were found. Both are removed: the media slide appears only for a teacher-linked video, and an empty source list is stated plainly.
5. **Every source is marked unverified unless something verified it.** §3.2. Notes, the citation slide and the Validate tab (`SOURCES_UNVERIFIED`, info) say so.
6. **The API key lives in Windows Credential Manager.** §10. The baseline store needed `keyring`, which is not in `requirements.txt`, so keys could not be saved wherever it was missing. `default_secret_store()` uses the Windows store on Windows, `keyring` if installed elsewhere, and otherwise an in-memory store with a logged warning.
7. **Math Ink Stage 5 is optional at start-up.** §7. It needs NumPy, which ships with matplotlib in the packaged app but is not in `requirements.txt`. Without NumPy the app starts and Math Ink uses the earlier stages.
8. **PPTX is written with the standard library.** §4. There are no `python-pptx` or Node dependencies. See [PPTX_PIPELINE.md](PPTX_PIPELINE.md).
9. **Skills are folders: instructions plus checks.** §9. Twelve built-in skills live in `resources/skills/`. Each has a SKILL.md whose short brief reaches the provider prompt (inside the consented bytes) and validators in Python that check the output. Teachers can switch skills off, change their settings, edit copies and add their own in Skill Studio; copies live in `%APPDATA%\ReplSlide\skills` and are ignored in safe mode. See [SKILLS.md](SKILLS.md).
10. **Rendered QA uses desktop PowerPoint, not LibreOffice.** The teachers this app serves already have PowerPoint, and rendering through it shows what they will see. The first real render found that PowerPoint refused our decks (wrong `.rels` content type), which no zip-level check had caught.
