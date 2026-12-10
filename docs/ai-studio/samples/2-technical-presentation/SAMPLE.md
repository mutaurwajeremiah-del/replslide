# Sample: 2-technical-presentation

**Request:** Make a technical presentation PPTX on binary search: invariants, off-by-one bugs and complexity

**Settings changed from the defaults:** presentation_style=technical, technical_depth=deep, tone=formal

**Plan:** presentation; modules design, deck, notes; 50 min

## Skills that ran, in pipeline order

1. Presentation Storytelling [planning] - the plan includes deck
2. Presentation Design [design] - the plan includes deck
3. PPTX Builder [build] - the plan includes deck; request mentions "pptx"; needed by PPTX Visual QA
4. PPTX Visual QA [validation] - the plan includes deck

## Files

- `presentation/ai_studio_deck.deckspec.json` (deckspec)
- `notes/ai_studio_lesson.md` (lesson_notes)
- `presentation/ai_studio_deck.pptx` (pptx)

## Checks

- **info** `SOURCES_UNVERIFIED`: 5 source(s) are not independently verified (L1, L2, L3, L4, L5). Check them before citing; they are marked in the notes and citation slide.
- **warning** `SLIDE_DENSITY_HIGH`: Slide 6 ('Instructor Answer Key & Remediation (Hidden)') has 67 prose words (target <= 40-65).

Rendered-slide inspection: rendered: 8 slides, 0 findings

Built offline with the scaffold (no AI provider), so the wording is the built-in teaching text; with a provider the same skills shape the drafted content.
