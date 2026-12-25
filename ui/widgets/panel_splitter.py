"""Splitter between two filled panels: an 8 px gap that is 10 px to grab (v2.9.1)."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QSplitter, QSplitterHandle, QWidget

GAP = 8
_REACH = 1  # the handle lies this far over the panel on each side


class _Handle(QSplitterHandle):
    def sizeHint(self) -> QSize:  # noqa: N802
        """Always the gap: Qt would add the stylesheet's end margins, whichever way it lies."""
        return QSize(GAP, GAP)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._reach_out()

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        self._reach_out()

    def _reach_out(self) -> None:
        across = self.orientation() == Qt.Orientation.Horizontal
        if (self.width() if across else self.height()) != GAP:
            return
        dx, dy = (_REACH, 0) if across else (0, _REACH)
        self.setGeometry(self.geometry().adjusted(-dx, -dy, dx, dy))
        self.raise_()


class PanelSplitter(QSplitter):
    def __init__(self, orientation: Qt.Orientation, parent: Optional[QWidget] = None) -> None:
        super().__init__(orientation, parent)
        self.setChildrenCollapsible(False)
        self.setHandleWidth(GAP)

    def createHandle(self) -> QSplitterHandle:  # noqa: N802
        return _Handle(self.orientation(), self)
