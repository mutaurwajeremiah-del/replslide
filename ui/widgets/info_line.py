"""One line of good news, a warning or a promise, in a soft pill with a small picture (v2.9.1)."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from ui import chrome
from ui.widgets.card_rows import IconTile

_ICONS = {"success": "check", "warning": "info", "error": "alert-triangle", "": "info"}


class InfoLine(QFrame):
    """``tone``: "success", "warning", "error" or "" for a plain grey one."""

    def __init__(self, text: str = "", tone: str = "", icon: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("infoLine")
        self._own_icon = icon
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 9, 14, 9)
        row.setSpacing(10)
        self._picture = IconTile(icon or _ICONS[tone], self)
        self._picture.setObjectName("infoIcon")
        row.addWidget(self._picture, 0, Qt.AlignmentFlag.AlignTop)
        self.label = QLabel(text, self)
        self.label.setObjectName("infoText")
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        row.addWidget(self.label, 1)
        self.say(text, tone)

    def say(self, text: str, tone: str = "") -> None:
        self.label.setText(text)
        self.setProperty("tone", tone)
        chrome.bind_icon(self._picture, self._own_icon or _ICONS[tone], role=tone or ("accent" if self._own_icon else "muted"), size=16)
        chrome.repolish((self,))

    def text(self) -> str:
        return self.label.text()

    def setText(self, text: str) -> None:  # noqa: N802
        self.label.setText(text)
