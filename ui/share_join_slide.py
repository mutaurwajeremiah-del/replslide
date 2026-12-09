"""Classroom Share join slide: a full-screen "Join this class" page (QR code, address, PIN) shown on
the projector screen, so students scan the room's screen and not the lecturer's laptop.

It is its own frameless window laid over the projector (or over the screen the projector would
use when it is closed), so whatever the projector showed before is untouched underneath:
hiding the join slide simply reveals it again. Sharing keeps running while it is hidden.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, QObject, QRect, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from application.classroom_share import ShareViewState

#: Keys that hide the join slide when it has focus (the lecturer clicked it on the projector).
HIDE_KEYS = {
    Qt.Key.Key_Escape,
    Qt.Key.Key_Space,
    Qt.Key.Key_Right,
    Qt.Key.Key_PageDown,
    Qt.Key.Key_Return,
    Qt.Key.Key_Enter,
}


class JoinSlideWindow(QWidget):
    """The projected join page. ``dismissed`` fires when it hides itself (key or click)."""

    dismissed = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        # Showing it must not steal the keyboard from the laptop window the lecturer types in.
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setObjectName("shareJoinSlide")
        self.setAccessibleName("Classroom Share join slide")
        self.setWindowTitle("Join this class")
        self._follow: Optional[QWidget] = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 16, 24, 16)
        lay.setSpacing(6)
        self.lbl_title = QLabel("Join this class", self)
        self.lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.lbl_title)
        self.qr: Optional[QWidget] = None
        self._qr_slot = QVBoxLayout()
        lay.addLayout(self._qr_slot, 1)
        self.lbl_url = QLabel(self)
        self.lbl_url.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.lbl_url)
        self.lbl_pin = QLabel(self)
        self.lbl_pin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.lbl_pin)
        self.lbl_hint = QLabel("Scan the code with your phone camera, or open the address, then enter the PIN.", self)
        self.lbl_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_hint.setWordWrap(True)
        lay.addWidget(self.lbl_hint)

    # -- content -------------------------------------------------------------------

    def set_state(self, st: ShareViewState, matrix) -> None:
        from ui.classroom_share import QrWidget  # local: classroom_share imports this module

        if self.qr is not None:
            self._qr_slot.removeWidget(self.qr)
            self.qr.deleteLater()
        self.qr = QrWidget(matrix, self)
        self.qr.setAccessibleName("QR code to join the class")
        self.qr.setMinimumSize(64, 64)  # it fills the space left; never pushes past the screen
        self._qr_slot.addWidget(self.qr, 1)
        self.lbl_url.setText(st.url)
        self.lbl_pin.setText(f"PIN  {st.pin[:3]} {st.pin[3:]}")
        self.lbl_hint.setVisible(True)
        if not matrix:
            self.lbl_hint.setText("Open the address on your phone, then enter the PIN.")

    def apply_colors(self, colors: dict) -> None:
        bg = colors.get("surface", "black")
        fg = colors.get("text", "white")
        muted = colors.get("text-muted", fg)
        self.setStyleSheet(
            f"QWidget#shareJoinSlide {{ background: {bg}; }}"
            f" QLabel {{ color: {fg}; background: transparent; }}"
            f" QLabel#joinHint {{ color: {muted}; }}"
        )
        self.lbl_hint.setObjectName("joinHint")
        self.setAutoFillBackground(True)

    def _fit_fonts(self) -> None:
        h = max(240, self.height())
        for label, share, bold in ((self.lbl_title, 0.07, True), (self.lbl_url, 0.055, False), (self.lbl_pin, 0.09, True), (self.lbl_hint, 0.03, False)):
            f = QFont(label.font())
            f.setPixelSize(max(12, int(h * share)))
            f.setBold(bold)
            label.setFont(f)

    # -- placement -----------------------------------------------------------------

    def show_on(self, rect: QRect, follow: Optional[QWidget] = None) -> None:
        """Cover ``rect`` (the projector screen); keep covering ``follow`` if it moves."""
        if self._follow is not None and self._follow is not follow:
            self._follow.removeEventFilter(self)
        self._follow = follow
        if follow is not None:
            follow.installEventFilter(self)
        self.setGeometry(rect)
        self._fit_fonts()
        self.show()
        self.raise_()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is self._follow and self.isVisible():
            if event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
                self.setGeometry(self._follow.geometry())
            elif event.type() == QEvent.Type.Hide:
                self.hide()  # the projector closed: the join slide goes with it
                self.dismissed.emit()
        return False

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_fonts()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in HIDE_KEYS:
            self.hide()
            self.dismissed.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self.hide()
        self.dismissed.emit()
        event.accept()
