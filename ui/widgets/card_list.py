"""A list of card rows to choose from, each with a "…" menu when there is something to do with it (v2.9.1).

The rows are the shared ``CardRow``; choosing, arrow keys and screen readers come from the list itself."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QToolButton, QWidget

from ui import chrome
from ui.widgets.card_rows import CardRow

ROW = 52


class CardList(QListWidget):
    menu_wanted = Signal(str, QPoint)  # the row's key, and where the menu opens

    def __init__(self, name: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("cardList")
        self.setAccessibleName(name)
        self.setSpacing(1)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)

    def add(self, key: str, row: CardRow, says: str = "", *, more: str = "") -> None:
        """``says``: what a screen reader reads besides the row's two lines; ``more``: the "…" button's hint."""
        row.row.setContentsMargins(0, 8, 0, 8)  # the list already leaves room round a row
        if more:
            button = QToolButton(row)
            button.setObjectName("floatingBarButton")
            button.setAccessibleName(f"More for {row.lbl_title.text()}")
            button.setToolTip(more)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the list's own keys reach the same menu
            chrome.bind_icon(button, "more")
            button.clicked.connect(lambda: self._open_menu(key, button.mapToGlobal(QPoint(0, button.height()))))
            row.row.addWidget(button)
        item = QListWidgetItem(self)
        item.setData(Qt.ItemDataRole.UserRole, key)
        item.setData(Qt.ItemDataRole.AccessibleTextRole,
                     ". ".join(t for t in (row.lbl_title.text(), row.lbl_line.text(), says) if t))
        item.setSizeHint(QSize(0, ROW))
        self.setItemWidget(item, row)

    def keys(self) -> list[str]:
        return [str(self.item(i).data(Qt.ItemDataRole.UserRole)) for i in range(self.count())]

    def key(self) -> str:
        item = self.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole)) if item is not None else ""

    def select(self, key: str) -> bool:
        if key not in self.keys():
            return False
        self.setCurrentRow(self.keys().index(key))
        return True

    def rows(self) -> list[CardRow]:
        return [self.itemWidget(self.item(i)) for i in range(self.count())]

    def fit(self, least: int, most: int) -> None:
        """Room for this many rows; the rest scrolls."""
        self.setMinimumHeight((ROW + 2) * min(max(self.count(), least), most) + 12)

    def hug(self) -> None:
        """No taller than its rows; with less room, it scrolls."""
        self.setMaximumHeight((ROW + 2) * max(1, self.count()) + 12)

    def _open_menu(self, key: str, at: QPoint) -> None:
        self.select(key)
        self.menu_wanted.emit(key, at)

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - the right button, the Menu key and Shift+F10
        item = self.itemAt(event.pos()) if event.reason() == event.Reason.Mouse else self.currentItem()
        if item is None:
            return
        at = event.globalPos() if event.reason() == event.Reason.Mouse \
            else self.viewport().mapToGlobal(self.visualItemRect(item).center())
        self._open_menu(str(item.data(Qt.ItemDataRole.UserRole)), at)
