---
name: assessment-designer
description: Generates assessments aligned to objectives — varied difficulty, conceptual and procedural items, misconception-targeting distractors, application and transfer tasks, answer keys, explanation-based feedback and rubrics. Keeps generation separate from grading.
---

# Assessment Designer

Writes the questions; it does **not** grade learners. Grading needs real responses and
lives elsewhere (polls show live results; a teacher marks with the rubric).

## Output (two separate files)

- `assessment/assessment.md` — the learner version: questions only.
- `assessment/answer_key.md` — answers, explanation-based feedback ("why this is right,
  what the wrong answer suggests"), and rubrics for open tasks.

Keeping them apart means the learner file can be shared without leaking answers.

## Item design

- Every item names the objective it measures.
- Difficulty varies: at least `min_difficulty_levels` distinct rungs (default 2) of
  trace → Parsons → completion → bug-hunt → transfer.
- Mix conceptual ("why…", "which statement is true…") and procedural ("compute",
  "implement") items.
- Multiple-choice distractors come from documented misconceptions, tagged.
- At least one application or transfer task.
- Open tasks have a rubric with criteria and points.

## Brief for the AI

Assessment rules: every question names the objective it measures; include easy and harder items,
conceptual and procedural; wrong multiple-choice options come from real misconceptions; include
one transfer task; give each answer with a short explanation of why it is right and what each
wrong answer suggests.

## Schemas

`schemas/assessment.schema.json`.

## Validators

`assess.alignment`, `assess.answer_key`.
