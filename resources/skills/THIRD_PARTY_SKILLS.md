# Third-party skills: provenance

The twelve built-in skills in this folder were written for ReplSlide. While designing them, six public skill repositories were studied. This file records what was read, under which licence, and what came of it.

**Nothing was copied.** No code, prompt text, templates, schemas, rubrics, examples or data from these repositories is in ReplSlide. Only general ideas were taken, such as "render every slide and look before delivering", and they are rewritten in our own words and code. Each skill's `manifest.json` repeats its entries under `provenance`, with `"copied": false`, and Skill Studio shows them on the skill's Overview tab.

Licences were checked on 2026-12-10 in two ways: the licence field GitHub's API reports for the repository, and the repository's own LICENSE file at the commit below.

| Repository | Commit studied | Licence | Used by | What was taken (ideas only) |
|---|---|---|---|---|
| [Rich627/slides-skill](https://github.com/Rich627/slides-skill) | `db697da83e97c4498e9ea1d2abbab7869308534c` | MIT | PPTX Builder, PPTX Visual QA, Presentation Storytelling | Compared its JSON spec → pptxgenjs (Node) renderer with ours, and did not adopt it. Took the idea that the render is the truth and the estimate only a guess. Read the headings of its storyline notes (one storyline per deck purpose). |
| [siril9/presentation-skill](https://github.com/siril9/presentation-skill) | `efd899c5ddf866af2ce0001c4c9340af775d4d55` | MIT | PPTX Builder, PPTX Visual QA | Compared its outline-as-source design and pinned Node/Python runtime, and did not adopt them. Took the idea of fixing the source and rebuilding until the rendered review passes. |
| [hunkim/slide-skill](https://github.com/hunkim/slide-skill) | `beae7c4c8ec21241076411a49f7968f862154969` | MIT | Presentation Design | One point per slide; split a slide that tries to say too much. |
| [njh20030605-code/slidor-style-skill](https://github.com/njh20030605-code/slidor-style-skill) | `cff22ae336565a8289f58b697ce8c7eb41fe5178` | MIT | Presentation Design | Skimmed for design-system ideas: a small set of named layouts, chosen by what the slide has to show. |
| [learning-commons-org/agent-skills](https://github.com/learning-commons-org/agent-skills) | `1f65ee88457e27cabf81e01dbd41abcf7cd73764` | Apache-2.0 | Master Teacher, Lesson Planner, Assessment Designer | Read the lesson-plan audit lenses (evidence of learning, instructional arc, practicality) and the check-for-understanding notes (distractors built from misconceptions, a next step for each wrong answer). |
| [kunbo928/k-teach](https://github.com/kunbo928/k-teach) | `005b421252f752f9a4c62903efb872e617836f2d` | MIT | Master Teacher | A structured teaching loop, and tracking evidence of what the learner can do instead of what they were shown. |

## Notes on the licences

- **Apache-2.0 (learning-commons-org/agent-skills).** The repository has a NOTICE file. It reads "Copyright 2026 Anthropic, PBC and Learning Commons". Apache-2.0 asks redistributors of the work, or of derivative works, to keep the NOTICE. ReplSlide redistributes nothing from that repository, so the NOTICE obligation does not apply. It is recorded here so the provenance stays complete.
- **MIT (the other five).** MIT asks that the copyright and permission notice go with copies or substantial portions of the software. No portion was copied, so no notice needs to ship. The repositories are credited here anyway.

## Decisions taken after reading them

- **One PPTX engine.** Both PPTX repositories render with Node (pptxgenjs) and check with LibreOffice. ReplSlide keeps its own standard-library OOXML writer (`infrastructure/powerpoint/pptx_builder.py`). A second engine would add a Node runtime to the packaged app for features we already have. The idea we did take is to render every slide and inspect the pictures; we do it with desktop PowerPoint, which teachers using ReplSlide already have (`infrastructure/powerpoint/slide_render.py`).
- **Instructions plus code.** Each skill's SKILL.md tells the AI what to do. The skill's validators, written in Python (`application/ai_studio/skill_validators.py`), then check what came out. The validators are what make a skill more than advice.

## Licence uncertainties

None known. If a repository changes its licence later, these entries still describe the commit that was read.
