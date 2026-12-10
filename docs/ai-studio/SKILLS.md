# AI Studio skills: design and implementation report

This covers the skills phase: twelve teaching and presentation skills, the pipeline that runs them, Skill Studio, and the checks behind them. The skill authors' guide is [resources/skills/README.md](../../resources/skills/README.md). Third-party provenance is in [resources/skills/THIRD_PARTY_SKILLS.md](../../resources/skills/THIRD_PARTY_SKILLS.md).

## How a request flows

```
request ──► router (intent + modules) ──► select_skills ──► provider brief (if a provider is used)
                                              │
     research ─► planning ─► pedagogy ─► design ─► specification ─► build ─► validation
     curator     master-teacher           presentation-design       pptx-builder  pptx-visual-qa
                 lesson-planner           visual-explainer                        + every active
                 storytelling  active-learning, assessment,                         skill's checks
                               concept-explainer, technical-lesson
```

1. **Selection** (`application/ai_studio/skill_orchestrator.py`). A skill is switched on when its `activation_triggers` match the request kind, a plan module (`module:deck`), or `always`, or when a whole word in the request matches its `activation_keywords`. Dependencies are pulled in. A skill that is turned off in Skill Studio, or that depends on one that is, is skipped, and the reason is recorded. Skills run in stage order. Each skill records why it ran, for example "the plan includes deck; request mentions 'pptx'", and the reason appears on the Plan tab and in Skill Studio's "Try a request".
2. **Provider prompt.** Active skills add their "Brief for the AI" (at most 900 characters each) and the teacher's style choices to the outline request. The consent box shows these exact bytes and the digest covers them. Selection is deterministic, so the same request always sends the same prompt.
3. **Build.** Storytelling edits the deck spec before the PPTX is written. Skills that produce files write them after the deck (see the table in the README). All outputs are recorded in the project's provenance.
4. **Validation.** `validate_all` runs the existing deck and PPTX checks, then each active skill's validators with that skill's settings. Findings are labelled with the skill's name. A validator that crashes becomes one `SKILL_VALIDATOR_FAILED` finding; it does not stop the other checks.
5. **Rendered inspection** (`infrastructure/powerpoint/slide_render.py`). "Render & Inspect Slides" on the Validate tab exports every slide through desktop PowerPoint, which runs hidden and opens the deck read-only. It then measures the pictures: blank slides, content reaching an edge (clipping), and slides that are nearly empty or overcrowded. The background colour is read from a ring just inside the slide border. A side that every slide touches, such as a theme bar, counts as design, not clipping. Until the current deck file has been rendered, PPTX Visual QA reports `SKILL_QA_NOT_INSPECTED`, and rebuilding the deck makes the inspection stale again.

## What the teacher controls

- **Create tab:** presentation style (auto, academic lecture, technical, research talk, tutorial, workshop, concise reference), technical depth, tone and interactivity, along with the existing audience, duration and teaching mode. They are saved as `ai_studio.*` settings.
- **Skill Studio:** turn skills on or off, change each skill's settings, edit instructions or the manifest (the first save makes the teacher's own copy), reset to built-in, create or import skills, and preview which skills a request would switch on.

## One PPTX engine

ReplSlide keeps its standard-library OOXML writer. The two PPTX skills studied (Rich627/slides-skill and siril9/presentation-skill) both need Node and pptxgenjs. That would add a runtime to the packaged app and give us nothing the current writer lacks: native text, tables, charts, shapes, notes, hidden slides and build animations. What was worth taking was the practice: keep a rebuildable source beside the deck, then render and look before calling it finished. `tools/build_deck.py` rebuilds a deck from its saved spec and can render and inspect it.

## Implementation report

### Files created

- `resources/skills/<12 folders>/`: SKILL.md, manifest.json, references, plus templates/schemas/examples where a skill needs them; `_template/`; README.md; THIRD_PARTY_SKILLS.md.
- `application/ai_studio/skills.py`: skill library (bundled and user folders, switches, settings, customise/reset/create/import).
- `application/ai_studio/skill_orchestrator.py`: selection, reasons, provider brief.
- `application/ai_studio/skill_builders.py`: lesson plan, concept explanation, assessment + answer key, interactive blueprint, source register, storytelling edits, evidence map.
- `application/ai_studio/skill_validators.py`: 25 validators.
- `domain/ai_studio/json_schema_lite.py`: schema checks without a new dependency.
- `infrastructure/powerpoint/slide_render.py`: PowerPoint rendering and pixel inspection.
- `ui/dialogs/skill_studio.py`: Skill Studio.
- `tools/build_deck.py`, `tools/build_skill_samples.py`.
- `tests/unit/test_ai_studio_skills.py` (42 tests, one more gated on PowerPoint), `tests/ui/test_skill_studio.py` (4 tests).
- `docs/ai-studio/samples/`: the five samples, each with a SAMPLE.md listing its request, skills, files and check results.
- `tests/unit/test_visual_and_sources.py` (18 tests), `tests/ui/test_ai_studio_async.py` (1 test).
- `application/ai_studio/diagram_layouts.py`: Visual Explainer layouts for ten visual forms.
- `infrastructure/ai_studio/source_search.py`: OpenAlex and Wikipedia source search.

### Files changed

`domain/ai_studio/skill_manifest.py` (stage, keywords, validators, settings, provenance), `domain/ai_studio/models.py` (`presentation_style`), `application/ai_studio/service.py` (skills wired into prompt, build, validation, rendered QA), `outline.py` (distractor tags, style lines), `router.py`, `pedagogy_engine.py`, `workspace_controller.py`, `contracts/settings_schema.py`, `contracts/commands.py` (Tools → Skill Studio…), `ui/dialogs/ai_studio_dialog.py`, `ui/dialogs/ai_studio_extras.py` (background calls, Find Sources), `domain/ai_studio/deck_spec.py` (connector lines, labels), `ui/main_window.py`, `infrastructure/powerpoint/pptx_builder.py`, `pptx_qa.py`, `ReplSlide.spec` (ships `resources/skills`).

### Bugs found and fixed on the way

- **PowerPoint refused every generated deck.** The package declared `.rels` parts as `application/vnd.openxmlformats-officedocument.relationships+xml`; the correct type is `application/vnd.openxmlformats-package.relationships+xml`. Our zip checks and other readers accept the wrong type, but PowerPoint 16 would not open the file over COM. This was found by the first real render on this machine. It is fixed, structural QA now reports it as `PPTX_BAD_CONTENT_TYPE`, and a regression test covers it.
- **Code ran off the bottom of the slide.** Long lines wrap in a half-width box. The builder now fits code to the box, allowing for wrapping, and ends with "… +N lines in the editor". The render inspection found this one.
- **Arrow labels were cut** ("ma" for "map"). Labels inside arrows now shrink to fit on one line.
- **"a 30-minute lesson" gave a 50-minute plan.** The plan read the duration from the prompt, but the lesson builder used the settings default. The duration in the prompt now wins.
- **"interactive lesson … with live coding" wrote no code files.** The interactive-lesson route now includes the code module when the request asks for code.
- **The layering check (`tools/verify_pack.py`) failed on the new files.** Rendered QA read pictures with Qt below the UI layer; it now uses a small standard-library PNG reader (PowerPoint exports palette PNGs; about 1.2 s per slide on a background thread). The PowerPoint renderer and the source search were added to the checker's lists of files allowed to use automation and the network, beside their existing siblings.
- **Ask AI never answered in the app.** It stayed on "Choosing features...". The background worker had no owner, so Python could collect it before it ran; tests did not catch it because they run these calls inline. The worker is now kept until it finishes, and a new test runs the call on a real thread (`tests/ui/test_ai_studio_async.py`). This also affected the other AI Studio calls that use the same helper (media search, AI pictures, provider calls). Found during live check E8.

### Skills: implemented vs documented

All twelve are **implemented** and fully automated. Each has instructions that reach the provider, at least one validator with tests, and settings in Skill Studio. Nine also write their own output or edit the deck. The other three (Master Teacher, Active Learning Designer and Presentation Design) work through the provider brief and their validators.

Two skills started as partly automated and were finished on 2026-12-10:

- **Visual Explainer** now draws the form it picks. It no longer only names it. The diagram slide is built as native, editable PowerPoint shapes and connectors, in one of ten forms: process flow, tree, timeline, comparison, cycle, concept map, structure diagram, geometric construction, graph, and visual metaphor. The labels come from the lesson's worked-example steps, objectives and contrasting cases. The same nodes go to the whiteboard (`application/ai_studio/diagram_layouts.py`). All ten forms were rendered in PowerPoint and checked by eye. Turning the skill off gives the classic three-step flow.
- **Research & Media Curator** now searches the web for sources: OpenAlex for scholarly papers and Wikipedia for overview articles (Research tab → Find Sources; `infrastructure/ai_studio/source_search.py`). Like every network call in AI Studio, it asks first and shows exactly what will be sent, which is only the search words. A source added from a search is recorded as **unverified** and stays that way until the teacher marks it checked. It appears in the source register with its DOI or link. Neither service needs a key. Both are covered by tests with a fake network only; no live search was run.

### Tests

- New: 67 tests (61 unit, 6 UI). One more is skipped unless `PW_POWERPOINT_TESTS=1`; it drives desktop PowerPoint.
- Full suite: see the end of this file.
- Real PowerPoint (16.0, this machine, 2026-12-10): the three sample decks (10, 8 and 10 slides) were rendered and inspected with no findings, after the fixes above. Before the fixes, the lecture deck would not open at all; once the content type was fixed, it showed one finding (code at the bottom edge on slide 5), which matched what was visible in the picture.

### Limitations

- Offline builds use the built-in teaching text. For topics without a built-in profile, that text is generic. With a provider, the same skills shape the drafted outline, but no provider run was possible here (no working API key), so the provider path is covered by tests with a fake provider only.
- Rendered inspection needs Windows with desktop PowerPoint. Elsewhere it reports "unavailable", and the deck keeps the `SKILL_QA_NOT_INSPECTED` warning.
- The pixel checks find blank, clipped, sparse and crowded slides. They cannot judge whether a slide is well designed; a person still has to look.
- The sample decks still carry two honest warnings from their own skills: the code slide is longer than the 12-line teaching limit, and one slide has 45 words against a limit of 40.

### Licence uncertainties

None known. All six repositories studied are MIT or Apache-2.0, and nothing was copied (see THIRD_PARTY_SKILLS.md).

### Remaining work

- A provider run with a working key, to check that the briefs actually change the drafted outline (live check E4/E5/E7/B6 territory).
- A teacher using Skill Studio for real: editing a skill, resetting it, and seeing the change in a build.

### Full test suite

2026-12-10, branch `feature/skills-phase`, Windows, `QT_QPA_PLATFORM=offscreen`: **1383 passed, 6 skipped** in 8 min 15 s. Master f3e20873 before this work: 1316 passed, 5 skipped. The extra skip is the PowerPoint-only test. `tools/verify_pack.py` reports no errors in app code.
