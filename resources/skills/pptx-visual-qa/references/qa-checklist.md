# QA checklist and how each item is detected

| Item | Detected by | Where |
|---|---|---|
| Text overflow | Character-count estimate per text box vs. box size | `pptx_qa.py` (`PPTX_TEXT_OVERFLOW_RISK`) |
| Element overlap | Bounding boxes of shapes on the same slide | `pptx_qa.py` (`PPTX_SHAPE_COLLISION`) |
| Off-slide shapes / clipping | Shape bounds vs. slide size; rendered pixels in the edge band | `pptx_qa.py`, `slide_render.py` |
| Font sizing | Run sizes below 14 pt | `pptx_qa.py` (`PPTX_SMALL_FONT`), DeckSpec theme |
| Contrast | WCAG ratio of text vs. background tokens | `deck_spec.validate_deck_spec` |
| Alignment | Builder places every shape on a fixed grid; not re-checked | builder guarantee |
| Excessive whitespace | Share of non-background pixels on the rendered slide | `slide_render.py` |
| Repetitive layouts | Runs of the same layout; share of bullet slides | `design.layout_variety` |
| Visual consistency | One theme per deck (tokens), fonts from the theme only | builder guarantee |
| Missing assets | Picture paths that do not exist on disk | `qa.missing_assets` |
| Broken references | Package relationships pointing at absent parts; citations naming unknown sources | `pptx_qa.py`, `qa.content_retention` |
| Empty slides | No title and no body in the spec; blank rendered slide | `qa.empty_slides`, `slide_render.py` |
| Source-content retention | Every spec title and bullet found in the slide XML text | `qa.content_retention` |
| Rendering defects | PowerPoint export fails or produces a blank image | `qa.rendered_inspection` |

The structural estimate guesses; the render is the truth. When they disagree, trust the render.
