"""P2-20: whiteboard zoom, independent light/dark board, maths stamps, two-click Clear."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import WorkbenchMode
from domain.whiteboard import TextItem, WhiteboardDoc
from ui.widgets.whiteboard_view import MATH_STAMPS, ZOOM_MAX, ZOOM_MIN, WhiteboardView

COLORS = {"text": "black", "surface": "white", "ed-bg": "white", "border": "gray"}


def test_zoom_clamps_and_drawing_maps_through_zoom(app) -> None:
    v = WhiteboardView(WhiteboardDoc(), COLORS)
    v.resize(400, 300)
    v.show()
    assert v.zoom_in() == pytest.approx(1.25)
    for _ in range(20):
        v.zoom_in()
    assert v.zoom == ZOOM_MAX
    for _ in range(20):
        v.zoom_out()
    assert v.zoom == ZOOM_MIN
    v.set_zoom(2.0)
    v.horizontalScrollBar().setValue(0)
    v.verticalScrollBar().setValue(0)
    v.set_stamp("π")
    QTest.mouseClick(v.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(100, 80))
    item = v._doc.items[-1]
    assert isinstance(item, TextItem) and item.text == "π"
    # Scene point = view point / zoom (position is offset a little to centre the glyph).
    assert abs(item.pos[0] - (50 - 32 * 0.3)) < 2 and abs(item.pos[1] - (40 - 32 * 0.65)) < 2


def test_stamps_have_no_circles_and_reject_unknown(app) -> None:
    assert {"∑", "∫", "√", "π", "∞", "≤", "≥", "≠", "→"} <= set(MATH_STAMPS)
    assert not ({"○", "●", "◯", "⭕", "°"} & set(MATH_STAMPS))
    v = WhiteboardView(WhiteboardDoc(), COLORS)
    from contracts.errors import ValidationError

    with pytest.raises(ValidationError):
        v.set_stamp("○")


@pytest.fixture()
def win(tmp_path: Path):
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    w.show()
    w.home_view.btn_sample.click()
    w.workbench.set_mode(WorkbenchMode.BOARD)
    QApplication.processEvents()
    try:
        yield boot, w
    finally:
        w.close()
        boot.uninstall_crash_hook()


def test_board_theme_is_independent_and_remembered(win) -> None:
    boot, w = win
    wb = w.workbench
    app_bg = QColor(wb._colors.get("ed-bg") or wb._colors.get("surface"))
    start = wb.effective_board_theme()
    wb.btn_wb_theme.click()
    flipped = wb.effective_board_theme()
    assert flipped != start
    board_bg = QColor(wb.whiteboard._colors.get("ed-bg") or wb.whiteboard._colors.get("surface"))
    assert (board_bg.lightness() < 128) == (flipped == "dark")
    assert QColor(wb._colors.get("ed-bg") or wb._colors.get("surface")) == app_bg  # app theme untouched
    assert boot.controller.settings.get("whiteboard.board_theme") == flipped


def test_clear_board_needs_two_clicks(win) -> None:
    _boot, w = win
    wb = w.workbench
    wb._choose_stamp("∑")
    QTest.mouseClick(wb.whiteboard.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(60, 60))
    assert len(wb.whiteboard._doc.items) == 1
    wb.btn_wb_clear.click()
    assert len(wb.whiteboard._doc.items) == 1 and wb.btn_wb_clear.text() == "Click again to clear"
    wb._disarm_clear()  # the 3 s window ran out
    wb.btn_wb_clear.click()
    assert len(wb.whiteboard._doc.items) == 1
    wb.btn_wb_clear.click()
    assert wb.whiteboard._doc.items == [] and wb.btn_wb_clear.text() == ""
    assert wb.whiteboard.undo() and len(wb.whiteboard._doc.items) == 1


def test_zoom_buttons_update_label(win) -> None:
    _boot, w = win
    wb = w.workbench
    wb.btn_wb_zoom_in.click()
    assert wb.btn_wb_zoom_reset.text() == "125 %"
    wb.btn_wb_zoom_reset.click()
    assert wb.btn_wb_zoom_reset.text() == "100 %"
