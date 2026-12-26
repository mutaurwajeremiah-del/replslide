"""Rows on a card: a small icon tile, a name with a line under it, and what belongs to the row at its end."""
from __future__ import annotations

import html
from typing import Optional

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from ui import chrome


class IconTile(QToolButton):
    """A picture on a small square. It only shows; it does nothing."""

    def __init__(self, icon: str, parent: Optional[QWidget] = None, tone: str = "") -> None:
        """``tone``: "success", "warning" or "error" for a coloured one."""
        super().__init__(parent)
        self.setObjectName("rowTile")
        self.setProperty("tone", tone)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        chrome.bind_icon(self, icon, role=tone or "muted", size=15)


class CardRow(QWidget):
    """Add what goes before the tile to ``lead`` and what goes at the end to ``row``."""

    def __init__(self, icon: str, title: str, line: str = "", parent: Optional[QWidget] = None, *,
                 tone: str = "", wrap: bool = False) -> None:
        """``wrap``: show all of a long line on more than one, instead of cutting it."""
        super().__init__(parent)
        self._wrap = wrap
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(10, 8, 10, 8)
        self.row.setSpacing(10)
        self.lead = QHBoxLayout()
        self.lead.setSpacing(0)
        self.row.addLayout(self.lead)
        self.row.addWidget(IconTile(icon, self, tone), 0, Qt.AlignmentFlag.AlignVCenter)
        words = QVBoxLayout()
        words.setSpacing(0)
        self.lbl_title = QLabel(self)
        self.lbl_title.setObjectName("rowTitle")
        self.lbl_line = QLabel(self)
        self.lbl_line.setObjectName("rowLine")
        for lbl, text in ((self.lbl_title, title), (self.lbl_line, line)):
            lbl.setTextFormat(Qt.TextFormat.PlainText)  # a row can show what a model said
            lbl.setText(text)
        self.lbl_line.setVisible(bool(line))
        for lbl in (self.lbl_title, self.lbl_line):
            lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            # A tooltip reads anything like a tag as markup, so say plainly that it is not.
            lbl.setToolTip(f"<qt>{html.escape(lbl.text())}</qt>" if "<" in lbl.text() else lbl.text())
            words.addWidget(lbl)
        if wrap:
            self.lbl_line.setWordWrap(True)
            policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
            policy.setHeightForWidth(True)
            self.lbl_line.setSizePolicy(policy)
        self.row.addLayout(words, 1)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(200, max(52, super().minimumSizeHint().height()) if self._wrap else 52)


class RowCard(QFrame):
    """The card the rows lie on."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("cardSurface")
        self._col = QVBoxLayout(self)
        self._col.setContentsMargins(6, 6, 6, 6)
        self._col.setSpacing(2)

    def add_row(self, row: QWidget) -> None:
        self._col.addWidget(row)
