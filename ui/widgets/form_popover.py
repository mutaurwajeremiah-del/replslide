"""A small round window beside a button that holds controls (v2.9.1)."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QWidget

from ui import chrome
from ui.widgets.shared_chrome import StudioPopover

RADIUS = 20


class FormPopover(StudioPopover):
    """Put the controls in ``body_layout``."""

    def __init__(self, parent: Optional[QWidget] = None, *, width: int = 280, margin: int = 8) -> None:
        super().__init__(parent, min_width=width, max_width=width)
        self._radius = RADIUS
        # The plain popover's own style also reached the fields and buttons inside it and made them see-through.
        for w, name in ((self.scroll, "bareScroll"), (self.body_widget, "bareBody")):
            w.setStyleSheet("")
            chrome.set_object_name(w, name)
        self.root_layout.setContentsMargins(margin, margin, margin, margin)
        self._margin = margin

    def refit(self) -> None:
        """As tall as what is in it now, without leaving the screen."""
        self.body_layout.activate()
        full = tall = self.body_layout.sizeHint().height() + 2 * self._margin
        screen = self.screen()
        if screen is not None:
            area = screen.availableGeometry()
            tall = min(tall, int(area.height() * 0.9))
            top = min(self.y(), area.bottom() - 6 - tall)
            self.move(self.x(), max(area.top() + 6, top))
        bars = Qt.ScrollBarPolicy
        self.scroll.setVerticalScrollBarPolicy(bars.ScrollBarAsNeeded if tall < full else bars.ScrollBarAlwaysOff)
        self.resize(self.width(), tall)
        self._final_rect = self.geometry()

    def open_beside(self, anchor: QWidget, focus: Optional[QWidget] = None, *, side: str = "below") -> None:
        self.popup_beside(anchor, side=side)
        self._geo_anim.stop()  # controls that grow look wrong, unlike a list; it still fades in
        self.setGeometry(self._final_rect)
        self.refit()
        if focus is not None:
            focus.setFocus()
            QTimer.singleShot(0, focus, focus.setFocus)
