# Artifact contracts

All contracts are dataclasses with `to_dict()` / `from_dict()`. Parsing is tolerant of missing keys, and strict about types: a string where a list is expected is treated as an empty list, not split into characters. That bug in the baseline is fixed and covered by `test_a_string_field_is_not_split_into_characters`.

## Request and plan (`domain/ai_studio/models.py`)

| Contract | Purpose |
|---|---|
| `StudioSettings` | Audience, learner band, duration, teaching mode, theme, provider, model, endpoint, `allow_external_transmission`, `allow_external_research`, `require_citations`. |
| `StudioRequest` | Prompt, optional explicit intent, settings. |
| `StudioPlan` | Intent, modules, topic title, duration, objectives, `requires_research`, `requires_network`, missing-info questions. |
| `StudioProjectState` | Everything above, plus research, lesson plan, code, diagrams, DeckSpec, built files, provenance and validation. Saved to `.pw/ai_studio/state.json`. |

## Teaching content

`LessonPlanSpec` contains `LearningObjective`, `LessonSegment` (with timing and prediction prompts), `WorkedExample`, `MisconceptionCheck` (misconception, probe, counterexample, repair), `FormativeQuestion`, `PollSpec`, a structural compression and a far-transfer prompt.

## Research

- `ResearchSource`: `verified` defaults to `False`. `source_type` is one of:
  - `library_reference`: the built-in list;
  - `model_suggested`: from a provider;
  - `reference`.
- `VideoReference`: URL, start and end time, `requires_internet`. Only teacher-linked videos are created.
- `ClaimRecord`: `status` defaults to `"unverified"`. The baseline defaulted to `"grounded"`, which overstated what had been checked.

## Code and diagrams

- `CodeArtifactSpec`: language, file name, source, test code, `example_io`, `validation_cases` and `known_limitations`.
- `DiagramSpec`, `DiagramNode` and `DiagramEdge`: exported to the existing whiteboard format.

## DeckSpec (`domain/ai_studio/deck_spec.py`, schema version 1)

`DeckSpec` holds a title, `DeckThemeTokens` and a list of `SlideSpec`. Each slide has:

- an id, a layout, a title, bullets (left and right), and a `hidden` flag;
- speaker notes, kept apart from `shareable_notes`;
- builds;
- optional `CodeBlockSpec`, `TableSpec`, `ChartSpec` (with `ChartSeries`), `ShapeSpec`, `ImageSpec`, `VideoSlideSpec` and `PresenterCueSpec`.

`validate_deck_spec` reports these codes:

- `DECK_EMPTY_TITLE`, `DECK_NO_SLIDES`, `DECK_SCHEMA_VERSION`;
- `SLIDE_DUP_ID`, `SLIDE_EMPTY_TITLE`;
- `SLIDE_MEDIA_MISSING_SOURCE`, `SLIDE_MISSING_ALT`, `SLIDE_MISSING_PROVENANCE`.

## Provenance

`ArtifactProvenance` records, for every built file:

- the artifact id and kind;
- a request summary and the spec and output paths;
- `provider_id`, and `model_id`: the model actually used, or `offline-scaffold` when no provider was called;
- `source_ids`, third-party attributions, the creation time and the revision.

## Validation codes

| Source | Codes |
|---|---|
| Provider outline | `PROVIDER_OUTLINE_INVALID`, `PROVIDER_OUTLINE_ITEM_DROPPED` |
| Research | `SOURCES_UNVERIFIED` (info) |
| Pedagogy lint | `PED_NO_OBJECTIVES`, `PED_NO_SEGMENTS`, `PED_MONOLOGUE_RISK`, `PED_EXPERTISE_REVERSAL`, `PED_UNFADED_SCAFFOLD`, `PED_FILLER_DISTRACTOR`, `PED_UNTAGGED_DISTRACTOR`, `PED_MISSING_COMPRESSION` |
| PPTX QA | `PPTX_MISSING`, `PPTX_INVALID_OPEN`, `PPTX_MISSING_PART`, `PPTX_BROKEN_REL`, `PPTX_SLIDE_COUNT_MISMATCH`, `PPTX_HIDDEN_MISMATCH`, `PPTX_TITLE_OMITTED`, `PPTX_OUT_OF_BOUNDS`, `PPTX_SHAPE_COLLISION`, `PPTX_SMALL_FONT`, `PPTX_TEXT_OVERFLOW_RISK`, `PPTX_FLATTENED_SLIDE`, `PPTX_VISUAL_RENDER_FAILED` |

## Skill manifest (`domain/ai_studio/skill_manifest.py`)

`SkillManifest` and `SkillRegistry` define the contract from spec §9.2. `validate_skill_manifest` checks it. No skills are authored yet.
