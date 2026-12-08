from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QSignalSpy, QTest

from domain.whiteboard import ShapeItem, Stroke, WhiteboardDoc
from ui.widgets.whiteboard_view import WhiteboardView


def _view(app) -> WhiteboardView:
    view = WhiteboardView(WhiteboardDoc(), {"text": "#222222", "surface": "#FFFFFF", "accent": "#2455AA"})
    view.resize(500, 400)
    view.show()
    return view


def test_pen_stroke_undo_redo_syncs_graphics_and_emits(app) -> None:
    view = _view(app)
    view.set_pen("accent", 3)
    spy = QSignalSpy(view.changed)
    QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(30, 40))
    QTest.mouseMove(view.viewport(), QPoint(80, 85))
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(110, 120))
    assert len(view._doc.items) == 1 and isinstance(view._doc.items[0], Stroke)
    assert len(view._graphics) == 1 and spy.count() == 1
    assert view.undo() and not view._graphics
    assert view.redo() and len(view._graphics) == 1
    assert spy.count() == 3


def test_eraser_removes_topmost_hit_as_one_command(app) -> None:
    view = _view(app)
    view.set_pen("accent", 4)
    QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(40, 50))
    QTest.mouseMove(view.viewport(), QPoint(100, 50))
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(120, 50))
    view.set_tool("eraser")
    spy = QSignalSpy(view.changed)
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(75, 50))
    assert not view._doc.items
    assert spy.count() == 1
    assert view.undo() and len(view._doc.items) == 1


def test_shape_tool_commits_on_release(app) -> None:
    view = _view(app)
    view.set_tool("rect")
    QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(30, 40))
    QTest.mouseMove(view.viewport(), QPoint(100, 110))
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(100, 110))
    assert len(view._doc.items) == 1
    assert isinstance(view._doc.items[0], ShapeItem)
    assert view._doc.items[0].kind == "rect"


def test_save_load_round_trip_and_atomic_png_export(app, tmp_path: Path) -> None:
    view = _view(app)
    view.set_tool("ellipse")
    QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(30, 40))
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(90, 100))
    board = tmp_path / "board.json"
    view.save(board)
    loaded = WhiteboardDoc()
    from domain.whiteboard import load_board
    loaded = load_board(board)
    other = WhiteboardView(WhiteboardDoc(), {"text": "#222222", "surface": "#FFFFFF"})
    other.load_doc(loaded)
    assert len(other._graphics) == len(view._graphics) == 1
    image = tmp_path / "board.png"
    view.export_png(image)
    assert image.stat().st_size > 0
    assert list(tmp_path.glob("*.png")) == [image]


def test_source_has_no_hex_color_literals() -> None:
    source = Path("ui/widgets/whiteboard_view.py").read_text(encoding="utf-8")
    assert re.search(r"#[0-9A-Fa-f]{3,8}", source) is None
