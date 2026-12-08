"""P2-14: Highlight Box & Pointer Arrow shape tools, plus pinning marks so they don't fade."""
from __future__ import annotations

import math

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest

from application.keyboard_router import KeyChord, RoutingContext, default_bindings, route_key
from contracts.enums import AnnotationTool, FocusZone, TargetPane
from contracts.testing import FakeClock, FakeScheduler
from domain.annotations import AnnotationStore, arrow_head, shape_mark
from ui.overlays.annotation_overlay import AnnotationOverlay
from ui.overlays.annotation_palette import AnnotationPalette


def _colors() -> dict[str, str]:
    return {"red": "red", "green": "green", "highlight": "yellow", "alt_blue": "blue", "alt_magenta": "magenta"}


def _kw(**extra):
    base = dict(id="m", color="red", width=3.0, created=0.0, expires=None)
    base.update(extra)
    return base


def test_shape_mark_geometry_and_taps() -> None:
    box = shape_mark(AnnotationTool.BOX, TargetPane.CODE, (50, 40), (10, 10), **_kw())
    assert box.bounds == (10.0, 10.0, 40.0, 30.0) and box.tool is AnnotationTool.BOX
    arrow = shape_mark(AnnotationTool.ARROW, TargetPane.CODE, (0, 0), (100, 0), **_kw())
    assert arrow.points == ((0.0, 0.0), (100.0, 0.0)) and arrow.bounds is None
    assert shape_mark(AnnotationTool.BOX, TargetPane.CODE, (1, 1), (3, 3), **_kw()) is None
    assert shape_mark(AnnotationTool.ARROW, TargetPane.CODE, (1, 1), (3, 3), **_kw()) is None
    left, right = arrow_head((0, 0), (100, 0), 20)
    assert left[0] < 100 and right[0] < 100 and math.isclose(left[1], -right[1])
    assert math.isclose(math.hypot(100 - left[0], left[1]), 20)


def test_store_pin_stops_fading_and_unpin_restarts_it() -> None:
    clock = FakeClock()
    sched = FakeScheduler(clock)
    store = AnnotationStore(clock, sched, lambda: None)
    store.add(shape_mark(AnnotationTool.BOX, TargetPane.STAGE, (0, 0), (50, 50), **_kw(id="a", expires=clock.monotonic() + 2.0)))
    assert store.last_mark_id() == "a" and not store.is_pinned("a")
    assert store.pin("a")
    sched.advance(10.0)
    assert store.count() == 1 and store.is_pinned("a")
    assert store.pin("a", False, duration_s=1.0)
    sched.advance(1.5)
    assert store.count() == 0
    assert not store.pin("missing")


def test_overlay_draws_box_and_arrow_and_pins_newest(app) -> None:
    clock = FakeClock()
    sched = FakeScheduler(clock)
    ov = AnnotationOverlay(TargetPane.CODE, clock, sched, _colors())
    ov.resize(300, 200)
    ov.set_armed(True)
    ov.set_duration(2.0)
    ov.show()
    ov.set_tool(AnnotationTool.BOX)
    QTest.mousePress(ov, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
    QTest.mouseMove(ov, QPoint(120, 90))
    QTest.mouseRelease(ov, Qt.MouseButton.LeftButton, pos=QPoint(120, 90))
    ov.set_tool(AnnotationTool.ARROW)
    QTest.mousePress(ov, Qt.MouseButton.LeftButton, pos=QPoint(200, 150))
    QTest.mouseMove(ov, QPoint(150, 100))
    QTest.mouseRelease(ov, Qt.MouseButton.LeftButton, pos=QPoint(150, 100))
    marks = ov._store.marks(TargetPane.CODE)
    assert [m.tool for m in marks] == [AnnotationTool.BOX, AnnotationTool.ARROW]
    assert marks[0].bounds == (20.0, 20.0, 100.0, 70.0)

    img = QImage(300, 200, QImage.Format.Format_ARGB32)
    img.fill(0)
    ov.render(img)
    assert img.pixelColor(20, 50).alpha() > 0  # box edge painted
    assert img.pixelColor(150, 100).alpha() > 0  # arrow tip painted

    assert ov.pin_last_mark() is True  # pins the arrow
    sched.advance(5.0)
    assert [m.tool for m in ov._store.marks(TargetPane.CODE)] == [AnnotationTool.ARROW]
    assert ov.pin_last_mark() is False  # unpin: fades after the duration


def test_palette_buttons_and_keys(app) -> None:
    pal = AnnotationPalette()
    picked = []
    pal.tool_selected.connect(picked.append)
    pins = []
    pal.pin_requested.connect(lambda: pins.append(1))
    pal.btn_box.click()
    pal.btn_arrow.click()
    pal.btn_pin_mark.click()
    assert picked == [AnnotationTool.BOX, AnnotationTool.ARROW] and pins == [1]
    pal.select_tool_ui(AnnotationTool.BOX)
    assert pal.btn_box.isChecked()
    b = default_bindings()
    ctx = RoutingContext(zone=FocusZone.STAGE, annotation_armed=True)
    assert route_key(KeyChord("5", frozenset()), ctx, b) == "annot.tool_box"
    assert route_key(KeyChord("6", frozenset()), ctx, b) == "annot.tool_arrow"
    assert b.get("Ctrl+Shift+P") == "annot.pin_last"
