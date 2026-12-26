"""Rows on a card: a small icon tile, a name with a line under it, and what belongs to the row at its end."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget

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


class RowLabel(QLabel):
    """One line of words that ends in "…" where there is no room for all of them; the tooltip has the rest."""

    def shown_text(self) -> str:
        if self.wordWrap():
            return self.text()
        return self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.contentsRect().width())

    def paintEvent(self, event) -> None:  # noqa: N802
        shown = self.shown_text()
        if shown == self.text():
            super().paintEvent(event)
            return
        p = QPainter(self)
        self.style().drawItemText(p, self.contentsRect(), int(self.alignment()), self.palette(), self.isEnabled(), shown,
                                  self.foregroundRole())
        p.end()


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
        if icon:
            self.row.addWidget(IconTile(icon, self, tone), 0, Qt.AlignmentFlag.AlignVCenter)
        words = QVBoxLayout()
        words.setSpacing(0)
        self.lbl_title = RowLabel(title, self)
        self.lbl_title.setObjectName("rowTitle")
        self.lbl_line = RowLabel(line, self)
        self.lbl_line.setObjectName("rowLine")
        self.lbl_line.setVisible(bool(line))
        for lbl in (self.lbl_title, self.lbl_line):
            lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            lbl.setTextFormat(Qt.TextFormat.PlainText)  # names come from students, packs and files
            lbl.setToolTip(chrome.plain_tip(lbl.text()))
            words.addWidget(lbl)
        if wrap:
            self.lbl_line.setWordWrap(True)
            policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
            policy.setHeightForWidth(True)
            self.lbl_line.setSizePolicy(policy)
        self.row.addLayout(words, 1)

    def say(self, line: str) -> None:
        """Change the line under the name."""
        self.lbl_line.setText(line)
        self.lbl_line.setToolTip(chrome.plain_tip(line))
        self.lbl_line.setVisible(bool(line))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(200, max(52, super().minimumSizeHint().height()) if self._wrap else 52)


class TickRow(CardRow):
    """Something to tick: the whole row is the button."""

    def __init__(self, title: str, line: str = "", parent: Optional[QWidget] = None, *, on: bool = False) -> None:
        super().__init__("", title, line, parent)
        self.box = QCheckBox(self)
        self.box.setAccessibleName(title)
        self.box.setAccessibleDescription(line)
        self.box.setChecked(on)
        self.row.addWidget(self.box)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def say(self, line: str) -> None:
        super().say(line)
        self.box.setAccessibleDescription(line)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.box.isEnabled() and self.rect().contains(event.position().toPoint()):
            self.box.toggle()

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(200, 38 if self.lbl_line.isHidden() else 54)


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
