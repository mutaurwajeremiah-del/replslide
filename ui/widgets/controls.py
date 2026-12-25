"""Small shared controls (v2.9.1), so every window has the same ones."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QRect
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QLineEdit, QWidget

from ui import chrome


class SearchField(QLineEdit):
    """A text box with the magnifier at its left, level with the words."""

    _ICON = 15

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setTextMargins(self._ICON + 6, 0, 0, 0)
        self.setClearButtonEnabled(True)

    def icon_rect(self) -> QRect:
        return QRect(13, (self.height() - self._ICON) // 2, self._ICON, self._ICON)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        chrome.icon("search", size=self._ICON).paint(painter, self.icon_rect())
        painter.end()
