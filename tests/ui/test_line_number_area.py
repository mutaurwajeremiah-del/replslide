from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QWidget

from ui.widgets.line_number_area import LineNumberArea


class _Editor(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.width_value = 41

    def line_number_area_width(self) -> int:
        return self.width_value

    def line_number_area_paint(self, event) -> None:
        return None


class _TrackingArea(LineNumberArea):
    def __init__(self, editor: QWidget) -> None:
        self.update_count = 0
        super().__init__(editor)

    def update(self, *args) -> None:
        self.update_count += 1
        super().update(*args)


def test_width_follows_editor(app) -> None:
    editor = _Editor()
    area = LineNumberArea(editor)
    assert area.sizeHint().width() == 41
    editor.width_value = 73
    assert area.sizeHint().width() == 73


def test_set_markers_stores_copy_and_requests_repaint(app) -> None:
    area = _TrackingArea(_Editor())
    markers = {2: "warning"}
    area.set_markers(markers)
    markers[3] = "error"
    assert area.markers == {2: "warning"}
    assert area.update_count == 1
