"""How long the lesson is (v2.9.1): hours and minutes that scroll, quick picks, or type it."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSlider, QToolButton, QWidget

from ui import chrome, motion
from ui.widgets.choice_box import PillCombo
from ui.widgets.form_popover import FormPopover

LEAST, MOST, STEP = 5, 240, 5
QUICK = (30, 50, 60, 120)


def length_words(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    return " ".join(p for p in (f"{h} h" if h else "", f"{m} min" if m or not h else "") if p)


def _clamp(minutes: int) -> int:
    return max(LEAST, min(MOST, int(minutes)))


class WheelColumn(QSlider):
    """Numbers under each other with the chosen one in the middle: roll, drag, press, arrow keys or type.

    It is a slider to screen readers, so they read its name and its number.
    """

    typed = Signal(int)
    ROW = 33
    _LOOK = {0: (22, QFont.Weight.DemiBold, "text"), 1: (17, QFont.Weight.Medium, "text-muted"),
             2: (14, QFont.Weight.Medium, "text-subtle")}

    def __init__(self, name: str, unit: str, top: int, step: int, parent: Optional[QWidget] = None) -> None:
        super().__init__(Qt.Orientation.Vertical, parent)
        self.setRange(0, top)
        self.setSingleStep(step)
        self.setAccessibleName(name)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._unit = unit
        self._slip = 0.0  # how far the numbers are from their places, while they move
        self._rolled = 0
        self._press: Optional[QPointF] = None
        self._pulled = 0.0
        self._dragged = False
        self._typed = ""
        self._pause = QTimer(self)
        self._pause.setSingleShot(True)
        self._pause.setInterval(1200)
        self._pause.timeout.connect(self.forget_typed)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(120, 5 * self.ROW + 3)

    minimumSizeHint = sizeHint

    def neighbour(self, places: int) -> Optional[int]:
        """The number that many places below (or above, if negative) the one in the middle."""
        value, step = self.value(), self.singleStep()
        if places > 0:
            value = (value // step + places) * step
        elif places < 0:
            value = (-(-value // step) + places) * step
        return value if self.minimum() <= value <= self.maximum() else None

    def roll(self, places: int) -> None:
        """Move by whole places, as far as the numbers go."""
        while places and self.neighbour(places) is None:
            places -= 1 if places > 0 else -1
        if not places:
            return
        before = self.value()
        self.setValue(self.neighbour(places))
        if self.value() != before and self.isVisible():
            motion.retarget_variant(self, "roll", self._slip + places * self.ROW, 0.0, on_value=self._slide)

    def _slide(self, at: float) -> None:
        self._slip = float(at)
        self.update()

    # -- input ---------------------------------------------------------------------------

    def wheelEvent(self, event) -> None:  # noqa: N802
        self._rolled += event.angleDelta().y()
        places = int(self._rolled / 120)
        self._rolled -= places * 120
        self.roll(-places)
        event.accept()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self._press, self._pulled, self._dragged = event.position(), 0.0, False
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._press is None:
            return
        moved = event.position().y() - self._press.y()
        self._dragged = self._dragged or abs(moved) > 4
        if not self._dragged:
            return
        places = round((self._pulled - moved) / self.ROW)
        if places:
            before = self.value()
            target = self.neighbour(places)
            if target is not None:
                self.setValue(target)
            if self.value() != before:
                self._pulled -= places * self.ROW
        self._slide(max(-self.ROW / 2, min(self.ROW / 2, moved - self._pulled)))
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._press is None:
            return
        if not self._dragged:
            self.roll(round((event.position().y() - self.height() / 2) / self.ROW))
        elif self._slip:
            motion.retarget_variant(self, "roll", self._slip, 0.0, on_value=self._slide)
        self._press = None
        event.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        places = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1, Qt.Key.Key_PageDown: 3, Qt.Key.Key_PageUp: -3,
                  Qt.Key.Key_End: 99, Qt.Key.Key_Home: -99}.get(event.key())
        if places is not None:
            self.roll(places)
        elif event.text().isdecimal() and event.text().isascii():
            self._typed = (self._typed + event.text())[-3:]
            self._pause.start()
            self.typed.emit(int(self._typed))
        elif event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.focusNextPrevChild(event.key() == Qt.Key.Key_Right)
        else:
            event.ignore()
            return
        event.accept()

    def forget_typed(self) -> None:
        self._typed = ""

    # -- drawing -------------------------------------------------------------------------

    def paintEvent(self, _event) -> None:  # noqa: N802
        colors = chrome.current_colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        mid = self.height() / 2
        for places in (-2, -1, 1, 2, 0):
            n = self.value() if places == 0 else self.neighbour(places)
            if n is None:
                continue
            size, weight, role = self._LOOK[abs(places)]
            font = QFont(self.font())
            font.setPixelSize(size)
            font.setWeight(weight)
            p.setFont(font)
            p.setPen(QColor(colors.get(role) or colors.get("text-muted", "gray")))
            y = mid + places * (self.ROW + 1) + self._slip
            box = QRectF(0, y - self.ROW / 2, self.width(), self.ROW)
            p.drawText(box, int(Qt.AlignmentFlag.AlignCenter), str(n))
            if places == 0:
                wide = QFontMetricsF(font).horizontalAdvance(str(n))
                small = QFont(self.font())
                small.setPixelSize(13)
                small.setWeight(QFont.Weight.Normal)
                p.setFont(small)
                p.setPen(QColor(colors.get("text-muted", "gray")))
                p.drawText(QRectF(self.width() / 2 + wide / 2 + 6, y - self.ROW / 2 + 2, 40, self.ROW),
                           int(Qt.AlignmentFlag.AlignVCenter), self._unit)
        if self.hasFocus():
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(QPen(QColor(colors.get("accent", "gray")), 2))
            p.drawRoundedRect(QRectF(4, mid - 19, self.width() - 8, 38), 11, 11)
        p.end()


class _Drum(QFrame):
    """The sunken box the two columns lie in, with a band across the chosen numbers."""

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        colors = chrome.current_colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(colors.get("surface-sunken") or "gray"))
        p.drawRoundedRect(QRectF(self.rect()), 16, 16)
        p.setBrush(QColor(colors.get("accent-subtle") or "gray"))
        p.drawRoundedRect(QRectF(7, self.height() / 2 - 20, self.width() - 14, 40), 12, 12)
        p.end()


class LengthPanel(FormPopover):
    changed = Signal(int)

    def __init__(self, minutes: int, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, width=280, margin=9)
        self.body_layout.setSpacing(8)
        head = QHBoxLayout()
        head.setContentsMargins(6, 4, 6, 0)
        lbl = QLabel("Lesson length", self.body_widget)
        lbl.setObjectName("rowTitle")
        hint = QLabel("Scroll or type", self.body_widget)
        hint.setObjectName("rowLine")
        head.addWidget(lbl, 1)
        head.addWidget(hint)
        self.body_layout.addLayout(head)

        drum = _Drum(self.body_widget)
        dl = QHBoxLayout(drum)
        dl.setContentsMargins(7, 0, 7, 0)
        dl.setSpacing(0)
        self.hours = WheelColumn("Hours", "h", MOST // 60, 1, drum)
        self.minutes = WheelColumn("Minutes", "min", 59, STEP, drum)
        dl.addWidget(self.hours)
        dl.addWidget(self.minutes)
        self.body_layout.addWidget(drum)

        picks = QHBoxLayout()
        picks.setSpacing(6)
        self.quick: list[QToolButton] = []
        for n in QUICK:
            b = QToolButton(self.body_widget)
            b.setObjectName("quickPick")
            b.setText(length_words(n))
            b.setCheckable(True)
            b.clicked.connect(lambda _c=False, m=n: self.set_total(m))
            picks.addWidget(b)
            self.quick.append(b)
        picks.addStretch(1)
        self.body_layout.addLayout(picks)
        self.btn_done = QPushButton("Done", self.body_widget)
        self.btn_done.setObjectName("primaryButton")
        self.btn_done.clicked.connect(lambda: self.close_popover())
        self.body_layout.addWidget(self.btn_done)

        self._busy = False
        self._total = _clamp(minutes)
        self._show()
        self.hours.valueChanged.connect(lambda _v: self._from_columns())
        self.minutes.valueChanged.connect(lambda _v: self._from_columns())
        self.hours.typed.connect(lambda h: self.set_total(min(h, MOST // 60) * 60 + self._total % 60))
        self.minutes.typed.connect(self._typed_minutes)

    def total(self) -> int:
        return self._total

    def set_total(self, minutes: int) -> None:
        minutes = _clamp(minutes)
        changed = minutes != self._total
        self._total = minutes
        self._show()
        if changed:
            self.changed.emit(minutes)

    def _typed_minutes(self, n: int) -> None:
        """Up to 59 fills the minutes; more, such as 90, is the whole length."""
        self.set_total(n if n > 59 else self._total // 60 * 60 + n)

    def _from_columns(self) -> None:
        if not self._busy:
            self.set_total(self.hours.value() * 60 + self.minutes.value())

    def _show(self) -> None:
        self._busy = True
        self.hours.setValue(self._total // 60)
        self.minutes.setValue(self._total % 60)
        for n, b in zip(QUICK, self.quick):
            b.setChecked(n == self._total)
        self._busy = False

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.close_popover()
            event.accept()
            return
        super().keyPressEvent(event)


class LengthBox(PillCombo):
    """The menu for the lesson length. ``value``, ``setValue`` and ``valueChanged`` are in minutes."""

    valueChanged = Signal(int)

    def __init__(self, minutes: int = 50, parent: Optional[QWidget] = None) -> None:
        super().__init__("Lesson length", parent)
        self._minutes = _clamp(minutes)
        self.addItem(length_words(self._minutes))

    def value(self) -> int:
        return self._minutes

    def setValue(self, minutes: int) -> None:  # noqa: N802
        minutes = _clamp(minutes)
        if minutes == self._minutes:
            return
        self._minutes = minutes
        self.setItemText(0, length_words(minutes))
        self.updateGeometry()
        self.valueChanged.emit(minutes)

    def _make_panel(self) -> LengthPanel:
        panel = LengthPanel(self._minutes, self.window())
        panel.changed.connect(self.setValue)
        return panel

    def _first(self) -> QWidget:
        return self.panel.minutes

    def keyPressEvent(self, event) -> None:  # noqa: N802
        step = {Qt.Key.Key_Up: STEP, Qt.Key.Key_Down: -STEP}.get(event.key())
        if step and not event.modifiers() & Qt.KeyboardModifier.AltModifier:
            self.setValue(self._minutes + step)
            event.accept()
            return
        super().keyPressEvent(event)
