"""The floating tools at the bottom of the whiteboard (v2.9.1).

Every button here presses the ribbon's own button, so there is one tool, one ink and one undo.
The bar is a neighbour of the board's drawing area, never its child: students get a picture of
that area.
"""
from __future__ import annotations

from typing import Mapping, Sequence

from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QToolButton, QWidget

from ui import chrome

_TOOLS = (("pen", "pen-tool"), ("highlighter", "highlighter"), ("eraser", "eraser"), ("rect", "square"), ("stamp", "sigma"))
_GAP = 12  # from the board's bottom edge


class BoardBar(QFrame):
    def __init__(
        self,
        area: QWidget,
        tools: Mapping[str, QAbstractButton],
        inks: Sequence[QAbstractButton],
        undo: QAbstractButton,
        redo: QAbstractButton,
        parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("floatingBar")
        self.setAccessibleName("Whiteboard tools")
        self.setFixedHeight(44)
        self._area = area
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)
        self.tools = {key: self._button(tools[key], icon) for key, icon in _TOOLS}
        for b in self.tools.values():
            lay.addWidget(b)
        lay.addWidget(chrome.divider(self))
        self.inks = [self._ink(source) for source in inks]
        for b in self.inks:
            lay.addWidget(b)
        lay.addWidget(chrome.divider(self))
        self.btn_undo, self.btn_redo = self._button(undo, "undo"), self._button(redo, "redo")
        lay.addWidget(self.btn_undo)
        lay.addWidget(self.btn_redo)
        area.installEventFilter(self)

    def buttons(self) -> list[QToolButton]:
        return [*self.tools.values(), *self.inks, self.btn_undo, self.btn_redo]

    def _mirror(self, source: QAbstractButton) -> QToolButton:
        b = QToolButton(self)
        b.setAccessibleName(source.accessibleName())
        b.setToolTip(source.toolTip())
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        b.setCheckable(source.isCheckable())
        b.setChecked(source.isChecked())
        source.toggled.connect(b.setChecked)

        def press() -> None:
            source.click()
            b.setChecked(source.isChecked())  # a second press never switches the tool off

        b.clicked.connect(press)
        return b

    def _button(self, source: QAbstractButton, icon: str) -> QToolButton:
        b = self._mirror(source)
        b.setObjectName("floatingBarButton")
        chrome.bind_icon(b, icon, size=16)
        return b

    def _ink(self, source: QAbstractButton) -> QToolButton:
        b = self._mirror(source)
        b.setObjectName("swatch")
        b.setFixedSize(24, 24)
        return b

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if watched is self._area and event.type() in (QEvent.Type.Resize, QEvent.Type.Move):
            self.place(self._area.geometry())
        return False

    def place(self, area: QRect) -> None:
        """Centred at the bottom of the board; away when there is no room (the ribbon has every tool)."""
        width = self.sizeHint().width()
        fits = area.width() >= width + 2 * _GAP
        self.setVisible(fits)
        if fits:
            self.setGeometry(area.center().x() - width // 2, area.bottom() - _GAP - self.height() + 1, width, self.height())
            self.raise_()
