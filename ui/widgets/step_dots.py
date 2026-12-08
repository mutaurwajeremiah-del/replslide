"""Interactive build-step dots under the Stage (P3-29).

One dot for the slide start (step 0) and one per on-click build. The current step is filled
with the accent colour, earlier steps are outlined in accent, later ones muted. Clicking a
dot (or Left/Right + Enter when focused) asks to jump to that step.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ui import chrome

MAX_DOTS = 24  # more builds than this read as noise; the position label still shows n/m


class StepDots(QWidget):
    step_clicked = Signal(int)

    DOT = 8
    GAP = 6

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._count = 0
        self._current = 0
        self._focus = 0
        self._enabled = True
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setVisible(False)

    # -- state
    def set_steps(self, count: Optional[int], current: Optional[int], *, enabled: bool = True) -> None:
        count = int(count or 0)
        visible = 0 < count <= MAX_DOTS and current is not None
        self._count = count if visible else 0
        self._current = max(0, min(int(current or 0), self._count))
        self._focus = self._current
        self._enabled = enabled
        self.setEnabled(enabled)
        self.setVisible(visible)
        self.setAccessibleName(f"Build step {self._current} of {self._count}" if visible else "")
        self.setToolTip("Click a dot to jump to that build step" if visible else "")
        self.updateGeometry()
        self.update()

    @property
    def dot_count(self) -> int:
        return self._count + 1 if self._count else 0

    def sizeHint(self) -> QSize:  # noqa: N802
        n = self.dot_count
        return QSize(max(0, n * self.DOT + (n - 1) * self.GAP) + 8, 24)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    def dot_rect(self, i: int) -> QRectF:
        y = (self.height() - self.DOT) / 2
        return QRectF(4 + i * (self.DOT + self.GAP), y, self.DOT, self.DOT)

    def index_at(self, x: float) -> int:
        for i in range(self.dot_count):
            r = self.dot_rect(i).adjusted(-self.GAP / 2, -8, self.GAP / 2, 8)
            if r.left() <= x <= r.right():
                return i
        return -1

    # -- input
    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        inside = self.rect().contains(event.position().toPoint())  # released off the widget: no jump
        if self._enabled and inside and event.button() == Qt.MouseButton.LeftButton:
            i = self.index_at(event.position().x())
            if i >= 0 and i != self._current:
                self.step_clicked.emit(i)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        k = event.key()
        if k in (Qt.Key.Key_Left, Qt.Key.Key_Right) and self.dot_count:
            self._focus = max(0, min(self.dot_count - 1, self._focus + (1 if k == Qt.Key.Key_Right else -1)))
            self.setAccessibleName(f"Build step {self._focus} of {self._count}")
            self.update()
            return
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self._focus != self._current:
            self.step_clicked.emit(self._focus)
            return
        super().keyPressEvent(event)

    # -- paint
    def paintEvent(self, _event) -> None:  # noqa: N802
        if not self.dot_count:
            return
        colors = chrome.current_colors()
        accent = QColor(colors.get("accent") or self.palette().color(self.palette().ColorRole.Highlight))
        muted = QColor(colors.get("text-muted") or self.palette().color(self.palette().ColorRole.PlaceholderText))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i in range(self.dot_count):
            r = self.dot_rect(i)
            if i == self._current:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(accent)
            elif i < self._current:
                p.setPen(QPen(accent, 1.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
            else:
                p.setPen(QPen(muted, 1.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(r)
            if self.hasFocus() and i == self._focus:
                p.setPen(QPen(accent, 1))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(r.adjusted(-3, -3, 3, 3))
        p.end()
