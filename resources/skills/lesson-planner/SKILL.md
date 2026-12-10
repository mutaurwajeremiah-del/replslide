---
name: lesson-planner
description: Produces a coherent, timed lesson plan — objectives, prerequisites, sequence, timing, explanation segments, demonstrations, practice, formative checks, recap and extension activities.
---

# Lesson Planner

Turns the master teacher's decisions into a plan a teacher can run from the front of
the room. Depends on `master-teacher`.

## Output

`notes/lesson_plan.md` (template: `templates/lesson_plan.md`), with:

1. Objectives (with the evidence status from `master-teacher`).
2. Prerequisites.
3. A timed sequence table: minute range, phase, what the teacher does, what learners do,
   view mode (slides / split / code / board / poll), and the check that closes the block.
4. Demonstrations and worked examples.
5. Practice (by rung) and formative checks.
6. Recap: the one-sentence compression.
7. Extension: the far-transfer task for learners who finish early.

## Rules

- Segment minutes add up to the lesson duration (within `timing_tolerance_pct`, default 10 %).
- Every segment names the objective(s) it serves.
- No block longer than ~12 minutes without a check (dossier hypothesis; see master-teacher).
- The plan has practice, at least one formative check, a recap and an extension.
- It does **not** build slides. A plan request never triggers the PPTX builder.

## Brief for the AI

Lesson-plan rules: timed blocks that add up to the requested duration; each block serves a named
objective and ends with a check; include a worked example, practice, a one-sentence recap and an
extension task for fast finishers.

## Validators

`plan.timing`, `plan.sequence`.
