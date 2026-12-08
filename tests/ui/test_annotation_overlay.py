from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QFocusEvent
from PySide6.QtTest import QSignalSpy, QTest

from contracts.enums import AnnotationTool, TargetPane
from contracts.testing import FakeClock, FakeScheduler
from ui.overlays.annotation_overlay import AnnotationOverlay, PalmRejector


def _colors() -> dict[str, str]:
    return {"red": "red", "green": "green", "highlight": "yellow", "alt_blue": "blue", "alt_magenta": "magenta"}


def test_palm_rejector_timing_area_and_disabled_mode() -> None:
    clock = FakeClock()
    rejector = PalmRejector(clock)
    assert rejector.allow_touch(20)
    rejector.pen_proximity(True)
    assert not rejector.allow_touch(20)
    rejector.pen_proximity(False)
    rejector.pen_down()
    rejector.pen_up()
    assert not rejector.allow_touch(20)
    clock.advance(0.41)
    assert rejector.allow_touch(20)
    assert not rejector.allow_touch(2501)
    assert PalmRejector(clock, enabled=False).allow_touch(9000)


def test_unarmed_is_click_through_and_armed_drag_adds_mark(app) -> None:
    clock = FakeClock()
    scheduler = FakeScheduler(clock)
    overlay = AnnotationOverlay(TargetPane.IMAGE, clock, scheduler, _colors())
    overlay.resize(200, 120)
    assert overlay.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    overlay.set_armed(True)
    overlay.show()
    QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=QPoint(20, 25))
    QTest.mouseMove(overlay, QPoint(70, 75))
    QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=QPoint(70, 75))
    assert overlay.mark_count() == 1
    mark = overlay._store.marks(TargetPane.IMAGE)[0]
    # Default gesture is a freehand, translucent brush stroke (no shapes).
    assert mark.bounds is None and len(mark.points) >= 2
    assert mark.halo is False
    assert not overlay.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


def test_tap_leaves_dot_shift_drag_is_freehand_and_focus_cancel(app) -> None:
    clock = FakeClock()
    overlay = AnnotationOverlay(TargetPane.CODE, clock, FakeScheduler(clock), _colors())
    overlay.resize(200, 120)
    overlay.set_armed(True)
    overlay.show()
    QTest.mouseClick(overlay, Qt.MouseButton.LeftButton, pos=QPoint(40, 40))
    first = overlay._store.marks()[0]
    assert first.bounds is None and first.points[0] == (40.0, 40.0)  # a small dot
    QTest.mousePress(overlay, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, QPoint(80, 60))
    QTest.mouseMove(overlay, QPoint(110, 60))
    QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, QPoint(120, 60))
    second = overlay._store.marks()[1]
    assert second.bounds is None  # no circle tool any more: still a brush stroke
    overlay._start(QPointF(5, 5), Qt.KeyboardModifier.NoModifier)
    overlay.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut))
    assert overlay.mark_count() == 2
    assert overlay._press is None


def test_expiry_changes_count_and_emits_signal(app) -> None:
    clock = FakeClock()
    scheduler = FakeScheduler(clock)
    overlay = AnnotationOverlay(TargetPane.STAGE, clock, scheduler, _colors())
    overlay.set_armed(True)
    overlay.set_duration(1.0)
    spy = QSignalSpy(overlay.mark_count_changed)
    overlay.show()
    QTest.mouseClick(overlay, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
    assert spy.count() == 1
    scheduler.advance(1.0)
    assert overlay.mark_count() == 0
    assert spy.count() == 2


def test_annotation_source_has_no_hex_literals() -> None:
    source = Path("ui/overlays/annotation_overlay.py").read_text(encoding="utf-8")
    assert re.search(r"#[0-9A-Fa-f]{3,8}", source) is None


def test_freehand_mark_stays_anchored_to_letterbox_content_rect_across_aspect_changes(app) -> None:
    """Marks drawn inside a letterboxed 16:9 slide track the content rect, not the full widget rect."""
    import pytest

    clock = FakeClock()
    overlay = AnnotationOverlay(TargetPane.STAGE, clock, FakeScheduler(clock), _colors())

    def _letterbox_rect(w: int, h: int) -> tuple[float, float, float, float]:
        margin = 18 if w > 360 else 8
        aw = max(1, w - 2 * margin)
        ah = max(1, h - 2 * margin)
        tw = aw
        th = round(aw * 9.0 / 16.0)
        if th > ah:
            th = ah
            tw = round(ah * 16.0 / 9.0)
        x = (w - tw) // 2
        y = (h - th) // 2
        return (float(x), float(y), float(max(1, tw)), float(max(1, th)))

    current_size = [1000, 700]
    overlay.set_content_rect_provider(lambda: _letterbox_rect(current_size[0], current_size[1]))
    overlay.resize(*current_size)
    overlay.set_armed(True)
    overlay.show()

    sx, sy, sw, sh = _letterbox_rect(1000, 700)
    pt1 = QPoint(round(sx + 0.25 * sw), round(sy + 0.25 * sh))
    pt2 = QPoint(round(sx + 0.75 * sw), round(sy + 0.40 * sh))
    QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=pt1)
    QTest.mouseMove(overlay, pt2)
    QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=pt2)

    mark = overlay._store.marks(TargetPane.STAGE)[0]
    assert mark.bounds is None

    for new_w, new_h in ((1000, 400), (700, 800)):
        current_size[0], current_size[1] = new_w, new_h
        overlay.resize(new_w, new_h)
        nx, ny, nw, nh = _letterbox_rect(new_w, new_h)
        expected_x = nx + ((pt2.x() - sx) / sw) * nw
        expected_y = ny + ((pt2.y() - sy) / sh) * nh
        path = overlay._cached_path(mark)
        end_pt = path.currentPosition()
        assert end_pt.x() == pytest.approx(expected_x, abs=1.0)
        assert end_pt.y() == pytest.approx(expected_y, abs=1.0)
