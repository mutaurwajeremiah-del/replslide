# Sample: 1-academic-lecture-deck

**Request:** Prepare a 50-minute academic lecture on eigenvalues for second-year students as an editable PPTX with a poll

**Settings changed from the defaults:** presentation_style=academic_lecture, learner_band=intermediate

**Plan:** complete teaching bundle; modules pedagogy, design, deck, code, diagram, whiteboard, poll, assessment, notes; 50 min

## Skills that ran, in pipeline order

1. Master Teacher [planning] - request kind is complete teaching bundle; request mentions "lecture"; needed by Technical Lesson Designer; needed by Lesson Planner
2. Lesson Planner [planning] - request kind is complete teaching bundle
3. Presentation Storytelling [planning] - the plan includes deck
4. Active Learning Designer [pedagogy] - the plan includes poll; request mentions "poll"
5. Assessment Designer [pedagogy] - the plan includes assessment
6. Concept Explainer [pedagogy] - request kind is complete teaching bundle
7. Technical Lesson Designer [pedagogy] - request kind is complete teaching bundle
8. Presentation Design [design] - the plan includes deck
9. Visual Explainer [design] - the plan includes diagram
10. PPTX Builder [build] - the plan includes deck; request mentions "pptx"; needed by PPTX Visual QA
11. PPTX Visual QA [validation] - the plan includes deck

## Files

- `assessment/answer_key.md` (answer_key)
- `assessment/assessment.md` (assessment)
- `notes/lesson_blueprint.json` (blueprint)
- `notes/lesson_blueprint.md` (blueprint_md)
- `src/power_iteration.cpp` (code_cpp)
- `src/power_iteration.py` (code_py)
- `tests/test_power_iteration.py` (code_py_test)
- `notes/concept_explanation.md` (concept_explanation)
- `presentation/ai_studio_deck.deckspec.json` (deckspec)
- `notes/ai_studio_lesson.md` (lesson_notes)
- `notes/lesson_plan.md` (lesson_plan)
- `polls/conceptest_poll.json` (poll_spec)
- `presentation/ai_studio_deck.pptx` (pptx)

## Checks

- **info** `SOURCES_UNVERIFIED`: 5 source(s) are not independently verified (L1, L2, L3, L4, L5). Check them before citing; they are marked in the notes and citation slide.
- **warning** `SKILL_TECH_CODE_ON_SLIDE`: [Technical Lesson Designer] Slide 5 shows too much code (python 14 lines, cpp 14 lines; limit 12); run longer code in the editor.
- **warning** `SKILL_DESIGN_DENSITY`: [Presentation Design] Slide 3 ('Impasse: When Existing Tools Break') has 45 words of prose; the limit is 40. Move detail to the speaker notes or split the slide.

Rendered-slide inspection: rendered: 10 slides, 0 findings

Built offline with the scaffold (no AI provider), so the wording is the built-in teaching text; with a provider the same skills shape the drafted content.
