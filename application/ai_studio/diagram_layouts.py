"""Visual Explainer layouts: draw the chosen visual form as native, editable slide shapes.

``recommend_visual`` (skill_builders) picks a form for the topic: process flow, tree, timeline,
comparison, cycle, concept map, structure diagram, geometric construction, graph or visual
metaphor. ``diagram_for`` turns that form plus the lesson's own words into a ``DiagramSpec``
(nodes and edges, also exported to the whiteboard), and ``shapes_for`` lays it out on a 16:9
slide as PowerPoint shapes and connectors.

Positions are fractions of the slide. The content area is y 0.22-0.92 below the title.
Every layout keeps its labelled nodes at or under nine, the Visual Explainer's default
first-reveal limit.
"""
from __future__ import annotations

import math
import re
from typing import Iterable, List, Optional, Sequence, Tuple

from domain.ai_studio.deck_spec import ShapeSpec
from domain.ai_studio.models import DiagramEdge, DiagramNode, DiagramSpec

from application.ai_studio.topics import scaling_profile, structure_example

#: forms this module can draw (anything else falls back to a process flow)
FORMS = (
    "process flow",
    "tree",
    "timeline",
    "comparison",
    "cycle",
    "concept map",
    "structure diagram",
    "geometric construction",
    "graph (line chart)",
    "visual metaphor",
)

#: whiteboard canvas the DiagramNode pixel positions refer to
BOARD_W, BOARD_H = 960.0, 540.0

_TOP, _BOTTOM = 0.24, 0.90


def _short(text: str, limit: int = 40) -> str:
    """A node label: the first clause, at most ``limit`` characters, whole words."""
    t = " ".join(str(text).split())
    # "Subgoal 2 (Probe midpoint): ..." -> "Probe midpoint"; "Step 3: ..." -> the rest
    m = re.match(r"^(?:sub-?goal|step|stage)\s*\d+\s*\(([^)]+)\)", t, re.IGNORECASE)
    if m:
        t = m.group(1)
    t = re.sub(r"^(?:sub-?goal|step|stage)\s*\d+\s*[:.)-]\s*", "", t, flags=re.IGNORECASE)
    t = re.split(r"(?<=[.;:])\s", t, maxsplit=1)[0].rstrip(".;:")
    if len(t) <= limit:
        return t
    cut = t[: limit - 1].rsplit(" ", 1)[0]
    return (cut or t[: limit - 1]) + "…"


def _clean(items: Iterable[str], n: int) -> List[str]:
    out: List[str] = []
    for it in items:
        s = _short(it)
        if s and s.lower() not in {o.lower() for o in out}:
            out.append(s)
        if len(out) >= n:
            break
    return out


def canonical_form(form: str) -> str:
    f = (form or "").strip().lower()
    for known in FORMS:
        if f == known or f.split(" (")[0] == known.split(" (")[0]:
            return known
    return "process flow"


# -- what goes in the boxes ------------------------------------------------------------------


def _labels(form: str, topic: str, steps: Sequence[str], ideas: Sequence[str], contrast: str) -> Tuple[List[str], dict]:
    """Node labels for a form, from the lesson's own steps and ideas where it has them."""
    topic_s = _short(topic, 32) or "The idea"
    extra: dict = {}
    if form == "process flow":
        return (_clean(steps, 6) or ["Input", "Check the condition", "Apply one step", "Output"]), extra
    if form == "timeline":
        return (_clean(steps, 4) or _clean(ideas, 4) or ["First idea", "Refinement", "Current form"]), extra
    if form == "cycle":
        return (_clean(steps, 5) or ["Predict", "Run", "Observe", "Explain"]), extra
    if form == "tree":
        return [topic_s, "Smaller problem", "Smaller problem", "Base case", "Base case", "Base case", "Base case"], extra
    if form == "comparison":
        a, _, b = str(contrast).partition("|")
        left, right = _short(a) or "Option A", _short(b) or "Option B"
        extra["points"] = _clean(ideas, 2)
        return [left, right], extra
    if form == "concept map":
        return [topic_s] + (_clean(ideas, 6) or ["Definition", "Example", "Non-example", "Where it is used"]), extra
    if form == "structure diagram":
        cells, more = structure_example(topic)
        return cells, more
    if form == "geometric construction":
        eig = "eigen" in topic.lower()
        return (["v", "A v = λ v"] if eig else ["v", "T(v)"]), {"axes": ("x", "y")}
    if form == "graph (line chart)":
        prof = scaling_profile(topic)
        return (list(prof["curves"]) if prof else ["Slower growth", "Faster growth"]), {"axes": ("input size n", "time")}
    # visual metaphor: the analogy, with where it breaks stated
    return ["Familiar idea", "Where it matches", "Where it breaks", topic_s], extra


def diagram_for(
    topic: str,
    form: str,
    *,
    steps: Sequence[str] = (),
    ideas: Sequence[str] = (),
    contrast: str = "",
    reason: str = "",
    equations: Sequence[str] = (),
) -> DiagramSpec:
    """A DiagramSpec in the given visual form; ``extra`` records the form for the slide layout."""
    form = canonical_form(form)
    labels, extra = _labels(form, topic, steps, ideas, contrast)
    spec = DiagramSpec(
        id="diag_notional",
        title=f"{form[0].upper()}{form[1:].split(' (')[0]}: {_short(topic, 48)}",
        caption=f"Visual Explainer chose a {form}" + (f" because {reason}." if reason else "."),
        equations=list(equations),
    )
    spec.extra.update({"form": form, "labels": list(labels), **extra})
    shapes = shapes_for_labels(form, labels, extra)
    # nodes and edges for the whiteboard come from the same layout (timeline dots are markers, not nodes)
    node_shapes = [
        s for s in shapes
        if s.kind != "line"
        and (s.role != "label" or form in ("geometric construction", "graph (line chart)"))
        and not (form == "timeline" and s.kind == "ellipse")
    ]
    for i, sh in enumerate(node_shapes, start=1):
        spec.nodes.append(
            DiagramNode(
                f"n{i}", sh.text, round(sh.x_pct * BOARD_W, 1), round(sh.y_pct * BOARD_H, 1),
                round(sh.w_pct * BOARD_W, 1), round(sh.h_pct * BOARD_H, 1),
                "ellipse" if sh.kind == "ellipse" else "rect", sh.role,
            )
        )
    for a, b, lbl in _edges(form, len(node_shapes)):
        spec.edges.append(DiagramEdge(f"n{a}", f"n{b}", lbl))
    return spec


def _edges(form: str, n: int) -> List[Tuple[int, int, str]]:
    if form in ("process flow", "timeline", "visual metaphor"):
        return [(i, i + 1, "") for i in range(1, n)]
    if form == "cycle":
        return [(i, i % n + 1, "") for i in range(1, n + 1)] if n > 1 else []
    if form == "tree":
        return [(p, c, "") for p, c in ((1, 2), (1, 3), (2, 4), (2, 5), (3, 6), (3, 7)) if c <= n]
    if form == "concept map":
        return [(1, i, "") for i in range(2, n + 1)]
    return []


# -- layouts ---------------------------------------------------------------------------------


def _line(x1: float, y1: float, x2: float, y2: float, *, arrow: bool = True) -> ShapeSpec:
    flip = ("h" if x2 < x1 else "") + ("v" if y2 < y1 else "")
    return ShapeSpec(
        "line", "", "arrow" if arrow else "connector",
        min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1), flip=flip,
    )


def _row(labels: Sequence[str], y: float, h: float, *, x0: float = 0.05, x1: float = 0.95, gap: float = 0.05) -> List[Tuple[float, float, float, float]]:
    n = max(1, len(labels))
    w = (x1 - x0 - gap * (n - 1)) / n
    return [(x0 + i * (w + gap), y, w, h) for i in range(n)]


def _process(labels: Sequence[str], *, roles: Optional[Sequence[str]] = None) -> List[ShapeSpec]:
    out: List[ShapeSpec] = []
    half = (len(labels) + 1) // 2
    rows = [list(labels)] if len(labels) <= 4 else [list(labels[:half]), list(labels[half:])]
    cols = max(len(r) for r in rows)
    h = 0.20 if len(rows) == 1 else 0.17
    ys = [0.42] if len(rows) == 1 else [0.30, 0.62]
    grid = _row(["x"] * cols, 0.0, h, gap=0.06)
    k = 0
    prev_box: Optional[Tuple[float, float, float, float]] = None
    for r, row in enumerate(rows):
        for i, label in enumerate(row):
            x, _y, w, hh = grid[i]
            y = ys[r]
            role = roles[k] if roles and k < len(roles) else ("accent" if k == 0 else "card")
            if prev_box is not None:
                px, py, pw, ph = prev_box
                if i == 0:  # down to the next row: from the end of the last row to the start of this one
                    out.append(_line(px + pw / 2, py + ph, x + w / 2, y))
                else:
                    out.append(_line(px + pw, py + ph / 2, x, y + hh / 2))
            out.append(ShapeSpec("roundRect", f"{k + 1}. {label}", role, x, y, w, hh))
            prev_box = (x, y, w, hh)
            k += 1
    return out


def _timeline(labels: Sequence[str]) -> List[ShapeSpec]:
    n = max(1, len(labels))
    out = [_line(0.05, 0.58, 0.95, 0.58)]
    step = 0.9 / n
    for i, lbl in enumerate(labels):
        cx = 0.05 + step * (i + 0.5)
        out.append(ShapeSpec("ellipse", str(i + 1), "accent", cx - 0.025, 0.58 - 0.045, 0.05, 0.09))
        above = i % 2 == 0
        out.append(_line(cx, 0.58 - 0.045 if above else 0.58 + 0.045, cx, 0.45 if above else 0.71, arrow=False))
        out.append(ShapeSpec("roundRect", lbl, "card", max(0.03, cx - step / 2 + 0.01), 0.30 if above else 0.71, step - 0.02, 0.15))
    return out


def _tree(labels: Sequence[str]) -> List[ShapeSpec]:
    levels = [(0.25, [0.5]), (0.47, [0.27, 0.73]), (0.70, [0.14, 0.38, 0.62, 0.86])]
    boxes: List[Tuple[float, float, float, float]] = []
    out: List[ShapeSpec] = []
    k = 0
    for depth, (y, xs) in enumerate(levels):
        w = (0.30, 0.24, 0.19)[depth]
        for cx in xs:
            if k >= len(labels):
                break
            role = ("accent", "card", "warning")[depth]
            boxes.append((cx - w / 2, y, w, 0.13))
            out.append(ShapeSpec("roundRect" if depth < 2 else "ellipse", labels[k], role, cx - w / 2, y, w, 0.13))
            k += 1
    for p, c in ((0, 1), (0, 2), (1, 3), (1, 4), (2, 5), (2, 6)):
        if c < len(boxes):
            px, py, pw, ph = boxes[p]
            cx_, cy_, cw, _ch = boxes[c]
            out.append(_line(px + pw / 2, py + ph, cx_ + cw / 2, cy_))
    return out


def _cycle(labels: Sequence[str]) -> List[ShapeSpec]:
    n = max(2, len(labels))
    cx, cy, rx, ry = 0.5, 0.57, 0.33, 0.24
    w, h = 0.24, 0.15
    centres = [(cx + rx * math.sin(2 * math.pi * i / n), cy - ry * math.cos(2 * math.pi * i / n)) for i in range(n)]
    out = [ShapeSpec("roundRect", lbl, "accent" if i == 0 else "card", x - w / 2, y - h / 2, w, h) for i, ((x, y), lbl) in enumerate(zip(centres, labels))]
    for i in range(n):
        (x1, y1), (x2, y2) = centres[i], centres[(i + 1) % n]
        # shorten the chord so the arrow starts and ends outside the boxes
        dx, dy = x2 - x1, y2 - y1
        t = 0.40
        out.append(_line(x1 + dx * t, y1 + dy * t, x2 - dx * t, y2 - dy * t))
    return out


def _concept_map(labels: Sequence[str]) -> List[ShapeSpec]:
    centre, others = labels[0], list(labels[1:])
    cx, cy = 0.5, 0.57
    out = [ShapeSpec("ellipse", centre, "accent", cx - 0.14, cy - 0.09, 0.28, 0.18)]
    n = max(1, len(others))
    for i, lbl in enumerate(others):
        ang = 2 * math.pi * i / n - math.pi / 2
        x, y = cx + 0.36 * math.cos(ang), cy + 0.27 * math.sin(ang)
        out.append(_line(cx + 0.14 * math.cos(ang), cy + 0.09 * math.sin(ang), x - 0.09 * math.cos(ang), y - 0.06 * math.sin(ang), arrow=False))
        out.append(ShapeSpec("roundRect", lbl, "card", x - 0.11, y - 0.06, 0.22, 0.12))
    return out


def _comparison(labels: Sequence[str], points: Sequence[str]) -> List[ShapeSpec]:
    left, right = labels[0], labels[1] if len(labels) > 1 else "Option B"
    out = [
        ShapeSpec("roundRect", left, "card", 0.05, 0.36, 0.38, 0.20),
        ShapeSpec("ellipse", "vs", "accent", 0.455, 0.40, 0.09, 0.12),
        ShapeSpec("roundRect", right, "warning", 0.57, 0.36, 0.38, 0.20),
    ]
    if points:
        out.append(ShapeSpec("rect", "Ask: " + " / ".join(points), "label", 0.08, 0.64, 0.84, 0.16))
    return out


def _structure(labels: Sequence[str], extra: dict) -> List[ShapeSpec]:
    n = len(labels)
    w = min(0.12, 0.84 / max(1, n))
    x0 = 0.5 - w * n / 2
    out = [ShapeSpec("rect", lbl, "card", x0 + i * w + 0.003, 0.50, w - 0.006, 0.14) for i, lbl in enumerate(labels)]
    mid = (n - 1) // 2
    out.append(ShapeSpec("ellipse", extra.get("pointer", "mid"), "accent", x0 + mid * w + w / 2 - 0.05, 0.27, 0.10, 0.11))
    out.append(_line(x0 + mid * w + w / 2, 0.38, x0 + mid * w + w / 2, 0.50))
    out.append(ShapeSpec("rect", extra.get("caption", ""), "label", 0.25, 0.69, 0.50, 0.08))
    return out


def _axes(extra: dict) -> List[ShapeSpec]:
    xl, yl = extra.get("axes", ("x", "y"))
    return [
        _line(0.12, 0.85, 0.88, 0.85),
        _line(0.12, 0.85, 0.12, 0.25),
        ShapeSpec("rect", xl, "label", 0.62, 0.86, 0.28, 0.06),
        ShapeSpec("rect", yl, "label", 0.02, 0.22, 0.10, 0.06),
    ]


def _geometric(labels: Sequence[str], extra: dict) -> List[ShapeSpec]:
    out = _axes(extra)
    out.append(_line(0.12, 0.85, 0.40, 0.55))
    out.append(ShapeSpec("rect", labels[0], "label", 0.38, 0.47, 0.10, 0.07))
    if len(labels) > 1:
        out.append(_line(0.12, 0.85, 0.68, 0.25))
        out.append(ShapeSpec("rect", labels[1], "label", 0.62, 0.26, 0.22, 0.07))
    return out


def _graph(labels: Sequence[str], extra: dict) -> List[ShapeSpec]:
    # labels[0] is the slower-growing curve, labels[1] the faster one. The faster curve is the slower one
    # plus a t² term, so it sits above it everywhere and the two never cross (n² is never below n log n).
    out = _axes(extra)
    ts = (0.0, 0.25, 0.5, 0.75, 1.0)
    slow = [(0.12 + 0.74 * t, 0.85 - 0.28 * t) for t in ts]
    fast = [(0.12 + 0.74 * t, 0.85 - 0.28 * t - 0.30 * t * t) for t in ts]
    for curve in (slow, fast):
        for (x1, y1), (x2, y2) in zip(curve, curve[1:]):
            out.append(_line(x1, y1, x2, y2, arrow=False))
    out.append(ShapeSpec("rect", labels[0], "label", 0.80, 0.50, 0.12, 0.06))
    if len(labels) > 1:
        out.append(ShapeSpec("rect", labels[1], "label", 0.74, 0.22, 0.14, 0.06))
    return out


def shapes_for_labels(form: str, labels: Sequence[str], extra: Optional[dict] = None) -> List[ShapeSpec]:
    form = canonical_form(form)
    extra = dict(extra or {})
    labels = list(labels) or ["Idea"]
    if form == "tree":
        return _tree(labels)
    if form == "timeline":
        return _timeline(labels)
    if form == "cycle":
        return _cycle(labels)
    if form == "concept map":
        return _concept_map(labels)
    if form == "comparison":
        return _comparison(labels, extra.get("points", []))
    if form == "structure diagram":
        return _structure(labels, extra)
    if form == "geometric construction":
        return _geometric(labels, extra)
    if form == "graph (line chart)":
        return _graph(labels, extra)
    if form == "visual metaphor":
        return _process(labels, roles=("card", "card", "warning", "accent"))
    return _process(labels)


def shapes_for(diagram: DiagramSpec) -> List[ShapeSpec]:
    """Slide shapes for a diagram made by ``diagram_for`` (or the classic 3-step flow)."""
    form = str(diagram.extra.get("form", ""))
    labels = [str(x) for x in diagram.extra.get("labels", [])]
    if not form or not labels:
        return _process([n.label.split(". ", 1)[-1] for n in diagram.nodes] or ["Input", "Check", "Output"])
    return shapes_for_labels(form, labels, diagram.extra)


def node_count(shapes: Sequence[ShapeSpec]) -> int:
    """Labelled nodes a viewer has to read (connectors and arrows excluded)."""
    return sum(1 for s in shapes if s.kind not in ("line", "rightArrow") and s.role not in ("arrow", "connector"))
