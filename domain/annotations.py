# NOTE: AnnotationStore also calls on_change after add/clear_all (not only on expiry); StrokeBuilder.finish treats color="" as "use the tool's default token".
from __future__ import annotations

import dataclasses

import heapq
import itertools
import math
from dataclasses import dataclass, replace
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from contracts.enums import (
    AnnotationTool,
    SpotlightClickMode,
    SpotlightInputMode,
    SpotlightStateName,
    TargetPane,
)
from contracts.ports import Clock, Scheduler, TimerHandle
from contracts.view_states import SpotlightViewState

Point = Tuple[float, float]
Rect = Tuple[float, float, float, float]


@dataclass(frozen=True)
class Mark:
    """One drawn annotation; geometry is in overlay-logical coordinates."""

    id: str
    tool: AnnotationTool
    pane: TargetPane
    points: Tuple[Point, ...]  # freehand: simplified path
    bounds: Optional[Tuple[float, float, float, float]]  # optional extent; None for freehand strokes
    color: str  # token key: "red" | "green" | "highlight" | "alt_blue" | "alt_magenta"
    width: float
    created: float  # clock.monotonic()
    expires: Optional[float]  # None = until cleared
    dash: bool = False
    halo: bool = True
    space: str = "overlay_logical"


def _perpendicular_distance(p: Point, a: Point, b: Point) -> float:
    """Distance from p to the infinite line through a and b (point distance if a == b)."""
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    norm = math.hypot(dx, dy)
    if norm == 0.0:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    return abs(dx * (a[1] - p[1]) - dy * (a[0] - p[0])) / norm


def simplify_rdp(points: Sequence[Point], epsilon: float = 1.5) -> "list[Point]":
    """Iterative Ramer-Douglas-Peucker simplification that always keeps both endpoints."""
    n = len(points)
    if n < 3:
        return list(points)
    # Explicit stack instead of recursion: a long, jagged stroke would exceed Python's recursion limit.
    keep = [False] * n
    keep[0] = True
    keep[n - 1] = True
    stack: "list[Tuple[int, int]]" = [(0, n - 1)]
    while stack:
        lo, hi = stack.pop()
        if hi - lo < 2:
            continue
        a = points[lo]
        b = points[hi]
        best = -1.0
        best_i = -1
        for i in range(lo + 1, hi):
            d = _perpendicular_distance(points[i], a, b)
            if d > best:
                best = d
                best_i = i
        if best > epsilon:
            keep[best_i] = True
            stack.append((lo, best_i))
            stack.append((best_i, hi))
    return [p for p, k in zip(points, keep) if k]


def smooth_catmull_rom(points: Sequence[Point], samples_per_segment: int = 6) -> "list[Point]":
    """Uniform Catmull-Rom smoothing; passes through every input point, first and last included."""
    n = len(points)
    if n < 2:
        return list(points)
    samples = max(1, int(samples_per_segment))
    # Phantom controls (duplicated endpoints) keep the curve anchored at the first and last point.
    ctrl: "list[Point]" = [points[0], *points, points[-1]]
    out: "list[Point]" = []
    for i in range(n - 1):
        p0, p1, p2, p3 = ctrl[i], ctrl[i + 1], ctrl[i + 2], ctrl[i + 3]
        for s in range(samples):
            t = s / samples
            t2 = t * t
            t3 = t2 * t
            x = 0.5 * (
                2.0 * p1[0]
                + (-p0[0] + p2[0]) * t
                + (2.0 * p0[0] - 5.0 * p1[0] + 4.0 * p2[0] - p3[0]) * t2
                + (-p0[0] + 3.0 * p1[0] - 3.0 * p2[0] + p3[0]) * t3
            )
            y = 0.5 * (
                2.0 * p1[1]
                + (-p0[1] + p2[1]) * t
                + (2.0 * p0[1] - 5.0 * p1[1] + 4.0 * p2[1] - p3[1]) * t2
                + (-p0[1] + 3.0 * p1[1] - 3.0 * p2[1] + p3[1]) * t3
            )
            out.append((x, y))
    out.append(points[-1])
    return out


def remap_mark(mark: Mark, old_rect: Rect, new_rect: Rect) -> Mark:
    """Scale a mark's geometry from one pane rect to another; width is unchanged."""
    ox, oy, ow, oh = old_rect
    nx, ny, nw, nh = new_rect
    # A zero-sized rect has no meaningful ratio; keep the mark rather than collapse or divide by zero.
    if ow <= 0.0 or oh <= 0.0 or nw <= 0.0 or nh <= 0.0:
        return mark
    sx = nw / ow
    sy = nh / oh
    points = tuple((nx + (x - ox) * sx, ny + (y - oy) * sy) for x, y in mark.points)
    bounds: Optional[Tuple[float, float, float, float]] = None
    if mark.bounds is not None:
        bx, by, bw, bh = mark.bounds
        bounds = (nx + (bx - ox) * sx, ny + (by - oy) * sy, bw * sx, bh * sy)
    return replace(mark, points=points, bounds=bounds)


def _default_color(tool: AnnotationTool) -> str:
    """Colour token for a tool when the caller does not choose one."""
    if tool is AnnotationTool.GREEN_CIRCLE:
        return "green"
    if tool is AnnotationTool.HIGHLIGHT:
        return "highlight"
    return "red"


SHAPE_TOOLS = frozenset({AnnotationTool.BOX, AnnotationTool.ARROW})
MIN_SHAPE_PX = 6.0


def shape_mark(
    tool: AnnotationTool,
    pane: TargetPane,
    start: Point,
    end: Point,
    *,
    id: str,
    color: str,
    width: float,
    created: float,
    expires: Optional[float],
) -> Optional[Mark]:
    """P2-14: a Highlight Box (bounds = x, y, w, h) or Pointer Arrow (points = tail, tip).

    Returns None for a tap (both sides of a box, or an arrow, shorter than MIN_SHAPE_PX)."""
    (x1, y1), (x2, y2) = (float(start[0]), float(start[1])), (float(end[0]), float(end[1]))
    if tool is AnnotationTool.BOX:
        w, h = abs(x2 - x1), abs(y2 - y1)
        if w < MIN_SHAPE_PX and h < MIN_SHAPE_PX:
            return None
        bounds = (min(x1, x2), min(y1, y2), max(w, 1.0), max(h, 1.0))
        return Mark(id, tool, pane, ((x1, y1), (x2, y2)), bounds, color or "red", width, created, expires, halo=False)
    if tool is AnnotationTool.ARROW:
        if math.hypot(x2 - x1, y2 - y1) < MIN_SHAPE_PX:
            return None
        return Mark(id, tool, pane, ((x1, y1), (x2, y2)), None, color or "red", width, created, expires, halo=True)
    raise ValueError(f"{tool} is not a shape tool")


def arrow_head(tail: Point, tip: Point, size: float) -> tuple[Point, Point]:
    """The two barb points of an arrowhead at ``tip`` (30° each side of the shaft)."""
    angle = math.atan2(tip[1] - tail[1], tip[0] - tail[0])
    spread = math.radians(30.0)
    left = (tip[0] - size * math.cos(angle - spread), tip[1] - size * math.sin(angle - spread))
    right = (tip[0] - size * math.cos(angle + spread), tip[1] - size * math.sin(angle + spread))
    return left, right


class StrokeBuilder:
    """Collects pointer points for one freehand stroke and turns them into a Mark."""

    def __init__(self, tool: AnnotationTool, pane: TargetPane, *, max_points: int = 5000) -> None:
        self._tool = tool
        self._pane = pane
        self._max_points = max(0, int(max_points))
        self._points: "list[Point]" = []

    def add_point(self, x: float, y: float) -> None:
        """Append a point unless it repeats the last one or the cap is reached."""
        if len(self._points) >= self._max_points:
            return
        p = (float(x), float(y))
        if self._points and self._points[-1] == p:
            return
        self._points.append(p)

    def finish(self, *, id: str, color: str, width: float, created: float, expires: Optional[float]) -> Optional[Mark]:
        """Build the simplified Mark and reset; None when fewer than two points were collected."""
        points = self._points
        self._points = []
        if len(points) < 2:
            return None
        return Mark(
            id=id,
            tool=self._tool,
            pane=self._pane,
            points=tuple(simplify_rdp(points, 1.5)),
            bounds=None,
            color=color or _default_color(self._tool),
            width=width,
            created=created,
            expires=expires,
            dash=self._tool is AnnotationTool.GREEN_CIRCLE,
        )

    def cancel(self) -> None:
        """Discard the points collected so far."""
        self._points = []


class AnnotationStore:
    """Live marks with timed expiry driven by a single scheduler callback."""

    def __init__(
        self,
        clock: Clock,
        scheduler: Scheduler,
        on_change: Callable[[], None],
        *,
        fade_s: float = 0.3,
        max_marks: int = 5000,
    ) -> None:
        self._clock = clock
        self._scheduler = scheduler
        self._on_change = on_change
        self._fade_s = max(0.0, float(fade_s))
        self._max_marks = max(1, int(max_marks))
        self._marks: "Dict[str, Mark]" = {}  # insertion order = paint order
        self._heap: "List[Tuple[float, int, str]]" = []  # (expires, seq, mark id); stale entries skipped lazily
        self._seq = itertools.count()
        self._generation = 0
        self._handle: Optional[TimerHandle] = None
        self._armed_at: Optional[float] = None

    def add(self, mark: Mark) -> None:
        """Store a mark (replacing one with the same id) and arm expiry if it is the earliest."""
        self._marks.pop(mark.id, None)
        self._marks[mark.id] = mark
        if mark.expires is not None:
            heapq.heappush(self._heap, (mark.expires, next(self._seq), mark.id))
        while len(self._marks) > self._max_marks:
            # Bounded memory: the oldest mark is dropped first.
            del self._marks[next(iter(self._marks))]
        if len(self._heap) > 2 * len(self._marks) + 32:
            self._rebuild_heap()
        if mark.expires is not None and (self._armed_at is None or mark.expires < self._armed_at):
            self._rearm()
        self._on_change()

    def clear_all(self, pane: Optional[TargetPane] = None) -> None:
        """Remove every mark (or those of one pane) and make already-queued callbacks inert."""
        self._generation += 1
        self._cancel_handle()
        if pane is None:
            removed = bool(self._marks)
            self._marks.clear()
            self._heap.clear()
        else:
            ids = [mid for mid, m in self._marks.items() if m.pane is pane]
            removed = bool(ids)
            for mid in ids:
                del self._marks[mid]
            self._rebuild_heap()
        self._rearm()
        if removed:
            self._on_change()

    def marks(self, pane: Optional[TargetPane] = None) -> "list[Mark]":
        """Live (not yet expired) marks in paint order, optionally for one pane."""
        now = self._clock.monotonic()
        return [
            m
            for m in self._marks.values()
            if (pane is None or m.pane is pane) and (m.expires is None or m.expires > now)
        ]

    def alpha(self, mark: Mark) -> float:
        """1.0, fading linearly to 0.0 over the last fade_s before expiry."""
        if mark.expires is None:
            return 1.0
        remaining = mark.expires - self._clock.monotonic()
        if remaining <= 0.0:
            return 0.0
        if self._fade_s <= 0.0 or remaining >= self._fade_s:
            return 1.0
        return remaining / self._fade_s

    def count(self, pane: Optional[TargetPane] = None) -> int:
        """Number of live marks, optionally for one pane."""
        return len(self.marks(pane))

    # -- P2-14 pinning ------------------------------------------------------

    def pin(self, mark_id: str, pinned: bool = True, *, duration_s: Optional[float] = None) -> bool:
        """Pin a mark so it never fades (or unpin it: it then fades after ``duration_s``)."""
        mark = self._marks.get(mark_id)
        if mark is None:
            return False
        if pinned:
            new_expires = None
        else:
            new_expires = None if duration_s is None else self._clock.monotonic() + max(0.0, duration_s)
        if mark.expires == new_expires:
            return False
        self._marks[mark_id] = dataclasses.replace(mark, expires=new_expires)
        self._rebuild_heap()
        self._rearm()
        self._on_change()
        return True

    def remove(self, mark_id: str) -> bool:
        """Delete one mark (annotation Undo in the ribbon). Returns False if it was not there."""
        if self._marks.pop(mark_id, None) is None:
            return False
        self._rebuild_heap()
        self._rearm()
        self._on_change()
        return True

    def last_mark_id(self, pane: Optional[TargetPane] = None) -> Optional[str]:
        live = self.marks(pane)
        return live[-1].id if live else None

    def is_pinned(self, mark_id: str) -> bool:
        mark = self._marks.get(mark_id)
        return mark is not None and mark.expires is None

    # -- expiry machinery -------------------------------------------------

    def _cancel_handle(self) -> None:
        if self._handle is not None:
            self._handle.cancel()
        self._handle = None
        self._armed_at = None

    def _rebuild_heap(self) -> None:
        self._heap = [(m.expires, next(self._seq), mid) for mid, m in self._marks.items() if m.expires is not None]
        heapq.heapify(self._heap)

    def _peek_expiry(self) -> Optional[float]:
        """Earliest expiry of a mark that still exists, discarding stale heap entries."""
        while self._heap:
            expires, _, mid = self._heap[0]
            mark = self._marks.get(mid)
            if mark is not None and mark.expires == expires:
                return expires
            heapq.heappop(self._heap)
        return None

    def _rearm(self) -> None:
        """Keep exactly one scheduler callback outstanding, aimed at the earliest expiry."""
        self._cancel_handle()
        nxt = self._peek_expiry()
        if nxt is None:
            return
        delay = max(0.0, nxt - self._clock.monotonic())
        generation = self._generation
        self._armed_at = nxt
        self._handle = self._scheduler.call_later(delay, lambda: self._fire(generation))

    def _fire(self, generation: int) -> None:
        if generation != self._generation:
            return  # queued before a clear_all: must do nothing
        now = self._clock.monotonic()
        removed = False
        while True:
            nxt = self._peek_expiry()
            if nxt is None or nxt > now:
                break
            _, _, mid = heapq.heappop(self._heap)
            del self._marks[mid]
            removed = True
        # Re-arm before notifying so a listener that adds marks sees consistent timer state.
        self._rearm()
        if removed:
            self._on_change()


# ---------------------------------------------------------------- Spotlight (Spec v3 C24.5)


#: Widest soft edge of the Spotlight; ``spotlight_fade`` keeps it in step with the light's size.
SPOTLIGHT_FEATHER_PX = 200


@dataclass(frozen=True)
class SpotlightConfig:
    """Configuration values governing Spotlight appearance and behaviour."""

    radius_pct: int = 14
    dim_pct: int = 75
    feather_px: int = SPOTLIGHT_FEATHER_PX
    ring: bool = False
    input_mode: SpotlightInputMode = SpotlightInputMode.MOUSE_FOLLOW
    click_mode: SpotlightClickMode = SpotlightClickMode.PASS_THROUGH
    linger_s: float = 1.5
    release_pin_on_slide_change: bool = True
    idle_off_s: int = 0
    fade_s: float = 0.15


def clamp_spotlight_radius_pct(radius_pct: int) -> int:
    """Clamp Spotlight radius percentage into [5, 35]."""
    return max(5, min(35, int(radius_pct)))


def clamp_spotlight_dim_pct(dim_pct: int) -> int:
    """Clamp Spotlight dim percentage into [30, 90]."""
    return max(30, min(90, int(dim_pct)))


def clamp_spotlight_feather_px(feather_px: int) -> int:
    """Clamp Spotlight feather width in pixels into [0, 240]."""
    return max(0, min(240, int(feather_px)))


def saved_spotlight_feather(value: object) -> int:
    """The edge to use for a saved setting. Up to 2.9.0 every soft edge was saved as 28."""
    if value is None or value == "" or int(value) == 28:  # type: ignore[call-overload]
        return SPOTLIGHT_FEATHER_PX
    return clamp_spotlight_feather_px(int(value))  # type: ignore[call-overload]


def spotlight_fade(radius_px: float, feather_px: float) -> tuple[float, float, list[tuple[float, float]]]:
    """Where the light starts to fade, where it is gone, and how dark it is in between.

    The darkness is (place, 0 to 1) from the inner to the outer radius. It eases in and out: a
    straight fade shows a bright line where it starts, which reads as a ring."""
    r = max(1.0, float(radius_px))
    half = min(max(0.0, float(feather_px)), 0.75 * r) / 2  # a small light keeps a clear middle
    stops = [(t, t * t * (3 - 2 * t)) for t in (i / 8 for i in range(9))]
    return r - half, r + half, stops


def spotlight_radius_px(width: float, height: float, radius_pct: int) -> float:
    """Compute Spotlight cutout radius in logical pixels from shorter pane dimension."""
    shorter = max(1.0, min(float(width), float(height)))
    pct = clamp_spotlight_radius_pct(radius_pct) / 100.0
    return max(16.0, shorter * pct)


def clamp_spotlight_centre(point: Point, width: float, height: float) -> Point:
    """Clamp Spotlight centre coordinates inside [0..width, 0..height]."""
    w = max(1.0, float(width))
    h = max(1.0, float(height))
    return (
        max(0.0, min(w, float(point[0]))),
        max(0.0, min(h, float(point[1]))),
    )


def spotlight_bounds(
    centre: Point,
    radius_px: float,
    feather_px: float = 0.0,
    ring_width_px: float = 0.0,
) -> Rect:
    """Return bounding rectangle (x, y, w, h) covering cutout, feather, and halo ring."""
    extent = spotlight_fade(radius_px, feather_px)[1] + max(0.0, float(ring_width_px)) + 4.0
    return (
        centre[0] - extent,
        centre[1] - extent,
        2.0 * extent,
        2.0 * extent,
    )


def spotlight_dirty_rect(
    old_bounds: Optional[Rect],
    new_bounds: Optional[Rect],
) -> Optional[Rect]:
    """Compute minimal dirty-region union covering previous and current Spotlight cutout."""
    if old_bounds is None:
        return new_bounds
    if new_bounds is None:
        return old_bounds
    x0 = min(old_bounds[0], new_bounds[0])
    y0 = min(old_bounds[1], new_bounds[1])
    x1 = max(old_bounds[0] + old_bounds[2], new_bounds[0] + new_bounds[2])
    y1 = max(old_bounds[1] + old_bounds[3], new_bounds[1] + new_bounds[3])
    return (x0, y0, max(0.0, x1 - x0), max(0.0, y1 - y0))


class SpotlightMachine:
    """Deterministic, undo-free Spotlight state machine (Off/Following/Held/Lingering/Pinned/Away).

    Spotlight is never added to AnnotationStore; Clear All removes drawn marks without turning
    Spotlight off unless explicitly deactivated.
    """

    def __init__(
        self,
        clock: Clock,
        scheduler: Scheduler,
        on_change: Callable[[], None] = lambda: None,
        *,
        config: Optional[SpotlightConfig] = None,
    ) -> None:
        self._clock = clock
        self._scheduler = scheduler
        self._on_change = on_change
        self._config = config or SpotlightConfig()
        self._state: SpotlightStateName = SpotlightStateName.OFF
        self._centre: Optional[Point] = None
        self._pointer_inside: bool = True
        self._linger_handle: Optional[TimerHandle] = None
        self._idle_handle: Optional[TimerHandle] = None
        self._linger_until: Optional[float] = None
        self._fade_from_alpha: float = 0.0
        self._fade_target_alpha: float = 0.0
        self._fade_started_at: float = 0.0
        self._generation: int = 0

    @property
    def state(self) -> SpotlightStateName:
        """Current Spotlight state."""
        return self._state

    @property
    def active(self) -> bool:
        """True whenever Spotlight is armed (any state other than OFF)."""
        return self._state is not SpotlightStateName.OFF

    @property
    def pinned(self) -> bool:
        """True when Spotlight is frozen at a fixed position."""
        return self._state is SpotlightStateName.PINNED

    @property
    def centre(self) -> Optional[Point]:
        """Current Spotlight centre in pane-local coordinates, if known."""
        return self._centre

    @property
    def config(self) -> SpotlightConfig:
        """Current immutable Spotlight configuration."""
        return self._config

    def set_config(self, config: SpotlightConfig) -> None:
        """Apply updated Spotlight configuration, clamping numeric fields."""
        clamped = SpotlightConfig(
            radius_pct=clamp_spotlight_radius_pct(config.radius_pct),
            dim_pct=clamp_spotlight_dim_pct(config.dim_pct),
            feather_px=clamp_spotlight_feather_px(config.feather_px),
            ring=bool(config.ring),
            input_mode=SpotlightInputMode(config.input_mode),
            click_mode=SpotlightClickMode(config.click_mode),
            linger_s=max(0.0, min(10.0, float(config.linger_s))),
            release_pin_on_slide_change=bool(config.release_pin_on_slide_change),
            idle_off_s=max(0, min(600, int(config.idle_off_s))),
            fade_s=max(0.0, float(config.fade_s)),
        )
        old_mode = self._config.input_mode
        self._config = clamped
        if self.active and old_mode != clamped.input_mode and not self.pinned:
            if clamped.input_mode is SpotlightInputMode.MOUSE_FOLLOW:
                self._cancel_linger()
                self._transition_visibility(1.0 if self._pointer_inside else 0.0)
                self._state = (
                    SpotlightStateName.FOLLOWING
                    if self._pointer_inside
                    else SpotlightStateName.AWAY
                )
            else:
                self._transition_visibility(0.0)
                self._state = SpotlightStateName.AWAY
        if self.active:
            self._rearm_idle()
        self._on_change()

    def adjust_radius(self, delta_pct: int) -> int:
        """Increment or decrement Spotlight radius percentage within [5, 35]."""
        new_pct = clamp_spotlight_radius_pct(self._config.radius_pct + int(delta_pct))
        if new_pct != self._config.radius_pct:
            self.set_config(replace(self._config, radius_pct=new_pct))
        return new_pct

    def toggle(self, initial_point: Optional[Point] = None, *, pointer_inside: bool = True) -> bool:
        """Toggle Spotlight active state and return new active boolean."""
        self.set_active(not self.active, initial_point=initial_point, pointer_inside=pointer_inside)
        return self.active

    def set_active(
        self,
        on: bool,
        *,
        initial_point: Optional[Point] = None,
        pointer_inside: bool = True,
    ) -> None:
        """Activate or deactivate Spotlight."""
        if bool(on) == self.active:
            return
        self._generation += 1
        self._cancel_linger()
        self._cancel_idle()
        if not on:
            self._transition_visibility(0.0)
            self._state = SpotlightStateName.OFF
            self._on_change()
            return

        self._pointer_inside = bool(pointer_inside)
        if initial_point is not None:
            self._centre = (float(initial_point[0]), float(initial_point[1]))

        if self._config.input_mode is SpotlightInputMode.TOUCH_PEN:
            # Touch/pen mode stays unobtrusive until contact begins.
            self._state = SpotlightStateName.AWAY
            self._transition_visibility(0.0)
        elif self._pointer_inside:
            self._state = SpotlightStateName.FOLLOWING
            self._transition_visibility(1.0)
        else:
            self._state = SpotlightStateName.AWAY
            self._transition_visibility(0.0)
        self._rearm_idle()
        self._on_change()

    def pointer_move(self, x: float, y: float, *, inside: bool = True) -> None:
        """Update pointer position in Mouse Follow mode."""
        if not self.active:
            return
        self._rearm_idle()
        self._pointer_inside = bool(inside)
        if self._state is SpotlightStateName.PINNED:
            return
        if self._config.input_mode is not SpotlightInputMode.MOUSE_FOLLOW:
            return
        if not inside:
            if self._state is not SpotlightStateName.AWAY:
                self._state = SpotlightStateName.AWAY
                self._transition_visibility(0.0)
                self._on_change()
            return
        new_pt = (float(x), float(y))
        changed = self._centre != new_pt or self._state is not SpotlightStateName.FOLLOWING
        self._centre = new_pt
        if self._state is not SpotlightStateName.FOLLOWING:
            self._state = SpotlightStateName.FOLLOWING
            self._transition_visibility(1.0)
        if changed:
            self._on_change()

    def pointer_leave(self) -> None:
        """Fade Spotlight out cleanly when cursor leaves target pane unless pinned."""
        self._pointer_inside = False
        if not self.active or self._state is SpotlightStateName.PINNED:
            return
        if self._config.input_mode is SpotlightInputMode.MOUSE_FOLLOW and self._state is not SpotlightStateName.AWAY:
            self._state = SpotlightStateName.AWAY
            self._transition_visibility(0.0)
            self._on_change()

    def pointer_enter(self, x: float, y: float) -> None:
        """Resume following immediately when cursor re-enters target pane."""
        self.pointer_move(x, y, inside=True)

    def touch_down(self, x: float, y: float) -> None:
        """Show and hold Spotlight under finger or pen contact."""
        if not self.active:
            return
        self._rearm_idle()
        self._cancel_linger()
        if self._state is SpotlightStateName.PINNED:
            return
        self._centre = (float(x), float(y))
        self._state = SpotlightStateName.HELD
        self._transition_visibility(1.0)
        self._on_change()

    def touch_move(self, x: float, y: float) -> None:
        """Move Spotlight with an active touch or pen contact."""
        if not self.active or self._state is SpotlightStateName.PINNED:
            return
        self._rearm_idle()
        if self._state not in {SpotlightStateName.HELD, SpotlightStateName.FOLLOWING}:
            self._state = SpotlightStateName.HELD
            self._transition_visibility(1.0)
        new_pt = (float(x), float(y))
        if self._centre != new_pt:
            self._centre = new_pt
            self._on_change()

    def touch_up(self, x: Optional[float] = None, y: Optional[float] = None) -> None:
        """Start linger timer after finger or pen lifts unless pinned."""
        if not self.active or self._state is SpotlightStateName.PINNED:
            return
        if x is not None and y is not None:
            self._centre = (float(x), float(y))
        self._cancel_linger()
        linger = self._config.linger_s
        if linger <= 0.0:
            self._state = SpotlightStateName.AWAY
            self._transition_visibility(0.0)
            self._on_change()
            return
        self._state = SpotlightStateName.LINGERING
        self._linger_until = self._clock.monotonic() + linger
        gen = self._generation
        self._linger_handle = self._scheduler.call_later(
            linger,
            lambda: self._on_linger_expired(gen),
        )
        self._on_change()

    def toggle_pin(self, fallback_point: Optional[Point] = None) -> bool:
        """Freeze or unfreeze Spotlight at its current position."""
        if not self.active:
            return False
        self._rearm_idle()
        self._cancel_linger()
        if self._state is SpotlightStateName.PINNED:
            self.release_pin()
            return False
        if self._centre is None and fallback_point is not None:
            self._centre = (float(fallback_point[0]), float(fallback_point[1]))
        self._state = SpotlightStateName.PINNED
        self._transition_visibility(1.0)
        self._on_change()
        return True

    def release_pin(self) -> None:
        """Unpin Spotlight and return to active input mode."""
        if self._state is not SpotlightStateName.PINNED:
            return
        self._cancel_linger()
        if self._config.input_mode is SpotlightInputMode.MOUSE_FOLLOW and self._pointer_inside:
            self._state = SpotlightStateName.FOLLOWING
            self._transition_visibility(1.0)
        else:
            self._state = SpotlightStateName.AWAY
            self._transition_visibility(0.0)
        self._on_change()

    def on_slide_changed(self) -> None:
        """Release pinned Spotlight on slide transition when configured."""
        if self._state is SpotlightStateName.PINNED and self._config.release_pin_on_slide_change:
            self.release_pin()

    def opacity(self, *, reduced_motion: bool = False) -> float:
        """Return envelope multiplier in [0.0, 1.0] accounting for fade-in/out."""
        fade_s = 0.0 if reduced_motion else self._config.fade_s
        if fade_s <= 0.0:
            return self._fade_target_alpha
        elapsed = max(0.0, self._clock.monotonic() - self._fade_started_at)
        if elapsed >= fade_s:
            return self._fade_target_alpha
        t = elapsed / fade_s
        return self._fade_from_alpha + (self._fade_target_alpha - self._fade_from_alpha) * t

    def is_animating(self, *, reduced_motion: bool = False) -> bool:
        """Return True while fade envelope is still transitioning."""
        fade_s = 0.0 if reduced_motion else self._config.fade_s
        if fade_s <= 0.0:
            return False
        return (self._clock.monotonic() - self._fade_started_at) < fade_s and (
            abs(self._fade_target_alpha - self._fade_from_alpha) > 1e-4
        )

    def should_render(self, *, reduced_motion: bool = False) -> bool:
        """Return True if dim mask + cutout should be painted on this frame."""
        return self.opacity(reduced_motion=reduced_motion) > 0.005

    def view_state(self) -> SpotlightViewState:
        """Build immutable SpotlightViewState snapshot for UI controls."""
        return SpotlightViewState(
            active=self.active,
            pinned=self.pinned,
            radius_pct=self._config.radius_pct,
            dim_pct=self._config.dim_pct,
            feather_px=self._config.feather_px,
            ring=self._config.ring,
            input_mode=self._config.input_mode.value,
            click_mode=self._config.click_mode.value,
            idle_off_s=self._config.idle_off_s,
        )

    def _transition_visibility(self, target: float) -> None:
        current = self.opacity(reduced_motion=False)
        self._fade_from_alpha = current
        self._fade_target_alpha = max(0.0, min(1.0, float(target)))
        self._fade_started_at = self._clock.monotonic()

    def _on_linger_expired(self, generation: int) -> None:
        if generation != self._generation or self._state is not SpotlightStateName.LINGERING:
            return
        self._linger_handle = None
        self._linger_until = None
        self._state = SpotlightStateName.AWAY
        self._transition_visibility(0.0)
        self._on_change()

    def _cancel_linger(self) -> None:
        if self._linger_handle is not None:
            self._linger_handle.cancel()
            self._linger_handle = None
        self._linger_until = None

    def _rearm_idle(self) -> None:
        self._cancel_idle()
        idle_s = self._config.idle_off_s
        if not self.active or idle_s <= 0:
            return
        gen = self._generation
        self._idle_handle = self._scheduler.call_later(
            float(idle_s),
            lambda: self._on_idle_expired(gen),
        )

    def _on_idle_expired(self, generation: int) -> None:
        if generation != self._generation or not self.active:
            return
        if self._state is SpotlightStateName.PINNED:
            self._rearm_idle()
            return
        self.set_active(False)

    def _cancel_idle(self) -> None:
        if self._idle_handle is not None:
            self._idle_handle.cancel()
            self._idle_handle = None
