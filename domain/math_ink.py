"""Handwriting-to-LaTeX (Math Ink, P2-9): ink model, candidates and the recogniser interface.

Qt-free. A *recogniser* turns normalised ink into ranked LaTeX candidates. No recognition
model ships with the app yet: model and dataset licences are a release gate, so the
default is ``NullRecogniser``, which reports itself unavailable
and lets the UI fall back to the structured equation editor (P2-21). A licensed offline
model is added by implementing ``Recogniser`` and registering it with the service.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable, Optional, Protocol, Sequence, Tuple, runtime_checkable

Point = Tuple[float, float]


@dataclass(frozen=True)
class InkStroke:
    points: Tuple[Point, ...]
    timestamps: Tuple[float, ...] = ()

    def length(self) -> float:
        return sum(math.dist(a, b) for a, b in zip(self.points, self.points[1:]))


@dataclass(frozen=True)
class Ink:
    """Ordered pen strokes in any coordinate space (y grows downwards)."""

    strokes: Tuple[InkStroke, ...] = ()

    @classmethod
    def from_points(
        cls,
        strokes: Iterable[Sequence[Point]],
        timestamps: Optional[Iterable[Sequence[float]]] = None,
    ) -> "Ink":
        ts_list = list(timestamps) if timestamps is not None else []
        out_strokes: list[InkStroke] = []
        for idx, s in enumerate(strokes):
            pts = tuple(
                (fx, fy)
                for fx, fy in ((float(x), float(y)) for x, y in s)
                if math.isfinite(fx) and math.isfinite(fy)
            )
            if not pts:
                continue
            ts_seq = tuple(float(t) for t in ts_list[idx]) if idx < len(ts_list) and len(ts_list[idx]) == len(pts) else ()
            out_strokes.append(InkStroke(pts, ts_seq))
        return cls(tuple(out_strokes))

    def is_empty(self) -> bool:
        return not self.strokes

    @property
    def point_count(self) -> int:
        return sum(len(s.points) for s in self.strokes)

    def bbox(self) -> Optional[Tuple[float, float, float, float]]:
        """(min_x, min_y, max_x, max_y) or None when empty."""
        pts = [p for s in self.strokes for p in s.points]
        if not pts:
            return None
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return min(xs), min(ys), max(xs), max(ys)

    def normalised(self, *, spacing: float = 0.02) -> "Ink":
        """Translate to the origin, scale so the larger side is 1 (aspect kept), and resample
        each stroke at a fixed arc-length ``spacing`` so pen speed doesn't matter."""
        box = self.bbox()
        if box is None:
            return self
        x0, y0, x1, y1 = box
        scale = max(x1 - x0, y1 - y0) or 1.0
        strokes = []
        for s in self.strokes:
            pts = tuple(((x - x0) / scale, (y - y0) / scale) for x, y in s.points)
            strokes.append(InkStroke(_resample(pts, spacing)))
        return Ink(tuple(strokes))


def _resample(points: Sequence[Point], spacing: float) -> Tuple[Point, ...]:
    if len(points) < 2 or spacing <= 0:
        return tuple(points)
    out = [points[0]]
    carry = 0.0
    for a, b in zip(points, points[1:]):
        seg = math.dist(a, b)
        if seg == 0:
            continue
        d = spacing - carry
        while d <= seg:
            t = d / seg
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            d += spacing
        carry = seg - (d - spacing)
    if math.dist(out[-1], points[-1]) > spacing * 1e-6:
        out.append(points[-1])
    else:
        out[-1] = points[-1]  # snap float drift to the true endpoint
    return tuple(out)


def ink_from_whiteboard(items: Iterable[object]) -> Ink:
    """Pen strokes from whiteboard items (duck-typed: ``points`` and ``highlighter``).
    Highlighter strokes, shapes, text and stamps are ignored."""
    strokes = []
    for it in items:
        pts = getattr(it, "points", None)
        if pts and not getattr(it, "highlighter", False):
            strokes.append(list(pts))
    return Ink.from_points(strokes)


@dataclass(frozen=True)
class Candidate:
    latex: str
    confidence: float  # 0..1, as reported by the recogniser

    @property
    def band(self) -> str:
        return confidence_band(self.confidence)


def confidence_band(c: float) -> str:
    """'high' (≥ 0.8), 'medium' (≥ 0.5) or 'low' — drives the review UI's colour cue."""
    if c >= 0.8:
        return "high"
    if c >= 0.5:
        return "medium"
    return "low"


@dataclass(frozen=True)
class RecognitionResult:
    candidates: Tuple[Candidate, ...] = ()
    error: str = ""
    recogniser: str = ""

    @property
    def ok(self) -> bool:
        return not self.error and bool(self.candidates)


@runtime_checkable
class Recogniser(Protocol):
    name: str

    def availability(self) -> Tuple[bool, str]:
        """(available, reason shown to the user when not)."""

    def recognise(self, ink: Ink) -> Sequence[Candidate]:
        """Ranked candidates for normalised ink. May raise; the service contains failures."""


UNAVAILABLE_REASON = (
    "Handwriting recognition isn't installed. No offline maths-handwriting model with a "
    "licence that allows redistribution has been cleared yet. Use the Equation Editor instead."
)


@dataclass
class NullRecogniser:
    """Placeholder until a licensed model is cleared (release gate)."""

    name: str = "none"
    reason: str = field(default=UNAVAILABLE_REASON)

    def availability(self) -> Tuple[bool, str]:
        return False, self.reason

    def recognise(self, ink: Ink) -> Sequence[Candidate]:
        return ()


def latex_problems(latex: str) -> list[str]:
    """Cheap structural checks for an edited candidate (the review step)."""
    problems: list[str] = []
    depth = 0
    for ch in latex:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                break
    if depth != 0:
        problems.append("Braces { } don't balance.")
    if latex.count("\\left") != latex.count("\\right"):
        problems.append("Every \\left needs a matching \\right.")
    if latex.rstrip().endswith("\\"):
        problems.append("Ends with a lone backslash.")
    if "$" in latex:
        problems.append("Leave out $ signs; Insert adds them.")
    return problems
