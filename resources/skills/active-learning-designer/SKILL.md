---
name: active-learning-designer
description: Designs participation that serves the objective — prediction questions, polls, retrieval questions, think-pair-share prompts, debugging tasks, worked-example completion, conceptual comparisons and short application exercises. No interaction for its own sake.
---

# Active Learning Designer

Every interaction must answer: *what will the teacher learn from the responses, and what
will they do next?* If neither, cut it.

## Interaction types

| Type | Use when | ReplSlide tool |
|---|---|---|
| Prediction | Before running code or revealing a result | prediction prompt on a segment; poll |
| Poll (ConcepTest) | A conceptual fork where misconceptions split the room | Polls (Classroom Share) |
| Retrieval question | Start of lesson; after a break | poll `first_minute` |
| Think-pair-share | 30–70 % split on a poll (hypothesis) | debrief instructions on the poll |
| Debugging task | A bug that embodies the misconception | code file + exercise rung 4 |
| Worked-example completion | Novices, after one full example | exercise rung 3 |
| Conceptual comparison | Two cases differing in one variable | `two_column` / `code_compare` |
| Short application | End of a block; transfer | exercise rung 5, exit ticket |

## Poll rules

- One question, 3–4 options (`min_options`–`max_options`).
- The correct option is one of the options.
- Every wrong option is tagged with the misconception it detects (`distractor_tags`).
- No "all of the above" / "none of the above".
- Each poll names its learning objective and has an explanation for the debrief.
- Pacing: a check at least every `max_minutes_without_interaction` minutes (default 10).
- `interactivity_level` low/medium/high changes how many optional checks are suggested,
  never removes the essential ones.

## Brief for the AI

Interaction rules: every poll has one question, 3-4 options, one correct option that appears in
the options, and each wrong option chosen because it is what a learner with a specific
misconception would pick (say which). No "all/none of the above". Ask learners to predict
before code runs. Every interaction names the objective it checks.

## Schemas

`schemas/poll.schema.json` — the poll shape the app accepts.

## Validators

`active.poll_quality`, `active.pacing`.
