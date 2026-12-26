# AI Studio skills

A skill is one folder that teaches AI Studio part of the job: designing slides, planning a lesson, writing a quiz, checking a deck. Each skill has two halves:

- **Instructions** (`SKILL.md`). Its "Brief for the AI" section goes with the request whenever the skill is active: when a lesson is built, when you ask for a change to it (by key, on this computer, or copied into a chatbot), and to your own assistant over MCP. Before anything is sent you can read it under "Show Details" in the consent box.
- **Checks** (`validators` in `manifest.json`). Python checks in `application/ai_studio/skill_validators.py` that look at what came out. Their findings appear in AI Studio's Validate tab, labelled with the skill's name.

Some skills also write files. For example, Lesson Planner writes `notes/lesson_plan.md` and Assessment Designer writes a quiz with a separate answer key.

## Folder layout

```
<skill-folder>/
  SKILL.md          name/description header, the rules, and "## Brief for the AI" (max 900 characters reach the AI)
  manifest.json     id, version, stage, activation_triggers, activation_keywords, dependencies, validators, settings, provenance
  references/       notes the skill is based on (shown in Skill Studio's Files tab)
  templates/        Markdown templates with {placeholders} (optional)
  schemas/          JSON Schemas the skill's output must match (optional)
  examples/         small worked examples (optional)
```

## The twelve built-in skills

| Folder | Stage | Switched on by | What it checks or writes |
|---|---|---|---|
| research-media-curator | research | research or video plans; "sources", "citations", "video" | provenance of every source; video start times must come from the link, the teacher's text or metadata, never guessed; writes `notes/source_register.md` |
| master-teacher | planning | lectures, lessons, tutorials, teaching bundles | objectives are observable (no "understand"); each objective has evidence beyond exposure |
| lesson-planner | planning | lesson plans, teaching bundles (needs master-teacher) | timing adds up; no long block without a check; writes `notes/lesson_plan.md` |
| presentation-storytelling | planning | any deck | opening question and closing takeaway for lectures, tutorials and workshops; drops empty "Questions?" slides; skipped for the "Concise reference" style |
| active-learning-designer | pedagogy | polls, interactive lessons | poll options, answer in the options, a distractor tag per wrong option; no long stretch without interaction |
| assessment-designer | pedagogy | quizzes, assessments, teaching bundles | items aligned to objectives at more than one level; answers kept out of the learner file; writes `assessment/assessment.md` and `answer_key.md` |
| concept-explainer | pedagogy | "explain", "intuition", "worked examples" | intuition, definition, worked examples, counterexample, misconceptions; writes `notes/concept_explanation.md` |
| technical-lesson-designer | pedagogy | live coding, interactive lessons (needs master-teacher) | code on slides kept short; video budget; writes `notes/lesson_blueprint.json/.md` (matches `schemas/blueprint.schema.json`) |
| presentation-design | design | any deck | words per slide, runs of the same layout, bullet-heavy decks, label titles, theme contrast |
| visual-explainer | design | diagrams, whiteboards | diagram size; picks a visual form for the topic |
| pptx-builder | build | any deck (needed by pptx-visual-qa) | deck spec saved beside the deck and valid against `schemas/deckspec.schema.json`; no missing pictures |
| pptx-visual-qa | validation | any deck | every title and bullet reached the PPTX; no empty slides; slides rendered through PowerPoint and inspected for blank, clipped, sparse or crowded slides |

## Your own skills

Your own skills, and built-in ones you have edited, are sent last and marked as yours, so they win when they disagree with a built-in rule. A model running on this computer is given a shorter set: all of yours, then the built-in rules that shape a lesson most.

A change uses the skills the lesson was built with, plus any your words call for ("add two sources" brings in the research skill). A skill you switch off stops being sent straight away.

Skill Studio (Tools → Skill Studio…, or the Skills… button in AI Studio) lists every skill. From there you can:

- **Turn a skill off** by unticking it. Skills that depend on it are skipped, and the reason is given.
- **Change its settings**, for example the words-per-slide limit. The form is generated from the manifest.
- **Edit its instructions or manifest.** The first save copies the built-in skill to `%APPDATA%\ReplSlide\skills\<folder>`, and your copy is used from then on. *Reset to Built-in* moves your copy to `_removed\`; nothing is deleted.
- **Create a new skill** from `_template`, or **import a folder**. User skills get the id `user.<folder>`.
- **Try a request** to see which skills would run for it, and why.

Safe mode (`--safe`) ignores the user skills folder.

Rebuild a deck from its saved spec with `python tools/build_deck.py spec.json out.pptx --check [--render DIR]`.

Third-party repositories studied while writing these skills, with licences and what was taken: [THIRD_PARTY_SKILLS.md](THIRD_PARTY_SKILLS.md).
