"""A card of rows that scrolls when there are more than fit (v2.9.1)."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QScrollArea, QWidget

from ui.widgets.card_rows import RowCard


class ScrollCard(QScrollArea):
    def __init__(self, name: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("bareScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(name)
        self.rows: list[QWidget] = []
        self._new_card()

    def _new_card(self) -> None:
        self.card = RowCard(self)
        self.setWidget(self.card)
        self.card.setAutoFillBackground(False)  # setWidget turns it on, which squares the corners

    def add_row(self, row: QWidget) -> None:
        self.rows.append(row)
        self.card.add_row(row)
        if not row.testAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide):
            row.show()  # Qt would show it a moment later, too late for fit() to count it

    def clear(self) -> None:
        self.rows = []
        self._new_card()  # setWidget deletes the old one

    def fit(self, most: int = 0) -> None:
        """As tall as its rows, or ``most`` when they are taller than that."""
        self.card.layout().activate()
        lay = self.card.layout()
        wanted = lay.totalHeightForWidth(self.viewport().width()) if lay.hasHeightForWidth() else lay.sizeHint().height()
        self.setMinimumHeight(min(wanted, most) if most else wanted)
        self.setMaximumHeight(wanted)
