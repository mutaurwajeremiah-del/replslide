# Choosing a layout from the slide's job

ReplSlide's builder supports these layouts (`SlideSpec.layout`):
`title`, `bullets`, `two_column`, `code_compare`, `chart_table`, `shapes_diagram`, `media`,
`poll`, `citations`.

| Slide job | Layout | Notes |
|---|---|---|
| Open the talk, name the question | `title` | Title + one-line subtitle. |
| A claim with 2–4 short supports | `bullets` | Rows of one bold noun + one line. Use sparingly. |
| Before vs after, naive vs fixed, case A vs case B | `two_column` | Same order of items on both sides. |
| Broken vs fixed code, language A vs B | `code_compare` | ≤ 12–15 lines per side; highlight only what changed. |
| Numbers, measurements, a comparison table | `chart_table` | Native chart or table; axis labels and units. |
| A mechanism, process, memory picture, tree | `shapes_diagram` | ≤ 7–9 nodes on first reveal; labels on the shapes. |
| A short clip or a picture that is the evidence | `media` | Picture needs alt text and provenance. |
| A question the room answers | `poll` | 3–4 options, each wrong option tied to a misconception. |
| Sources | `citations` | Every source with its verification status. |

## Type and spacing (defaults in `DeckThemeTokens`)

- Title 30 pt, body 20 pt, code 14 pt; never body below 14 pt.
- One accent colour for the one thing to look at; muted colour for secondary text.
- Leave space: a slide that is 70 % full is usually right; 100 % full is a handout.

## Charts

| Message | Chart |
|---|---|
| Change over a continuous variable (input size, time) | line |
| Compare a few categories | bar (sorted) |
| Part of a whole, ≤ 4 parts | bar or a single stacked bar — avoid pie charts |
| Exact values matter | table |

Every chart: title states the finding, axes labelled with units, the source in the footer.
