"""Lane B (B5) tests: Whiteboard Drawing tools vs Canvas tools split and Tidy undo."""

from __future__ import annotations

from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication

from domain.whiteboard import AddItem
from ui.widgets.whiteboard_view import Stroke


def test_whiteboard_ribbon_splits_drawing_and_canvas_tools(teacher_win) -> None:
    w = teacher_win
    rc = w.ribbon_chrome
    w.execute_command("bench.mode_board")
    QApplication.processEvents()

    home = rc.pages["home"]
    g_draw = home.groups["ctx_whiteboard"]
    g_canvas = home.groups["ctx_whiteboard_canvas"]

    assert g_draw.caption.text() == "Drawing tools"
    assert g_canvas.caption.text() == "Canvas tools"
    assert not g_draw.isHidden()
    assert not g_canvas.isHidden()

    wb = w.workbench
    assert wb._wb_tool_buttons["pen"].parentWidget() is w._whiteboard_drawing_tools
    assert wb.btn_wb_undo.parentWidget() is w._whiteboard_drawing_tools
    assert wb.btn_wb_redo.parentWidget() is w._whiteboard_drawing_tools
    assert wb.wb_width_combo.parentWidget() is w._whiteboard_drawing_tools

    assert wb.btn_wb_tidy.parentWidget() is w._whiteboard_canvas_tools
    assert wb.btn_wb_clear.parentWidget() is w._whiteboard_canvas_tools
    assert wb.btn_wb_zoom_in.parentWidget() is w._whiteboard_canvas_tools
    assert wb.btn_wb_export.parentWidget() is w._whiteboard_canvas_tools


def test_whiteboard_tidy_keeps_originals_and_undo_restores_them(teacher_win) -> None:
    wb_view = teacher_win.workbench.whiteboard
    pts = [(float(x * 6), 40.0 + float((x % 3) * 4)) for x in range(12)]
    raw = Stroke(id="s1", points=list(pts), color="text", width=3.0)
    wb_view._execute(AddItem(raw))

    tidied = wb_view.tidy_now()
    assert tidied == 1
    after_tidy = [i for i in wb_view._doc.items if isinstance(i, Stroke)]
    assert len(after_tidy) == 1
    assert after_tidy[0].original is not None
    assert list(after_tidy[0].original) == pts

    assert wb_view.undo()
    restored = [i for i in wb_view._doc.items if isinstance(i, Stroke)]
    assert len(restored) == 1
    assert list(restored[0].points) == pts
    assert restored[0].original is None
