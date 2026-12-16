"""Native box that live PowerPoint's slide show is embedded into (Stage pane and projector).

The slide show window becomes a borderless child of this widget's native window, so it sits
exactly in the slide area, moves and resizes with ReplSlide, and hides when the pane hides.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QWidget


@dataclass(frozen=True)
class EmbedTarget:
    """Where the slide show goes: a native parent window and its size in physical pixels."""

    hwnd: int
    width: int
    height: int


class LiveShowHost(QWidget):
    """An always-native, black, input-transparent child widget covering the slide area."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("liveShowHost")
        self.setAccessibleName("Live PowerPoint slide show")
        # Native window of its own, without forcing the whole pane to become native.
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.setAutoFillBackground(True)
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Window, Qt.GlobalColor.black)
        self.setPalette(pal)
        self.hide()

    def target(self) -> EmbedTarget:
        dpr = float(self.devicePixelRatioF()) or 1.0
        return EmbedTarget(
            hwnd=int(self.winId()),
            width=max(1, round(self.width() * dpr)),
            height=max(1, round(self.height() * dpr)),
        )
