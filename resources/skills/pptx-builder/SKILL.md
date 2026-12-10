---
name: pptx-builder
description: Deterministic, native, editable PowerPoint output from a DeckSpec JSON source. Owns slide schemas, supported slide types, native text/shape/chart/table output, theme tokens, asset placement, speaker notes and rebuildable sources.
---

# PPTX Builder

ReplSlide has **one** PPTX engine: `infrastructure/powerpoint/pptx_builder.py`. It writes
Office Open XML with the Python standard library (no python-pptx, no Node). This skill is
the contract around that engine; it does not add a second one.

## Why one engine (decision record)

Two outside skills were studied (both MIT): Rich627/slides-skill (Node + pptxgenjs, 15 slide
types, LibreOffice render loop) and siril9/presentation-skill (Node/Python runtime, outline
JSON, rendered QA). Both generate native, editable PPTX from a JSON source, which is the
same architecture ReplSlide already has. Adding either would bring a Node runtime into a
packaged Windows app for features the existing engine already covers. Their *ideas* were
adopted (source-of-truth JSON beside the deck, rebuild instead of patching, estimator plus
render as the final check); no code was copied. Details: `THIRD_PARTY_SKILLS.md`.

## Input: the DeckSpec

Schema: `schemas/deckspec.schema.json` (schema_version 1). Contract in code:
`domain/ai_studio/deck_spec.py`. Example: `examples/minimal_deckspec.json`.

Supported slide layouts: `title`, `bullets`, `two_column`, `code_compare`, `chart_table`,
`shapes_diagram`, `media`, `poll`, `citations`. Per slide: `title`, `subtitle`, `bullets`,
`right_bullets`, `code_blocks`, `table`, `chart`, `shapes`, `image`, `media`,
`speaker_notes`, `citations`, `hidden`, `cues`.

## Output guarantees

- Text, tables, charts and shapes are native, editable PowerPoint objects (no flattened
  slide pictures).
- Speaker notes are written for every slide that has them.
- The DeckSpec JSON is written next to the deck (`*.deckspec.json`): it is the source.
  To change a deck, edit the spec and rebuild — never patch the PPTX.
- Theme comes from `DeckThemeTokens` (colours, fonts, sizes). Users pick a theme;
  nothing is hard-coded per deck.
- Rebuild from the command line: `python tools/build_deck.py spec.json out.pptx`.

## Errors

- An invalid spec is reported with codes (`DECK_*`, `SLIDE_*`) before anything is written.
- A missing picture file is an error (`SKILL_BUILDER_MISSING_ASSET`); the slide is not
  silently dropped.
- A successful write is **not** "done": `pptx-visual-qa` must pass first.

## Brief for the AI

Slide content you return is rebuilt into a native, editable PowerPoint deck by the app. Keep
facts, numbers and wording in the JSON fields; do not describe layouts in prose or invent
slide geometry. Do not reference images or files that the teacher did not provide.

## Validators

`builder.rebuildable_source`, `builder.spec_schema`, `builder.missing_assets`.
