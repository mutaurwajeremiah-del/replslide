from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QWidget


class LineNumberArea(QWidget):
    """Gutter child that delegates width and painting to its editor."""

    breakpoint_toggled = Signal(int)

    def __init__(self, editor: QWidget) -> None:
        """Attach the gutter to an editor implementing the gutter callbacks."""
        super().__init__(editor)
        self._editor = editor
        self._markers: dict[int, str] = {}
        self._breakpoints: set[int] = set()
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

    def set_breakpoints(self, lines: set[int]) -> None:
        """Replace 1-based breakpoint line numbers and repaint the gutter."""
        self._breakpoints = {int(x) for x in lines if int(x) >= 1}
        self.update()

    @property
    def breakpoints(self) -> set[int]:
        """Return a copy of the active breakpoint lines."""
        return set(self._breakpoints)

    def toggle_breakpoint(self, line: int) -> bool:
        ln = int(line)
        if ln < 1:
            return False
        if ln in self._breakpoints:
            self._breakpoints.remove(ln)
            added = False
        else:
            self._breakpoints.add(ln)
            added = True
        self.update()
        self.breakpoint_toggled.emit(ln)
        return added

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            line = self._line_at_y(event.position().y())
            if line >= 1:
                self.toggle_breakpoint(line)
                event.accept()
                return
        super().mousePressEvent(event)

    def _line_at_y(self, y: float) -> int:
        ed = self._editor
        if hasattr(ed, "line_at_gutter_y"):
            return int(ed.line_at_gutter_y(y))
        return 0
