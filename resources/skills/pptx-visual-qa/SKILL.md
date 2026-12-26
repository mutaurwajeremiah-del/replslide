---
name: pptx-visual-qa
description: Quality control for generated decks — structure, overflow, overlap, clipping, font size, contrast, alignment, whitespace, repetition, missing assets, broken references, empty slides, source-content retention, and inspection of the rendered slides.
---

# PPTX Visual QA

A deck is **not finished because the file was written**. It is finished when the
structural checks pass *and* the slides have been rendered and looked at.

## Two layers

1. **Structural QA (every build, offline).** `infrastructure/powerpoint/pptx_qa.py` opens the
   package and checks: required OOXML parts, broken relationships, shapes off the slide,
   fonts below the minimum, text overflow risk, flattened (picture-only) slides, shape
   collisions, omitted titles, hidden-slide mismatches. This skill adds:
   empty slides, source-content retention (every spec title and bullet is in the PPTX),
   missing picture files, repeated layouts.
2. **Rendered inspection (when PowerPoint is installed).** *Validate → Render && Inspect
   Slides* exports every slide to PNG through PowerPoint (read-only, hidden window) and
   checks the pixels: blank slides, content touching the slide edge (clipping), and slides
   whose content fills almost nothing (excess whitespace) or almost everything. The PNGs
   are kept in `presentation/render/` so the teacher can look at them.

If rendering is not available (no PowerPoint, or the teacher has not run it yet), the
Validate tab says **"Slides not visually inspected"**. That is a warning, never a pass.

## What counts as a failure

| Check | Severity |
|---|---|
| Missing OOXML part, broken relationship, missing picture | error |
| Text below 14 pt, low contrast, empty slide, spec text missing from PPTX | error |
| Overflow risk, overlap, off-slide shape, content touching the edge | warning |
| Layout repeated, excessive whitespace, not visually inspected | warning |

## Fix loop

Fix the **source** (DeckSpec) and rebuild; never patch the PPTX by hand. Re-run QA after
each rebuild. Shorten text or split the slide rather than shrinking fonts.

## Brief for the AI

Keep every slide short enough to fit: titles under 70 characters, at most 6 short bullets (about
40 words in all), code snippets at most 12 lines. The app renders and inspects every slide and
rejects overflowing or empty slides.

## References

- `references/qa-checklist.md` — the full checklist with how each item is detected.

## Validators

`qa.content_retention`, `qa.empty_slides`, `qa.missing_assets`, `qa.rendered_inspection`.
