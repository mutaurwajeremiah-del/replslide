"""Ink Refinement Engine: makes whiteboard handwriting easier to read while keeping it handwriting.

The engine never turns ink into typed text. It only moves and smooths the points the teacher
drew:

* **smooth**: jitter is removed (arc-length resampling plus a Gaussian blur), while stroke ends
  and sharp corners stay pinned so letters keep their shape;
* **level**: a line of writing that drifts up or down is rotated back to horizontal;
* **size**: the line is scaled so its letters reach the chosen writing size (16-40 px);
* **align**: words that bob above or below the line are moved back onto one baseline;
* **space**: (Strong only) the gaps between words are made even.

Big freehand drawings (very tall strokes, big shapes, long slanted lines) are only smoothed,
never shrunk to text size. Highlighter strokes are left alone. Everything here is pure Python: no Qt, no NumPy.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from statistics import median
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from contracts.errors import ValidationError
from domain.annotations import simplify_rdp
from domain.whiteboard import Stroke

Point = Tuple[float, float]

#: Writing sizes offered to the teacher (letter height in board pixels).
SIZES: Tuple[int, ...] = (16, 20, 24, 32, 40)
#: Strength names (stored in settings) and the labels the toolbar shows for them.
STRENGTHS: Tuple[str, ...] = ("conservative", "balanced", "enhanced")
STRENGTH_LABELS: Dict[str, str] = {"conservative": "Light", "balanced": "Balanced", "enhanced": "Strong"}

#: A stroke taller than this (board px) is a drawing, not a letter.
DRAWING_HEIGHT = 240.0
#: A stroke at least this tall AND this wide is a shape (circle, box, sketch), not a letter.
DRAWING_BOX = 150.0
#: A nearly straight stroke this long that also climbs this much is a drawn line, not a letter
#: stroke (a flat underline stays with the writing so it moves with its words).
DRAWING_LINE_LENGTH = 150.0
DRAWING_LINE_RISE = 100.0
#: Lines tilted more than this are left at their angle (probably meant, e.g. a slanted label).
MAX_LEVEL_DEG = 25.0


@dataclass(frozen=True)
class RefineSettings:
    """What the teacher chose on the toolbar."""

    size_px: int = 24
    strength: str = "balanced"

    def __post_init__(self) -> None:
        if self.size_px not in SIZES:
            raise ValidationError("BAD_INK_SIZE", f"Writing size must be one of {', '.join(map(str, SIZES))} px.")
        if self.strength not in STRENGTHS:
            raise ValidationError("BAD_INK_STRENGTH", f"Tidy strength must be one of {', '.join(STRENGTHS)}.")

    @staticmethod
    def coerce(size: object, strength: object) -> "RefineSettings":
        """Tolerant constructor for values read from settings (bad values fall back to defaults)."""
        try:
            s = int(size)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            s = 24
        return RefineSettings(s if s in SIZES else 24, strength if strength in STRENGTHS else "balanced")  # type: ignore[arg-type]


@dataclass(frozen=True)
class _Params:
    sigma: float  # Gaussian smoothing, in resampled points
    scale_blend: float  # 0 keeps the size, 1 reaches the target exactly
    level: float  # share of the tilt removed
    align: float  # share of each word's baseline offset removed
    even_spacing: bool


_PARAMS: Dict[str, _Params] = {
    "conservative": _Params(sigma=1.2, scale_blend=0.5, level=0.6, align=0.0, even_spacing=False),
    "balanced": _Params(sigma=2.0, scale_blend=1.0, level=1.0, align=0.6, even_spacing=False),
    "enhanced": _Params(sigma=3.0, scale_blend=1.0, level=1.0, align=1.0, even_spacing=True),
}


@dataclass(frozen=True)
class RefineResult:
    """New point lists by stroke id, plus what was found (for the toast)."""

    points: Dict[str, List[Point]]
    lines: int
    drawings: int

    @property
    def changed(self) -> int:
        return len(self.points)


# --- geometry helpers ----------------------------------------------------------


@dataclass
class _Box:
    sid: str
    pts: List[Point]
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def h(self) -> float:
        return self.y1 - self.y0

    @property
    def w(self) -> float:
        return self.x1 - self.x0

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2.0


def _box(sid: str, pts: List[Point]) -> _Box:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return _Box(sid, pts, min(xs), min(ys), max(xs), max(ys))


def _length(pts: Sequence[Point]) -> float:
    return sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1))


def _is_drawing(b: _Box) -> bool:
    """Big strokes are drawings: they are smoothed but never shrunk to writing size.

    Height alone missed long slanted lines and big shapes drawn below 240 px tall: a single
    diagonal line drawn across the board was scaled down to letter size."""
    if b.h > DRAWING_HEIGHT:
        return True
    if b.h >= DRAWING_BOX and b.w >= DRAWING_BOX:
        return True
    if len(b.pts) >= 2 and b.h >= DRAWING_LINE_RISE:
        chord = math.hypot(b.pts[-1][0] - b.pts[0][0], b.pts[-1][1] - b.pts[0][1])
        if chord >= DRAWING_LINE_LENGTH and _length(b.pts) <= 1.15 * chord:
            return True
    return False


def resample(pts: Sequence[Point], step: float) -> List[Point]:
    """Points every ``step`` px along the polyline (both ends kept)."""
    if len(pts) < 2 or step <= 0:
        return list(pts)
    out: List[Point] = [pts[0]]
    carry = 0.0
    for i in range(len(pts) - 1):
        ax, ay = pts[i]
        bx, by = pts[i + 1]
        seg = math.hypot(bx - ax, by - ay)
        if seg == 0.0:
            continue
        d = step - carry
        while d <= seg:
            t = d / seg
            out.append((ax + (bx - ax) * t, ay + (by - ay) * t))
            d += step
        carry = seg - (d - step)
    if out[-1] != pts[-1]:
        out.append(pts[-1])
    return out


def _turn_deg(a: Point, b: Point, c: Point) -> float:
    v1 = (b[0] - a[0], b[1] - a[1])
    v2 = (c[0] - b[0], c[1] - b[1])
    n1 = math.hypot(*v1)
    n2 = math.hypot(*v2)
    if n1 == 0 or n2 == 0:
        return 0.0
    cos = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)))
    return math.degrees(math.acos(cos))


def _corner_pins(pts: Sequence[Point], reach: int, threshold_deg: float = 70.0) -> List[int]:
    """Indices that must not move: both ends and sharp corners (the tip of a 'v', a 'z' turn)."""
    n = len(pts)
    pins = {0, n - 1}
    i = reach
    while i < n - reach:
        if _turn_deg(pts[i - reach], pts[i], pts[i + reach]) >= threshold_deg:
            # keep the sharpest point in this neighbourhood
            best = max(range(max(1, i - reach), min(n - 1, i + reach + 1)), key=lambda j: _turn_deg(pts[max(0, j - reach)], pts[j], pts[min(n - 1, j + reach)]))
            pins.add(best)
            i = max(i + 1, best + reach)  # always move forward
        else:
            i += 1
    return sorted(pins)


def _gauss_segment(seg: List[Point], sigma: float) -> List[Point]:
    n = len(seg)
    if n < 3 or sigma <= 0:
        return list(seg)
    radius = max(1, int(math.ceil(sigma * 2.5)))
    weights = [math.exp(-(k * k) / (2 * sigma * sigma)) for k in range(-radius, radius + 1)]
    out = [seg[0]]
    for i in range(1, n - 1):
        # shrink the window near the pinned ends so they are not pulled inwards
        r = min(radius, i, n - 1 - i)
        sx = sy = sw = 0.0
        for k in range(-r, r + 1):
            w = weights[k + radius]
            sx += seg[i + k][0] * w
            sy += seg[i + k][1] * w
            sw += w
        out.append((sx / sw, sy / sw))
    out.append(seg[-1])
    return out


def smooth_points(pts: Sequence[Point], sigma: float, *, step: float = 1.5) -> List[Point]:
    """Remove hand jitter but keep ends and corners where they were."""
    pts = list(pts)
    if len(pts) < 3 or _length(pts) < 4.0 or sigma <= 0:
        return pts
    dense = resample(pts, step)
    pins = _corner_pins(dense, reach=max(2, int(round(sigma * 1.5))))
    out: List[Point] = []
    for a, b in zip(pins, pins[1:]):
        part = _gauss_segment(dense[a : b + 1], sigma)
        out.extend(part if not out else part[1:])
    return simplify_rdp(out, 0.35)


def _theil_sen(xs: Sequence[float], ys: Sequence[float]) -> float:
    """Robust slope: the median of pairwise slopes (one stray descender cannot tilt the line)."""
    slopes = [
        (ys[j] - ys[i]) / (xs[j] - xs[i])
        for i in range(len(xs))
        for j in range(i + 1, len(xs))
        if abs(xs[j] - xs[i]) > 1e-6
    ]
    return median(slopes) if slopes else 0.0


def _rotate_scale(pts: Iterable[Point], ox: float, oy: float, angle: float, scale: float) -> List[Point]:
    c, s = math.cos(angle), math.sin(angle)
    out = []
    for x, y in pts:
        dx, dy = x - ox, y - oy
        out.append((ox + (dx * c - dy * s) * scale, oy + (dx * s + dy * c) * scale))
    return out


# --- grouping -------------------------------------------------------------------


def _is_mark(b: _Box, ref_h: float) -> bool:
    """A dot or short dash (i-dot, cross of a t, accent): it follows the letters around it."""
    return max(b.h, b.w) < max(6.0, ref_h * 0.3)


def _is_flat(b: _Box) -> bool:
    """A straight, nearly horizontal stroke: a crossbar, dash, minus sign or underline.

    Its height says nothing about the size of the writing, so it never sets the letter height."""
    if len(b.pts) < 2 or b.w < 3.0 * max(b.h, 1.0):
        return False
    chord = math.hypot(b.pts[-1][0] - b.pts[0][0], b.pts[-1][1] - b.pts[0][1])
    return chord > 0 and _length(b.pts) <= 1.2 * chord


def _is_bar(b: _Box, ref_h: float) -> bool:
    """A flat stroke much lower than the letters (the bar of a T or H, a dash, an underline):
    like a mark, it joins the line of writing around it instead of starting its own."""
    return not _is_mark(b, ref_h) and b.h < 0.35 * ref_h and _is_flat(b)


def group_lines(boxes: Sequence[_Box]) -> List[List[_Box]]:
    """Split strokes into lines of writing (top to bottom), then split far-apart blocks."""
    if not boxes:
        return []
    ref_h = median([b.h for b in boxes]) or 1.0
    main = [b for b in boxes if not _is_mark(b, ref_h) and not _is_bar(b, ref_h)]
    marks = [b for b in boxes if _is_mark(b, ref_h) or _is_bar(b, ref_h)]
    if not main:  # only dots: one line, nothing to level or size
        return [list(boxes)]
    # Chain letters left to right: a stroke continues the line whose right-most letter is just
    # to its left at about the same height. Comparing with the NEIGHBOUR (not the whole line)
    # keeps a sloping line together; a big horizontal gap starts a separate block.
    lines: List[List[_Box]] = []
    for b in sorted(main, key=lambda b: b.x0):
        best, best_cost = -1, math.inf
        for i, line in enumerate(lines):
            last = max(line[-3:], key=lambda m: m.x1)
            h = max(b.h, last.h, 1.0)
            gap = b.x0 - last.x1
            if gap > 4.0 * max(8.0, min(b.h, last.h) if min(b.h, last.h) > 0 else h):
                continue
            ov = min(b.y1, last.y1) - max(b.y0, last.y0)
            cy, ly = (b.y0 + b.y1) / 2.0, (last.y0 + last.y1) / 2.0
            if ov < 0.3 * min(b.h, last.h) and not (last.y0 <= cy <= last.y1 or b.y0 <= ly <= b.y1):
                continue
            cost = abs(cy - ly) / h + max(0.0, gap) / (4.0 * h)
            if cost < best_cost:
                best, best_cost = i, cost
        if best < 0:
            lines.append([b])
        else:
            lines[best].append(b)
    spans: List[List[float]] = []  # [y0, y1] core band of each line (for the marks)
    for line in lines:
        mid = median([(m.y0 + m.y1) / 2.0 for m in line])
        half = median([m.h for m in line]) / 2.0
        spans.append([mid - half, mid + half])
    # i-dots and accents: the nearest line whose letters sit just below them
    for m in marks:
        def dist(i: int) -> float:
            y0, y1 = spans[i]
            h = max(1.0, y1 - y0)
            my = (m.y0 + m.y1) / 2.0
            if my < y0 - 1.5 * h or my > y1 + 0.8 * h:
                return math.inf
            lx0 = min(b.x0 for b in lines[i]) - h
            lx1 = max(b.x1 for b in lines[i]) + h
            if m.x1 < lx0 or m.x0 > lx1:
                return math.inf
            return abs(my - (y0 + y1) / 2.0)

        if lines:
            i = min(range(len(lines)), key=dist)
            if dist(i) < math.inf:
                lines[i].append(m)
                continue
        lines.append([m])
        spans.append([m.y0, m.y1])
    # Two blocks of writing side by side at the same height are separate "lines".
    out: List[List[_Box]] = []
    for line in lines:
        hs = [b.h for b in line if not _is_mark(b, ref_h) and not _is_bar(b, ref_h)] or [ref_h]
        gap_limit = 4.0 * max(8.0, median(hs))
        cur: List[_Box] = []
        right = -math.inf
        for b in sorted(line, key=lambda b: b.x0):
            if cur and b.x0 - right > gap_limit:
                out.append(cur)
                cur = []
                right = -math.inf
            cur.append(b)
            right = max(right, b.x1)
        if cur:
            out.append(cur)
    return out


def _split_words(line: List[_Box], gap: float) -> List[List[_Box]]:
    words: List[List[_Box]] = []
    right = -math.inf
    for b in sorted(line, key=lambda b: b.x0):
        if not words or b.x0 - right > gap:
            words.append([b])
        else:
            words[-1].append(b)
        right = max(right, b.x1)
    return words


# --- the engine ----------------------------------------------------------------


def _refine_line(line: List[_Box], target: float, p: _Params) -> Dict[str, List[Point]]:
    ref = median([b.h for b in line]) or 1.0
    letters = [b for b in line if not _is_mark(b, ref) and not _is_bar(b, ref) and not _is_flat(b)]
    if not letters:
        # only dashes, bars and dots: there is no letter height to size to or baseline to
        # level, so leave them where they are (they are still smoothed)
        return {b.sid: list(b.pts) for b in line}
    main = letters
    h_med = max(1.0, median([b.h for b in main]))
    # level: robust fit through the bottoms of the letters
    xs = [b.cx for b in main]
    ys = [b.y1 for b in main]
    if len(main) >= 2:
        slope = _theil_sen(xs, ys)
    elif main[0].w > 2.5 * main[0].h and len(main[0].pts) >= 2:  # one long cursive stroke
        pts = main[0].pts
        slope = _theil_sen([q[0] for q in pts[:: max(1, len(pts) // 40)]], [q[1] for q in pts[:: max(1, len(pts) // 40)]])
    else:
        slope = 0.0
    tilt = math.atan(slope)
    angle = -tilt * p.level if abs(math.degrees(tilt)) <= MAX_LEVEL_DEG else 0.0
    scale = 1.0 + p.scale_blend * (target / h_med - 1.0)
    scale = max(0.2, min(5.0, scale))
    ox = min(b.x0 for b in line)
    oy = median(ys) + slope * (ox - median(xs))  # baseline height at the left edge
    moved = {b.sid: _rotate_scale(b.pts, ox, oy, angle, scale) for b in line}
    boxes = [_box(b.sid, moved[b.sid]) for b in line]
    ref2 = median([b.h for b in boxes]) or 1.0
    words = _split_words(boxes, gap=0.45 * target)
    # align: bring each word's baseline back to the line's baseline
    if p.align > 0 and len(words) > 1:
        for w in words:
            letters = [b for b in w if not _is_mark(b, ref2)] or w
            dy = (oy - median([b.y1 for b in letters])) * p.align
            if abs(dy) > 0.5:
                for b in w:
                    moved[b.sid] = [(x, y + dy) for x, y in moved[b.sid]]
    # even spacing between words
    if p.even_spacing and len(words) > 1:
        want = 0.7 * target
        shift = 0.0
        right = max(b.x1 for b in words[0])
        for w in words[1:]:
            left = min(b.x0 for b in w)
            shift += want - (left - right)
            right = max(b.x1 for b in w)
            for b in w:
                moved[b.sid] = [(x + shift, y) for x, y in moved[b.sid]]
    return moved


def refine_strokes(strokes: Sequence[Stroke], settings: RefineSettings) -> RefineResult:
    """Tidied point lists for these strokes (unchanged input is never touched)."""
    p = _PARAMS[settings.strength]
    target = float(settings.size_px)
    out: Dict[str, List[Point]] = {}
    writing: List[_Box] = []
    drawings = 0
    for s in strokes:
        if s.highlighter or not s.points:
            continue
        pts = [(float(x), float(y)) for x, y in s.points]
        b = _box(s.id, pts)
        if _is_drawing(b):
            drawings += 1
            sm = smooth_points(pts, p.sigma)
            if sm != pts:
                out[s.id] = sm
            continue
        writing.append(b)
    lines = group_lines(writing)
    for line in lines:
        moved = _refine_line(line, target, p)
        for sid, pts in moved.items():
            # smoothing strength follows the new size: a small letter needs less blur
            out[sid] = smooth_points(pts, p.sigma * min(1.0, target / 24.0))
    cleaned = {sid: [(round(x, 2), round(y, 2)) for x, y in pts] for sid, pts in out.items() if pts and all(math.isfinite(x) and math.isfinite(y) for x, y in pts)}
    return RefineResult(cleaned, lines=len(lines), drawings=drawings)


def tidied_strokes(strokes: Sequence[Stroke], settings: RefineSettings) -> List[Stroke]:
    """New Stroke objects (same ids) carrying the tidied points and the raw ``original``."""
    res = refine_strokes(strokes, settings)
    by_id = {s.id: s for s in strokes}
    out: List[Stroke] = []
    for sid, pts in res.points.items():
        s = by_id[sid]
        if pts == [tuple(q) for q in s.points]:
            continue
        out.append(replace(s, points=pts, original=list(s.original if s.original is not None else s.points)))
    return out


def restored_strokes(strokes: Sequence[Stroke]) -> List[Stroke]:
    """New Stroke objects with the raw writing back (only strokes that were tidied)."""
    return [replace(s, points=list(s.original), original=None) for s in strokes if s.original is not None]


def untidied(items: Iterable[object], ids: Optional[Iterable[str]] = None) -> List[Stroke]:
    """Pen strokes that have not been tidied yet (optionally only these ids)."""
    wanted = set(ids) if ids is not None else None
    return [
        i for i in items
        if isinstance(i, Stroke) and not i.highlighter and i.original is None and (wanted is None or i.id in wanted)
    ]
