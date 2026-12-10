---
name: {folder}
description: {description}
---

# {name}

Write here, in your own words, how you want AI Studio to work for this kind of request.
Keep it short: a few rules are followed better than a long essay.

## When it runs

By default this skill runs for **every** request (`"activation_triggers": ["always"]` in
manifest.json). To run it only sometimes, replace `always` with request kinds
(`presentation`, `lesson_plan`, `concept_explanation`, `assessment`, `poll`, `research`,
`interactive_lesson`, `complete_teaching_bundle`), modules (`module:deck`, `module:poll`, …),
or add words to `activation_keywords`.

## Brief for the AI

Replace this paragraph with the rules an AI provider should follow when this skill is active
(for example your department's notation, your preferred examples, or words to avoid). Only this
section is sent, and only when you use an online provider and confirm the consent box.

## References

Put longer notes in `references/` and mention them here.
