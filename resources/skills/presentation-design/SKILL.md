---
name: presentation-design
description: Design judgement for slides — audience, one point per slide, hierarchy, type, colour, density, chart and diagram choice, contrast, and variety without inconsistency. Activates for any request that produces a deck.
---

# Presentation Design

Owns how a deck *looks and reads*. It does not write the argument (that is
`presentation-storytelling`) and it does not write the PPTX (that is `pptx-builder`).

## When it runs

- Any request with a deck module (presentation, lecture, interactive lesson, teaching bundle).
- Not for a lesson plan, a concept explanation or an assessment on their own.

## Workflow

1. **Audience and purpose first.** Read `StudioSettings.audience`, `presentation_style`,
   `technical_depth` and `design_theme`. A lecture hall needs bigger type and fewer words
   than a reading deck.
2. **One point per slide.** Write each slide's point as one sentence before choosing a
   layout. If a slide makes two points it becomes two slides.
3. **Pick the layout from the content**, not from habit (see `references/layout-choice.md`):
   numbers → `chart_table`, a mechanism → `shapes_diagram`, a before/after → `two_column`
   or `code_compare`, a question to the room → `poll`.
4. **Keep one design system.** One theme per deck (`DeckThemeTokens`), one accent colour
   doing one job, at most two type families plus the code font.
5. **Vary structure, not decoration.** Change layout between neighbouring slides; do not
   change colours or fonts to fake variety.
6. **Check before handing over.** The validators below run on every build; the
   `pptx-visual-qa` skill then looks at the rendered slides.

## Rules

- Prose on a slide: at most `max_prose_words` words (default 40). Detail goes to speaker notes.
- Never more than `max_same_layout_run` slides in a row with the same layout (default 2).
- Bullet slides: at most `max_bullet_share` of the deck (default 40 %).
- Text/background contrast at least 4.5:1 (WCAG AA); body text at least 14 pt.
- Titles say the point ("Doubling n quadruples the work"), not a label ("Complexity"),
  except on title, section and reference slides.
- Charts: one message per chart, labelled axes with units, no 3-D, no decorative gradients.
- No clip art and no stock decoration that does not carry meaning.

## Avoiding the "AI deck" look

The repetitive pattern is: title → five bullet slides → "Questions?". Break it by giving
each slide a job (claim, evidence, mechanism, contrast, question, recap) and matching the
layout to the job. See `references/anti-patterns.md`.

## Brief for the AI

Design rules for any slide content you suggest: one point per slide, stated as a full-sentence
title; at most 40 words of prose per slide (detail belongs in speaker notes); numbers go in a
chart or table with units; mechanisms go in a diagram; never more than two slides in a row with
the same structure; no filler bullets, clip art or "Questions?" slides.

## References

- `references/layout-choice.md` — which layout for which job. Load when choosing layouts.
- `references/anti-patterns.md` — repetitive AI-deck patterns and their fixes.

## Validators

`design.slide_density`, `design.layout_variety`, `design.action_titles`, `design.theme_contrast`.
