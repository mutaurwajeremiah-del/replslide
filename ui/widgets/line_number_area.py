from __future__ import annotations

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QWidget


class LineNumberArea(QWidget):
    """Gutter child that delegates width and painting to its editor."""

    def __init__(self, editor: QWidget) -> None:
        """Attach the gutter to an editor implementing the gutter callbacks."""
        super().__init__(editor)
        self._editor = editor
        self._markers: dict[int, str] = {}
        self.setObjectName("lineNumberArea")
        self.setAccessibleName("Line number gutter")

    def sizeHint(self) -> QSize:
        """Use the editor's current digit-aware width."""
        return QSize(self._editor.line_number_area_width(), 0)  # type: ignore[attr-defined]

    def paintEvent(self, event) -> None:
        """Let the editor paint line numbers and marker dots."""
        self._editor.line_number_area_paint(event)  # type: ignore[attr-defined]

    def set_markers(self, markers: dict[int, str]) -> None:
        """Replace 1-based line marker kinds and repaint the gutter."""
        self._markers = dict(markers)
        self.update()

    @property
    def markers(self) -> dict[int, str]:
        """Return a copy of the gutter marker map."""
        return dict(self._markers)
