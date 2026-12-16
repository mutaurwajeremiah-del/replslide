from __future__ import annotations

import math
import time
from typing import Callable, List, Optional, Tuple

import pytest

from contracts.enums import AnnotationTool, TargetPane
from contracts.testing import FakeClock, FakeScheduler
from domain.annotations import (
    AnnotationStore,
    Mark,
    StrokeBuilder,
    remap_mark,
    simplify_rdp,
    smooth_catmull_rom,
)

Point = Tuple[float, float]


def make_mark(
    mark_id: str,
    *,
    expires: Optional[float] = None,
    pane: TargetPane = TargetPane.STAGE,
    created: float = 1000.0,
    points: Tuple[Point, ...] = ((0.0, 0.0), (1.0, 1.0)),
    bounds: Optional[Tuple[float, float, float, float]] = None,
) -> Mark:
    return Mark(
        id=mark_id,
        tool=AnnotationTool.RED_CIRCLE,
        pane=pane,
        points=points,
        bounds=bounds,
        color="red",
        width=3.0,
        created=created,
        expires=expires,
    )


class RecordingScheduler(FakeScheduler):
    """FakeScheduler that also keeps every callback so tests can fire stale ones by hand."""

    def __init__(self, clock: FakeClock) -> None:
        super().__init__(clock)
        self.callbacks: List[Callable[[], None]] = []

    def call_later(self, delay_s: float, fn: Callable[[], None]):  # type: ignore[override]
        self.callbacks.append(fn)
        return super().call_later(delay_s, fn)


class Harness:
    def __init__(self, fade_s: float = 0.5) -> None:
        self.clock = FakeClock()
        self.sched = RecordingScheduler(self.clock)
        self.changes = 0
        self.store = AnnotationStore(self.clock, self.sched, self._changed, fade_s=fade_s)

    def _changed(self) -> None:
        self.changes += 1

    def now(self) -> float:
        return self.clock.monotonic()


# --- RDP ---------------------------------------------------------------


def test_rdp_short_inputs_returned_as_is() -> None:
    assert simplify_rdp([]) == []
    assert simplify_rdp([(1.0, 2.0)]) == [(1.0, 2.0)]
    assert simplify_rdp([(0.0, 0.0), (5.0, 5.0)]) == [(0.0, 0.0), (5.0, 5.0)]


def test_rdp_collinear_points_collapse_to_endpoints() -> None:
    pts = [(float(i), 0.0) for i in range(10)]
    assert simplify_rdp(pts, 0.5) == [(0.0, 0.0), (9.0, 0.0)]


def test_rdp_preserves_corner() -> None:
    pts = [(0.0, 0.0), (2.5, 0.0), (5.0, 0.0), (5.0, 2.5), (5.0, 5.0)]
    assert simplify_rdp(pts, 1.5) == [(0.0, 0.0), (5.0, 0.0), (5.0, 5.0)]


def test_rdp_epsilon_controls_detail() -> None:
    pts = [(0.0, 0.0), (5.0, 1.0), (10.0, 0.0)]
    assert simplify_rdp(pts, 2.0) == [(0.0, 0.0), (10.0, 0.0)]
    assert simplify_rdp(pts, 0.5) == pts


def test_rdp_closed_loop_keeps_endpoints() -> None:
    pts = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0), (0.0, 0.0)]
    out = simplify_rdp(pts, 1.5)
    assert out[0] == (0.0, 0.0) and out[-1] == (0.0, 0.0)
    assert (10.0, 10.0) in out


def test_rdp_deep_split_chain_does_not_recurse() -> None:
    # Every vertex of a zigzag is far from any chord, so a recursive version would nest ~n deep.
    n = 3000
    pts = [(float(i), 10.0 if i % 2 else 0.0) for i in range(n)]
    out = simplify_rdp(pts, 1.5)
    assert out[0] == pts[0] and out[-1] == pts[-1]
    assert len(out) == n


def test_rdp_hundred_thousand_points_fast() -> None:
    n = 100_000
    pts = [(i * 0.1, 50.0 * math.sin(i * 0.001)) for i in range(n)]
    t0 = time.perf_counter()
    out = simplify_rdp(pts, 1.5)
    elapsed = time.perf_counter() - t0
    assert out[0] == pts[0] and out[-1] == pts[-1]
    assert 2 < len(out) < n // 10
    assert elapsed < 10.0  # generous: guards against accidental quadratic behaviour on smooth strokes


# --- Catmull-Rom ---------------------------------------------------------


def test_catmull_rom_sample_count_and_endpoints() -> None:
    pts = [(0.0, 0.0), (10.0, 5.0), (20.0, 0.0), (30.0, 5.0)]
    out = smooth_catmull_rom(pts, 6)
    assert len(out) == 3 * 6 + 1
    assert out[0] == pts[0]
    assert out[-1] == pts[-1]
    # Every control point is passed through (sample 0 of each segment).
    for i, p in enumerate(pts[:-1]):
        assert out[i * 6] == pytest.approx(p)


def test_catmull_rom_two_points_stays_on_the_line() -> None:
    out = smooth_catmull_rom([(0.0, 0.0), (6.0, 0.0)], 3)
    assert len(out) == 4
    assert out[0] == (0.0, 0.0) and out[-1] == (6.0, 0.0)
    xs = [p[0] for p in out]
    assert xs == sorted(xs)  # phantom duplicate controls ease in/out but never overshoot
    assert all(p[1] == pytest.approx(0.0) for p in out)


def test_catmull_rom_degenerate_inputs() -> None:
    assert smooth_catmull_rom([]) == []
    assert smooth_catmull_rom([(1.0, 1.0)]) == [(1.0, 1.0)]
    assert len(smooth_catmull_rom([(0.0, 0.0), (1.0, 1.0)], 0)) == 2  # samples clamped to 1


# --- StrokeBuilder ---------------------------------------------------------


def test_stroke_builder_drops_consecutive_duplicates() -> None:
    b = StrokeBuilder(AnnotationTool.RED_CIRCLE, TargetPane.STAGE)
    for p in [(0, 0), (0, 0), (5, 0), (5, 0), (10, 0)]:
        b.add_point(*p)
    mark = b.finish(id="s1", color="red", width=3.0, created=1.0, expires=None)
    assert mark is not None
    assert mark.points == ((0.0, 0.0), (10.0, 0.0))  # collinear after simplification
    assert mark.bounds is None


def test_stroke_builder_needs_two_points() -> None:
    b = StrokeBuilder(AnnotationTool.HIGHLIGHT, TargetPane.CODE)
    b.add_point(1, 1)
    b.add_point(1, 1)
    assert b.finish(id="s", color="highlight", width=10.0, created=0.0, expires=None) is None


def test_stroke_builder_caps_points() -> None:
    b = StrokeBuilder(AnnotationTool.RED_CIRCLE, TargetPane.STAGE, max_points=3)
    for i in range(10):
        b.add_point(float(i), float(i * i))
    mark = b.finish(id="s", color="red", width=3.0, created=0.0, expires=None)
    assert mark is not None
    assert mark.points[-1] == (2.0, 4.0)


def test_stroke_builder_dash_only_for_green() -> None:
    for tool, dash in [
        (AnnotationTool.GREEN_CIRCLE, True),
        (AnnotationTool.RED_CIRCLE, False),
        (AnnotationTool.HIGHLIGHT, False),
    ]:
        b = StrokeBuilder(tool, TargetPane.IMAGE)
        b.add_point(0, 0)
        b.add_point(20, 20)
        mark = b.finish(id="m", color="red", width=2.0, created=5.0, expires=7.5)
        assert mark is not None
        assert mark.dash is dash
        assert mark.pane is TargetPane.IMAGE
        assert mark.expires == 7.5 and mark.created == 5.0


def test_stroke_builder_default_colour_by_tool() -> None:
    expected = {
        AnnotationTool.RED_CIRCLE: "red",
        AnnotationTool.GREEN_CIRCLE: "green",
        AnnotationTool.HIGHLIGHT: "highlight",
    }
    for tool, token in expected.items():
        b = StrokeBuilder(tool, TargetPane.STAGE)
        b.add_point(0, 0)
        b.add_point(9, 9)
        mark = b.finish(id="m", color="", width=2.0, created=0.0, expires=None)
        assert mark is not None and mark.color == token
    b = StrokeBuilder(AnnotationTool.RED_CIRCLE, TargetPane.STAGE)
    b.add_point(0, 0)
    b.add_point(9, 9)
    mark = b.finish(id="m", color="alt_blue", width=2.0, created=0.0, expires=None)
    assert mark is not None and mark.color == "alt_blue"


def test_stroke_builder_cancel_and_reuse() -> None:
    b = StrokeBuilder(AnnotationTool.RED_CIRCLE, TargetPane.STAGE)
    b.add_point(0, 0)
    b.add_point(5, 5)
    b.cancel()
    assert b.finish(id="x", color="red", width=1.0, created=0.0, expires=None) is None


# --- AnnotationStore -------------------------------------------------------


def test_store_expiry_in_order() -> None:
    h = Harness()
    t = h.now()
    h.store.add(make_mark("c", expires=t + 3.0))
    h.store.add(make_mark("a", expires=t + 1.0))
    h.store.add(make_mark("b", expires=t + 2.0))
    assert [m.id for m in h.store.marks()] == ["c", "a", "b"]  # paint order is insertion order
    assert h.sched.pending() == 1

    h.sched.advance(1.0)
    assert sorted(m.id for m in h.store.marks()) == ["b", "c"]
    h.sched.advance(1.0)
    assert [m.id for m in h.store.marks()] == ["c"]
    h.sched.advance(1.0)
    assert h.store.marks() == []
    assert h.sched.pending() == 0


def test_store_notifies_on_expiry() -> None:
    h = Harness()
    h.store.add(make_mark("a", expires=h.now() + 1.0))
    before = h.changes
    h.sched.advance(1.0)
    assert h.changes == before + 1


def test_store_single_pending_callback_with_many_marks() -> None:
    h = Harness()
    t = h.now()
    for i in range(500):
        # Mixed order so both "earlier" and "later" adds are exercised.
        h.store.add(make_mark(f"m{i}", expires=t + 1.0 + ((i * 37) % 500) * 0.5))
        assert h.sched.pending() <= 1
    assert h.sched.pending() == 1
    h.sched.advance(10_000.0)
    assert h.store.count() == 0
    assert h.sched.pending() == 0


def test_store_marks_without_expiry_never_expire_and_arm_nothing() -> None:
    h = Harness()
    h.store.add(make_mark("keep", expires=None))
    assert h.sched.pending() == 0
    h.sched.advance(10_000.0)
    assert [m.id for m in h.store.marks()] == ["keep"]


def test_store_earlier_mark_rearms_single_callback() -> None:
    h = Harness()
    t = h.now()
    h.store.add(make_mark("late", expires=t + 10.0))
    h.store.add(make_mark("soon", expires=t + 1.0))
    assert h.sched.pending() == 1
    h.sched.advance(1.0)
    assert [m.id for m in h.store.marks()] == ["late"]
    assert h.sched.pending() == 1
    h.sched.advance(9.0)
    assert h.store.marks() == []


def test_store_clear_all_makes_stale_callbacks_inert() -> None:
    h = Harness()
    t = h.now()
    h.store.add(make_mark("old", expires=t + 2.0))
    stale = h.sched.callbacks[-1]
    h.store.clear_all()
    assert h.sched.pending() == 0
    h.store.add(make_mark("new", expires=t + 4.0))
    h.clock.advance(2.0)  # "old" would have expired by now
    before = h.changes
    stale()
    assert h.changes == before
    assert [m.id for m in h.store.marks()] == ["new"]
    assert h.sched.pending() == 1


def test_store_clear_by_pane_keeps_other_panes() -> None:
    h = Harness()
    t = h.now()
    h.store.add(make_mark("s1", expires=t + 5.0, pane=TargetPane.STAGE))
    h.store.add(make_mark("c1", expires=t + 6.0, pane=TargetPane.CODE))
    h.store.add(make_mark("c2", expires=None, pane=TargetPane.CODE))
    assert h.store.count(TargetPane.CODE) == 2
    h.store.clear_all(TargetPane.CODE)
    assert [m.id for m in h.store.marks()] == ["s1"]
    assert h.store.count(TargetPane.CODE) == 0
    assert h.sched.pending() == 1
    h.sched.advance(5.0)
    assert h.store.count() == 0


def test_store_alpha_fades_linearly_over_last_fade_window() -> None:
    h = Harness(fade_s=0.5)
    mark = make_mark("a", expires=h.now() + 10.0)
    h.store.add(mark)
    assert h.store.alpha(mark) == 1.0
    h.clock.advance(9.5)
    assert h.store.alpha(mark) == 1.0
    h.clock.advance(0.25)
    assert h.store.alpha(mark) == pytest.approx(0.5)
    h.clock.advance(0.25)
    assert h.store.alpha(mark) == 0.0


def test_store_alpha_without_expiry_is_one() -> None:
    h = Harness()
    mark = make_mark("a", expires=None)
    h.store.add(mark)
    h.clock.advance(1e6)
    assert h.store.alpha(mark) == 1.0


def test_store_hides_expired_marks_before_callback_fires() -> None:
    h = Harness()
    h.store.add(make_mark("a", expires=h.now() + 1.0))
    h.clock.advance(5.0)  # clock moves, scheduler callback has NOT run
    assert h.store.marks() == []
    assert h.store.count() == 0


def test_store_replacing_id_moves_mark_to_top_and_uses_new_expiry() -> None:
    h = Harness()
    t = h.now()
    h.store.add(make_mark("a", expires=t + 1.0))
    h.store.add(make_mark("b", expires=None))
    h.store.add(make_mark("a", expires=None))
    assert [m.id for m in h.store.marks()] == ["b", "a"]
    h.sched.advance(100.0)
    assert [m.id for m in h.store.marks()] == ["b", "a"]


def test_store_is_bounded() -> None:
    clock = FakeClock()
    sched = FakeScheduler(clock)
    store = AnnotationStore(clock, sched, lambda: None, max_marks=10)
    for i in range(25):
        store.add(make_mark(f"m{i}", expires=None))
    ids = [m.id for m in store.marks()]
    assert len(ids) == 10
    assert ids[0] == "m15" and ids[-1] == "m24"


# --- remap_mark -----------------------------------------------------------


def test_remap_scales_points_and_bounds_between_rects() -> None:
    mark = make_mark("c", points=((50.0, 50.0), (60.0, 50.0)), bounds=(40.0, 40.0, 20.0, 20.0))
    out = remap_mark(mark, (0.0, 0.0, 100.0, 100.0), (100.0, 100.0, 200.0, 200.0))
    assert out.points == ((200.0, 200.0), (220.0, 200.0))
    assert out.bounds == (180.0, 180.0, 40.0, 40.0)
    assert out.width == mark.width
    assert out.id == mark.id


def test_remap_freehand_non_uniform_and_no_bounds() -> None:
    mark = make_mark("f", points=((10.0, 10.0), (20.0, 30.0)))
    out = remap_mark(mark, (0.0, 0.0, 100.0, 100.0), (0.0, 0.0, 50.0, 200.0))
    assert out.points == ((5.0, 20.0), (10.0, 60.0))
    assert out.bounds is None


def test_remap_zero_size_returns_mark_unchanged() -> None:
    mark = make_mark("c", points=((5.0, 5.0), (6.0, 5.0)), bounds=(1.0, 1.0, 2.0, 2.0))
    assert remap_mark(mark, (0.0, 0.0, 0.0, 100.0), (0.0, 0.0, 50.0, 50.0)) is mark
    assert remap_mark(mark, (0.0, 0.0, 100.0, 0.0), (0.0, 0.0, 50.0, 50.0)) is mark
    assert remap_mark(mark, (0.0, 0.0, 100.0, 100.0), (0.0, 0.0, 0.0, 50.0)) is mark


# --- v2.0 ribbon Undo (remove one mark) -----------------------------------------------------

def test_remove_drops_one_mark_and_rearms_expiry() -> None:
    h = Harness()
    t = h.now()
    h.store.add(make_mark("a", expires=t + 1.0))
    h.store.add(make_mark("b", expires=t + 2.0))
    assert h.store.last_mark_id() == "b"
    assert h.store.remove("b") is True
    assert [m.id for m in h.store.marks()] == ["a"]
    assert h.store.remove("b") is False
    assert h.store.remove("a") is True and h.store.count() == 0
