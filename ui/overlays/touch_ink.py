"""Touch-to-ink: a finger drag on a pane starts a temporary annotation stroke.

How it decides, in a few milliseconds and without polling:

* Only *synthesized* mouse events (Qt makes these from touch and pen input) are
  looked at; a real mouse is never delayed or changed.
* The finger-down press is held back.  If the finger travels more than
  ``DRAG_SLOP_PX`` before lifting, it is a drag: annotation is armed on the pane's
  overlay and the stroke starts from the original touch point.  If it lifts
  first, it was a tap and the held press + release are replayed untouched.  If it
  stays still for ``HOLD_MS`` the press is replayed so long-press still works.
* Touch ink switches itself off ``IDLE_OFF_S`` seconds after the last finger
  stroke, or at once when the real mouse is clicked on the pane.

The filter sits only on the content widgets of one pane (editor viewport, stage
canvas, image view), so the cost is one cheap Python check per event there.
"""
from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCore import QEvent, QObject, QPointF, Qt, QTimer
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QWidget

DRAG_SLOP_PX = 10.0
HOLD_MS = 280
IDLE_OFF_S = 3.0

_SYNTH = (
    Qt.MouseEventSource.MouseEventSynthesizedBySystem,
    Qt.MouseEventSource.MouseEventSynthesizedByQt,
    Qt.MouseEventSource.MouseEventSynthesizedByApplication,
)


def _is_touch(event: QMouseEvent) -> bool:
    try:
        if event.source() in _SYNTH:
            return True
    except (AttributeError, RuntimeError):
        return False
    device = event.pointingDevice()
    if device is None:
        return False
    return device.type() not in (device.DeviceType.Mouse, device.DeviceType.TouchPad, device.DeviceType.Unknown)


class TouchInkWatcher(QObject):
    """Arms ``overlay`` for a finger drag over any of ``targets``; disarms after idling."""

    def __init__(self, overlay, targets: list[QWidget], *, enabled: bool = True) -> None:
        super().__init__(overlay)
        self._overlay = overlay
        self._enabled = bool(enabled)
        self._targets: list[QWidget] = []
        self._pending: Optional[tuple[QWidget, QPointF, QPointF, Qt.KeyboardModifier]] = None
        self._inking = False
        self._passthrough = False
        self._replaying = False

        self._hold = QTimer(self)
        self._hold.setSingleShot(True)
        self._hold.setInterval(HOLD_MS)
        self._hold.timeout.connect(self._hold_expired)

        self._idle = QTimer(self)
        self._idle.setSingleShot(True)
        self._idle.setInterval(int(IDLE_OFF_S * 1000))
        self._idle.timeout.connect(self._end_session)

        overlay.touch_stroke_finished.connect(self._restart_idle)
        overlay.touch_session_ended.connect(self._on_overlay_ended)
        for widget in targets:
            self.add_target(widget)

    def add_target(self, widget: QWidget) -> None:
        target = widget.viewport() if isinstance(widget, QAbstractScrollArea) else widget
        if target in self._targets:
            return
        target.installEventFilter(self)
        self._targets.append(target)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self._reset()

    # -- event filter -----------------------------------------------------

    def eventFilter(self, obj, event) -> bool:  # noqa: C901 - small state machine
        etype = event.type()
        if etype not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick):
            return False
        if self._replaying or not self._enabled:
            return False
        if not _is_touch(event):
            return False
        if self._overlay.is_armed_manually():
            return False  # annotate mode already on: the overlay handles touch itself
        widget = obj if isinstance(obj, QWidget) else None
        if widget is None:
            return False

        if etype in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            if event.button() != Qt.MouseButton.LeftButton:
                return False
            self._pending = (widget, QPointF(event.position()), QPointF(event.globalPosition()), event.modifiers())
            self._inking = False
            self._passthrough = False
            self._hold.start()
            return True

        if self._passthrough:
            if etype == QEvent.Type.MouseButtonRelease:
                self._passthrough = False
            return False

        if etype == QEvent.Type.MouseMove:
            if self._inking:
                self._overlay.touch_ink_move(self._to_overlay(event.globalPosition()))
                return True
            if self._pending is None:
                return False
            start_global = self._pending[2]
            g = event.globalPosition()
            if math.hypot(g.x() - start_global.x(), g.y() - start_global.y()) >= DRAG_SLOP_PX:
                self._hold.stop()
                self._inking = True
                self._idle.stop()
                self._overlay.begin_touch_ink(self._to_overlay(start_global))
                self._overlay.touch_ink_move(self._to_overlay(g))
                self._pending = None
            return True

        # Release
        if self._inking:
            self._inking = False
            self._overlay.touch_ink_finish(self._to_overlay(event.globalPosition()))
            self._restart_idle()
            return True
        if self._pending is not None:
            self._hold.stop()
            pending = self._pending
            self._pending = None
            self._replay(pending, release_at=QPointF(event.position()))
            return True
        return False

    # -- helpers ----------------------------------------------------------

    def _to_overlay(self, global_pos: QPointF) -> QPointF:
        return QPointF(self._overlay.mapFromGlobal(global_pos.toPoint()))

    def _send(self, target: QWidget, etype: QEvent.Type, local: QPointF, global_pos: QPointF, buttons, mods) -> None:
        ev = QMouseEvent(etype, local, global_pos, Qt.MouseButton.LeftButton, buttons, mods)
        self._replaying = True
        try:
            QApplication.sendEvent(target, ev)
        finally:
            self._replaying = False

    def _replay(self, pending, *, release_at: Optional[QPointF]) -> None:
        widget, local, global_pos, mods = pending
        try:
            self._send(widget, QEvent.Type.MouseButtonPress, local, global_pos, Qt.MouseButton.LeftButton, mods)
            if release_at is not None:
                rel_global = QPointF(widget.mapToGlobal(release_at.toPoint()))
                self._send(widget, QEvent.Type.MouseButtonRelease, release_at, rel_global, Qt.MouseButton.NoButton, mods)
        except RuntimeError:
            pass  # widget went away

    def _hold_expired(self) -> None:
        if self._pending is None:
            return
        pending = self._pending
        self._pending = None
        self._passthrough = True
        self._replay(pending, release_at=None)

    def _restart_idle(self) -> None:
        if self._overlay.touch_session_active():
            self._idle.start()

    def _end_session(self) -> None:
        if self._overlay.gesture_in_progress():
            self._idle.start()  # still drawing: wait for this stroke to finish
            return
        self._overlay.end_touch_ink()

    def _on_overlay_ended(self) -> None:
        self._idle.stop()
        self._inking = False

    def _reset(self) -> None:
        self._hold.stop()
        self._pending = None
        self._inking = False
        self._passthrough = False
        self._end_session()
