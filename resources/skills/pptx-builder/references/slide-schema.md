# Slide schema quick reference

The full machine schema is `../schemas/deckspec.schema.json`. This page is for people.

| Field | Type | Used by layouts |
|---|---|---|
| `slide_id` | string, unique | all |
| `layout` | one of the nine layouts | all |
| `title` | string, required | all |
| `subtitle` | string | title, bullets |
| `bullets` | list of strings | bullets, poll (options) |
| `right_bullets` | list of strings (right column; `bullets` is the left) | two_column |
| `code_blocks` | list of `{language, code, caption, highlight_lines}` | code_compare |
| `table` | `{headers, rows}` | chart_table |
| `chart` | `{kind: line/bar, title, x_axis_label, y_axis_label, categories, series[{name, values}]}` | chart_table |
| `shapes` | list of `{kind, text, role, x_pct, y_pct, w_pct, h_pct}` (fractions of the slide) | shapes_diagram |
| `image` | `{path_or_url, alt_text, provenance, caption}` | any |
| `media` | `{title, creator, url, local_path, start_time, end_time}` | media |
| `speaker_notes` | string | any |
| `citations` | list of source ids | any |
| `hidden` | bool | any |

Absolute geometry (EMU positions) is the builder's job; the spec only gives shapes as fractions of the slide.
