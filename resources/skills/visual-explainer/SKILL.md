---
name: visual-explainer
description: Decides when an idea should be a diagram, graph, geometric construction, process flow, comparison, timeline, concept map or visual metaphor — and keeps visuals honest.
---

# Visual Explainer

Chooses the visual form, then constrains it so it cannot mislead.

## Choose the form from what the idea *is*

| The idea is… | Form | ReplSlide target |
|---|---|---|
| A sequence of steps or states | process flow | `shapes_diagram`, whiteboard |
| A structure in memory (stack, heap, array, pointers) | structure diagram | whiteboard trace / `shapes_diagram` |
| A hierarchy or recursion | tree | whiteboard / `shapes_diagram` |
| A quantity changing with another | graph (line) | `chart_table`, Complexity Studio |
| A comparison of a few options | side-by-side / table | `two_column`, `chart_table` |
| Events in order of time | timeline | `shapes_diagram` |
| How several concepts relate | concept map | whiteboard |
| A geometric fact or a linear map | geometric construction | whiteboard, Math Ink |
| An abstract idea with a familiar analogue | visual metaphor (with its limits stated) | slide + notes |

`application/ai_studio/skill_builders.recommend_visual()` applies this table to the topic and
request and returns the form with the reason. When this skill is on, the build then **draws
that form** on the diagram slide as native, editable PowerPoint shapes and connectors
(`application/ai_studio/diagram_layouts.py`). The labels come from the lesson's own worked-example
steps, objectives and contrasting cases. The same nodes and edges are exported to the whiteboard.
Every form keeps its labelled nodes within the limit below. Turn the skill off to get the classic
three-step flow.

## Honesty constraints

- Axes start at zero for bar charts; say so when a line chart's axis does not.
- Label units on every axis; no dual axes that invite false correlation.
- Areas and lengths must be proportional to the numbers they show.
- A metaphor states where it breaks ("like a phone book — until the names are not sorted").
- A diagram shows at most `max_initial_nodes` nodes (default 9) at first; reveal more in steps.
- Every node and edge has a label placed on it, not in a legend.
- No decorative pictures; a picture must be the evidence or the object being studied.

## Brief for the AI

When you suggest a visual, name its form (process flow, tree, graph, comparison, timeline,
concept map, geometric construction) and what it must show. Keep diagrams to at most 9 labelled
nodes, give units on every axis, and say where any analogy stops being true.

## References

- `references/misleading-visuals.md` — common ways diagrams and charts mislead.

## Validators

`visual.diagram_budget`.
