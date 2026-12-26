"""The keys of one shortcut, drawn as key caps in the middle of the widget (v2.9.1)."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QSize
from PySide6.QtGui import QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QWidget

from ui.widgets.row_paint import draw_keys, key_names


class KeyCaps(QWidget):
    _SIZE = 12

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._text = ""
        self.setAccessibleName("No keys")

    def text(self) -> str:
        return self._text

    def setText(self, keys: str) -> None:  # noqa: N802 - like a label
        self._text = keys
        self.setAccessibleName(keys or "No keys")
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(200, 28)

    minimumSizeHint = sizeHint

    def paintEvent(self, _event) -> None:  # noqa: N802
        keys = key_names(self._text)
        font = QFont(self.font())
        font.setPixelSize(self._SIZE)
        metrics = QFontMetrics(font)
        wide = sum(metrics.horizontalAdvance(k) + 16 for k in keys) + 4 * (len(keys) - 1)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        draw_keys(p, keys, (self.width() + wide) // 2, self.height() / 2, size=self._SIZE)
        p.end()
