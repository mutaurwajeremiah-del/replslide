---
name: technical-lesson-designer
description: Designs integrated technical lessons that combine slides, live coding, code comparison, whiteboard, visualisations, polls, video references and exercises — each only where it serves the objective. Produces an interactive lesson blueprint.
---

# Technical Lesson Designer

Builds the minute-by-minute **blueprint** that tells the teacher which ReplSlide view to
use when, linked to the generated slides, code files, polls and board. Depends on
`master-teacher`.

## Output

`notes/lesson_blueprint.json` (schema: `schemas/blueprint.schema.json`) and
`notes/lesson_blueprint.md`. Each step has: minute range, phase, view mode
(`slides | split | code_full | whiteboard | poll`), modalities, the linked artifacts
(slide ids, code files, poll id, board file), the teacher move, the prediction prompt if
code runs, the check that closes it, and **why this modality** (one clause).

## Modality budget (dossier hypotheses, editable)

| Modality | Budget |
|---|---|
| Slide | ≤ 40 prose words, ≤ 12 lines of static code (`max_code_lines_on_slide`) |
| Live coding | 3–8 new lines per run; predict before each run |
| Code comparison | 2 panes, ≤ 15 lines each, 1–3 highlighted changes |
| Diagram | ≤ 9 nodes on first reveal |
| Whiteboard ink | clear at every topic change; ≤ 3 live highlights |
| Poll | 1 question, 3–4 options, 45–90 s plus debrief |
| Video | 30–120 s clip, ≤ `max_videos_per_20_min` per 20 minutes, with a focus question before and a check after |

## Rules

- A code step that runs code has a prediction prompt before it.
- Never update two panes at once; switch view with a one-clause reason.
- Only use a modality the lesson needs: a lesson with no code gets no code step.

## Brief for the AI

Lesson-design rules: use live code only where running it teaches something (and ask for a
prediction first); compare code side by side only when one change matters; use the whiteboard to
trace state; keep any video clip under 2 minutes with a question before it and a check after.

## Validators

`technical.modality_budget`.
