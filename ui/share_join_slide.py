"""Classroom Share join slide: a full-screen "Join this class" page (QR code, address, PIN) shown on
the projector screen, so students scan the room's screen and not the lecturer's laptop.

It is its own frameless window laid over the projector (or over the screen the projector would
use when it is closed), so whatever the projector showed before is untouched underneath:
hiding the join slide simply reveals it again. Sharing keeps running while it is hidden.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, QObject, QRect, Qt, Signal
from PySide6.QtGui import QFontMetricsF
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLayout, QVBoxLayout, QWidget

from application.classroom_share import ShareViewState
from ui.activity_card import set_text_px

STEPS = ("Join the classroom Wi-Fi", "Scan the code with your phone camera", "Or open the address and type the PIN")
STEPS_NO_QR = ("Join the classroom Wi-Fi", "Open the address on your phone", "Type the PIN")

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
        self._disc_color = "transparent"
        lay = self._lay = QVBoxLayout(self)
        lay.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        # The QR code on the left, the steps and the PIN beside it, so both can be large; the
        # address needs the whole width of the slide for itself.
        self.qr: Optional[QWidget] = None
        self._middle = QHBoxLayout()
        self._qr_slot = QVBoxLayout()
        self._middle.addLayout(self._qr_slot)
        side = self._side = QVBoxLayout()
        side.addStretch(1)
        self.lbl_title = QLabel("Join this class", self)
        side.addWidget(self.lbl_title)
        self.steps: list[tuple[QLabel, QLabel]] = []
        for number, text in enumerate(STEPS, start=1):
            row = QHBoxLayout()
            disc, words = QLabel(str(number), self), QLabel(text, self)
            disc.setObjectName("joinDisc")
            disc.setAlignment(Qt.AlignmentFlag.AlignCenter)
            words.setObjectName("joinHint")
            row.addWidget(disc)
            row.addWidget(words, 1)
            side.addLayout(row)
            self.steps.append((disc, words))
        box = self.pin_box = QFrame(self)
        box.setObjectName("joinPin")
        in_box = QHBoxLayout(box)
        self.lbl_pin_word = QLabel("PIN", box)
        self.lbl_pin_word.setObjectName("joinHint")
        self.lbl_pin = QLabel(box)
        self.lbl_pin.setObjectName("joinPinNumber")
        in_box.addWidget(self.lbl_pin_word)
        in_box.addWidget(self.lbl_pin)
        side.addWidget(box, 0, Qt.AlignmentFlag.AlignLeft)
        side.addStretch(1)
        self._middle.addLayout(side, 1)
        lay.addLayout(self._middle, 1)
        self.lbl_url = QLabel(self)
        self.lbl_url.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.lbl_url)

    # -- content -------------------------------------------------------------------

    def set_state(self, st: ShareViewState, matrix) -> None:
        from ui.classroom_share import QrWidget  # local: classroom_share imports this module

        if self.qr is not None:
            self._qr_slot.removeWidget(self.qr)
            self.qr.deleteLater()
        self.qr = QrWidget(matrix, self)
        self.qr.setAccessibleName("QR code to join the class")
        self.qr.setVisible(bool(matrix))
        self._qr_slot.addWidget(self.qr)
        self.lbl_url.setText(st.url.removeprefix("http://").rstrip("/"))
        self.lbl_url.setAccessibleName(st.url)
        self.lbl_pin.setText(f"{st.pin[:3]} {st.pin[3:]}")
        self.lbl_pin.setAccessibleName(f"PIN {st.pin}")
        for (_disc, words), text in zip(self.steps, STEPS if matrix else STEPS_NO_QR):
            words.setText(text)
        self._fit_fonts()

    def apply_colors(self, colors: dict) -> None:
        bg = colors.get("bg", "black")
        fg = colors.get("text", "white")
        accent = colors.get("accent", fg)
        muted = colors.get("text-muted", fg)
        self.setStyleSheet(
            f"QWidget#shareJoinSlide {{ background: {bg}; }}"
            f" QLabel {{ color: {fg}; background: transparent; }}"
            f" QLabel#joinHint {{ color: {muted}; }}"
            f" QLabel#joinDisc {{ color: {accent}; }}"
            f" QFrame#joinPin {{ background: {colors.get('surface', bg)}; border: none; }}"
            f" QLabel#joinPinNumber {{ color: {accent}; }}"
        )
        self._disc_color = colors.get("accent-subtle", bg)
        self.setAutoFillBackground(True)
        self._fit_fonts()

    def _fit_fonts(self) -> None:
        h, w = max(240, self.height()), max(320, self.width())
        edge, margin, between = int(h * 0.04), int(w * 0.04), int(w * 0.035)
        self._lay.setContentsMargins(margin, edge, margin, edge)
        self._lay.setSpacing(edge // 2)
        self._middle.setSpacing(between)
        self._side.setSpacing(int(h * 0.016))
        wide = w - 2 * margin

        def fit(label: QLabel, share: float, bold: bool, room: int, extra: str = "") -> int:
            px = int(h * share)
            set_text_px(label, px, bold, extra)
            need = QFontMetricsF(label.font()).horizontalAdvance(label.text()) + 8
            if need > room:  # a long address gets smaller, never cut
                px = int(px * room / need)
                set_text_px(label, px, bold, extra)
            return px

        fit(self.lbl_url, 0.105, True, wide)
        side = max(64, min(h - 2 * edge - edge // 2 - self.lbl_url.sizeHint().height(), int(wide * 0.5), int(h * 0.72)))
        if self.qr is not None:
            self.qr.setFixedSize(side, side)
            if not self.qr.isHidden():
                wide -= side + between
        fit(self.lbl_title, 0.075, True, wide)
        disc = int(h * 0.055)
        step_px = min(fit(words, 0.045, False, wide - disc - int(h * 0.02)) for _d, words in self.steps)
        for number, words in self.steps:  # all three the same size
            set_text_px(words, step_px)
            number.setFixedSize(disc, disc)
            set_text_px(number, int(disc * 0.55), True, f"background: {self._disc_color}; border-radius: {disc // 2}px;")
        pad = int(h * 0.022)
        self.pin_box.layout().setContentsMargins(pad, pad // 2, pad, pad // 2)
        self.pin_box.layout().setSpacing(pad)
        set_text_px(self.lbl_pin_word, step_px, True)
        fit(self.lbl_pin, 0.17, True, wide - 3 * pad - self.lbl_pin_word.sizeHint().width())
        self.pin_box.setStyleSheet(f"QFrame#joinPin {{ border-radius: {int(h * 0.025)}px; margin-top: {pad}px; }}")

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
