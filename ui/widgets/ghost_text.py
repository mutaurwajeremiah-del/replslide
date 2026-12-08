from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QToolButton

from domain.suggestion import Suggestion


class ProvenanceChip(QToolButton):
    """Compact reference-source button shown beside a completion ghost."""

    open_requested = Signal(str, int)

    def __init__(self, parent=None) -> None:
        """Create a text-only, accessible source chip."""
        super().__init__(parent)
        self._suggestion: Optional[Suggestion] = None
        self.setObjectName("provenanceChip")
        self.setAccessibleName("Reference source")
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.clicked.connect(self._open_source)
        self.hide()

    def set_suggestion(self, suggestion: Optional[Suggestion]) -> None:
        """Display the source basename and reason, or hide when cleared."""
        self._suggestion = suggestion
        if suggestion is None:
            self.setText("")
            self.setToolTip("")
            self.setAccessibleName("Reference source")
            self.hide()
            return
        basename = suggestion.provenance_file.replace("\\", "/").rsplit("/", 1)[-1]
        self.setText(f"ref: {basename}:{suggestion.provenance_line}")
        self.setToolTip(suggestion.reason)
        self.setAccessibleName(
            f"Reference source {suggestion.provenance_file} line {suggestion.provenance_line}"
        )
        self.show()

    def _open_source(self) -> None:
        suggestion = self._suggestion
        if suggestion is not None:
            self.open_requested.emit(suggestion.provenance_file, suggestion.provenance_line)


class GhostText:
    """Small state holder and painter for uncommitted completion text."""

    def __init__(self) -> None:
        """Create an inactive ghost-text overlay."""
        self._text = ""
        self._line = 0
        self._col = 0

    def set(self, text: str, line: int, col: int) -> None:
        """Store a completion remainder and its zero-based caret location."""
        self._text = text
        self._line = line
        self._col = col

    def clear(self) -> None:
        """Remove the active completion remainder."""
        self._text = ""

    @property
    def active(self) -> bool:
        """Return whether there is ghost text to paint."""
        return bool(self._text)

    def paint(
        self,
        painter: QPainter,
        *,
        origin_x: float,
        baseline_y: float,
        line_height: float,
        font: QFont,
        color: QColor,
    ) -> None:
        """Draw the remainder at the caret; callers pass one line if real text follows."""
        if not self._text:
            return
        painter.save()
        painter.setFont(font)
        painter.setPen(color)
        for index, line in enumerate(self._text.splitlines() or [self._text]):
            painter.drawText(origin_x, baseline_y + index * line_height, line)
        painter.restore()
