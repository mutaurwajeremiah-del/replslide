# Sample: 5-interactive-lesson-blueprint

**Request:** Prepare a 40-minute interactive lesson on binary search with live coding in Python and a poll

**Settings changed from the defaults:** interactivity_level=high

**Plan:** interactive lesson; modules pedagogy, design, deck, code, diagram, whiteboard, poll, assessment, notes; 40 min

## Skills that ran, in pipeline order

1. Master Teacher [planning] - request kind is interactive lesson; request mentions "lesson"; needed by Technical Lesson Designer; needed by Lesson Planner
2. Lesson Planner [planning] - request kind is interactive lesson
3. Presentation Storytelling [planning] - the plan includes deck
4. Active Learning Designer [pedagogy] - the plan includes poll; request kind is interactive lesson; request mentions "poll", "interactive"
5. Assessment Designer [pedagogy] - the plan includes assessment
6. Technical Lesson Designer [pedagogy] - request kind is interactive lesson; request mentions "live coding", "interactive lesson"
7. Presentation Design [design] - the plan includes deck
8. Visual Explainer [design] - the plan includes diagram
9. PPTX Builder [build] - the plan includes deck; needed by PPTX Visual QA
10. PPTX Visual QA [validation] - the plan includes deck

## Files

- `assessment/answer_key.md` (answer_key)
- `assessment/assessment.md` (assessment)
- `notes/lesson_blueprint.json` (blueprint)
- `notes/lesson_blueprint.md` (blueprint_md)
- `src/binary_search.cpp` (code_cpp)
- `src/binary_search.py` (code_py)
- `tests/test_binary_search.py` (code_py_test)
- `presentation/ai_studio_deck.deckspec.json` (deckspec)
- `notes/ai_studio_lesson.md` (lesson_notes)
- `notes/lesson_plan.md` (lesson_plan)
- `polls/conceptest_poll.json` (poll_spec)
- `presentation/ai_studio_deck.pptx` (pptx)

## Checks

- **info** `SOURCES_UNVERIFIED`: 5 source(s) are not independently verified (L1, L2, L3, L4, L5). Check them before citing; they are marked in the notes and citation slide.
- **warning** `SLIDE_DENSITY_HIGH`: Slide 8 ('Instructor Answer Key & Remediation (Hidden)') has 67 prose words (target <= 40-65).
- **warning** `SKILL_TECH_CODE_ON_SLIDE`: [Technical Lesson Designer] Slide 5 shows too much code (python 14 lines, cpp 14 lines; limit 12); run longer code in the editor.

Rendered-slide inspection: rendered: 10 slides, 0 findings

Built offline with the scaffold (no AI provider), so the wording is the built-in teaching text; with a provider the same skills shape the drafted content.
