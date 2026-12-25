"""The area the whiteboard lies on: see-through on the laptop, a solid board for students (v2.9.1)."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QWidget

RADIUS = 14


class BoardPaper(QWidget):
    """Following the app's colours, the panel and its light show through. A board the teacher
    fixed to light or dark is a sheet of its own with round corners."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._paper = QColor(Qt.GlobalColor.white)
        self._sheet = False

    def set_paper(self, colour: str, *, sheet: bool) -> None:
        self._paper, self._sheet = QColor(colour), sheet
        self.update()

    @property
    def paper(self) -> QColor:
        return QColor(self._paper)

    def picture(self) -> QPixmap:
        """What students are sent: everything on the board, on the board's own colour."""
        dpr = self.devicePixelRatioF()
        solid = QPixmap(round(self.width() * dpr), round(self.height() * dpr))
        solid.setDevicePixelRatio(dpr)
        solid.fill(self._paper)
        # Not grab(): that puts the window's own colour under everything.
        self.render(solid, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
        return solid

    def paintEvent(self, _event) -> None:  # noqa: N802
        if not self._sheet:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._paper)
        p.drawRoundedRect(QRectF(self.rect()), RADIUS, RADIUS)
        p.end()
