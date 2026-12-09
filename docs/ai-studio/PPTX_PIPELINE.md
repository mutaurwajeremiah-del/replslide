# PPTX pipeline

## Separation of design and generation (spec §4.1)

Design decisions live in the `DeckSpec`: slide order, layout names, theme tokens, builds, hidden flags and notes. `infrastructure/powerpoint/pptx_builder.py` only translates a validated `DeckSpec` into OOXML. It uses the Python standard library (`zipfile`, `xml.sax.saxutils`, `zlib`), with no `python-pptx` and no Node. The output is deterministic for the same spec.

## What the builder writes

| Spec feature | OOXML |
|---|---|
| Text | Native `p:sp` text boxes; every bullet is a separate paragraph, so it stays editable. |
| Builds | `p:timing` with a per-paragraph fade (`p:bldP build="p"`). |
| Hidden slide | `show="0"` on the slide. |
| Table | Native `a:tbl` in a graphic frame. |
| Chart | A native chart part (`c:chartSpace`) linked from a graphic frame, editable in PowerPoint. |
| Shapes | Native preset shapes with theme-role colours. |
| Video | A poster picture with `a:videoFile r:link` to the external URL (linked, not embedded). |
| Notes | A notes slide per slide, with marked sections: `--- SHAREABLE NOTES ---`, `--- PRESENTER ONLY ---` and `--- PRESENTER CUES ---`. |
| Theme | A theme part generated from `DeckThemeTokens` (`studio_light`, `slate_clean`, `high_contrast`, `chalk_dark`). |

Files are written atomically: a temporary file, then a replace with retry.

## Quality gates (spec §4.5)

`infrastructure/powerpoint/pptx_qa.py: inspect_pptx(path, spec=...)` opens the package and checks:

- the required parts and relationships are present;
- the slide count and hidden slides match the spec;
- every slide has a title;
- shapes stay inside the slide and do not collide;
- fonts are not too small, and text is not at risk of overflowing;
- slides are not flattened into one picture (editability).

It reports the native table, chart and text-shape counts and the animated slides. The codes are listed in [ARTIFACT_CONTRACTS.md](ARTIFACT_CONTRACTS.md). A visual render step is available when a renderer (for example LibreOffice `soffice`) is passed in; nothing passes one by default, so `visual_render_status` is `skipped`.

## Demo fixture (spec §4.6)

`tools/build_ai_studio_demo.py` builds the eigenvalues demo deck. In the run on 2026-12-09, PPTX QA reported OK on this deck:

- 9 slides, with builds on slides 2 and 6;
- one hidden slide (7);
- one media slide (8), linking the teacher-supplied clip `https://www.youtube.com/watch?v=PFDu9oVAE-g`;
- 1 native table, 1 native chart and 25 native text shapes;
- marked shareable and presenter notes, and a citation slide.

## With and without PowerPoint

- **With PowerPoint installed:** the generated `.pptx` is a normal file. Open it in PowerPoint or present it through ReplSlide's existing PowerPoint (COM) path. AI Studio itself does not start PowerPoint.
- **Without PowerPoint:** generation and QA need no Office at all. ReplSlide's static backend shows the deck outline, and `StdlibOutlineBackend` reads it in the demo.

**Not verified in this build:** opening the generated deck in PowerPoint and watching the builds, the hidden slide and the linked video play. PowerPoint is single-instance on the user's machine, so this was left for the user to check.
