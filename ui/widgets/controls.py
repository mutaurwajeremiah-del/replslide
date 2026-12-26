"""Small shared controls (v2.9.1), so every window has the same ones."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QCheckBox, QHBoxLayout, QLabel, QLineEdit, QWidget

from theme.tokens import ACCENT_NAMES
from ui import chrome, motion
from ui.studio_art import is_dark_colors


class SearchField(QLineEdit):
    """A text box with the magnifier at its left, level with the words."""

    _ICON = 15

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setTextMargins(self._ICON + 6, 0, 0, 0)
        self.setClearButtonEnabled(True)

    def icon_rect(self) -> QRect:
        return QRect(13, (self.height() - self._ICON) // 2, self._ICON, self._ICON)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        chrome.icon("search", size=self._ICON).paint(painter, self.icon_rect())
        painter.end()


def _colour(key: str) -> QColor:
    return QColor(chrome.current_colors().get(key, "gray"))


def accent_colour(name: str) -> str:
    """That accent in the theme that is on now."""
    mode = "dark" if is_dark_colors(chrome.current_colors()) else "light"
    return motion._tokens().colors(mode, accent=name)["accent"]


def _focus_ring(p: QPainter, rect: QRectF) -> None:
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(_colour("text"), 1.5))
    p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)


class Switch(QCheckBox):
    """A check box drawn as a sliding switch; to code and screen readers it stays a check box."""

    _TRACK = QSize(36, 20)
    _KNOB = 14

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._at = 0.0  # 0 = off, 1 = on
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggled.connect(self._slide)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self._TRACK.width() + 6, 28)

    minimumSizeHint = sizeHint

    def hitButton(self, pos: QPoint) -> bool:  # noqa: N802
        return self.rect().contains(pos)

    def finish(self) -> None:
        self._move(1.0 if self.isChecked() else 0.0)

    def _move(self, at: float) -> None:
        self._at = float(at)
        self.update()

    def _slide(self, on: bool) -> None:
        if not self.isVisible():
            self.finish()
            return
        motion.retarget_variant(self, "switch", self._at, 1.0 if on else 0.0, on_value=self._move)

    def setChecked(self, on: bool) -> None:  # noqa: N802 - also with its signals blocked
        super().setChecked(on)
        if self.signalsBlocked():
            self.finish()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.45)
        track = QRectF((self.width() - self._TRACK.width()) / 2, (self.height() - self._TRACK.height()) / 2,
                       self._TRACK.width(), self._TRACK.height())
        r = track.height() / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_colour("surface-active"))
        p.drawRoundedRect(track, r, r)
        accent = _colour("accent")
        accent.setAlphaF(self._at)
        p.setBrush(accent)
        p.drawRoundedRect(track, r, r)
        gap = (track.height() - self._KNOB) / 2
        x = track.left() + gap + self._at * (track.width() - self._KNOB - 2 * gap)
        p.setBrush(_colour("on-accent" if self._at > 0.5 else "text-muted"))
        p.drawEllipse(QRectF(x, track.top() + gap, self._KNOB, self._KNOB))
        if self.hasFocus():
            _focus_ring(p, track.adjusted(-2.5, -2.5, 2.5, 2.5))
        p.end()


class _Dot(QAbstractButton):
    def __init__(self, name: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.name = name
        self.setCheckable(True)
        self.setFixedSize(32, 32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(name.title())
        self.setToolTip(name.title())

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(accent_colour(self.name)))
        grow = 1 if self.underMouse() and not self.isChecked() else 0
        p.drawEllipse(QRectF(self.rect()).adjusted(6 - grow, 6 - grow, grow - 6, grow - 6))
        if self.isChecked() or self.hasFocus():
            pen = QPen(_colour("text"), 2)
            if not self.isChecked():
                pen.setStyle(Qt.PenStyle.DotLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(self.rect()).adjusted(2, 2, -2, -2))
        p.end()


class AccentPicker(QWidget):
    """The six accent colours as dots, with the name of the chosen one."""

    chosen = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.lbl_name = QLabel("", self)
        self.lbl_name.setObjectName("mutedLabel")
        lay.addWidget(self.lbl_name)
        lay.addSpacing(4)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.buttons: dict[str, _Dot] = {}
        for name in ACCENT_NAMES:
            dot = _Dot(name, self)
            dot.toggled.connect(lambda on, n=name: on and self._on_dot(n))
            dot.installEventFilter(self)
            self._group.addButton(dot)
            self.buttons[name] = dot
            lay.addWidget(dot)
        self.set_value(ACCENT_NAMES[0])

    def value(self) -> str:
        return next(n for n, b in self.buttons.items() if b.isChecked())

    def set_value(self, name: str) -> None:
        dot = self.buttons.get(name) or self.buttons[ACCENT_NAMES[0]]
        dot.setChecked(True)
        self.lbl_name.setText(dot.name.title())

    def _on_dot(self, name: str) -> None:
        self.lbl_name.setText(name.title())
        self.chosen.emit(name)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        """Arrow keys choose, as in a group of radio buttons."""
        steps = {Qt.Key.Key_Left: -1, Qt.Key.Key_Up: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Down: 1}
        if event.type() == QEvent.Type.KeyPress and event.key() in steps:
            dots = list(self.buttons.values())
            target = dots[(dots.index(obj) + steps[event.key()]) % len(dots)]
            target.setFocus(Qt.FocusReason.TabFocusReason)
            target.setChecked(True)
            return True
        return super().eventFilter(obj, event)
