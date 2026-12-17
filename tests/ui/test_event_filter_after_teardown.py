"""v2.4 merge: Luna's full run crashed when a torn-down MainWindow's application-wide event
filter got a mouse press after its StageModeWindow had already been deleted. The filter
must stand down quietly instead of raising RuntimeError into Qt."""
from __future__ import annotations

import shiboken6
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QWidget


def _press() -> QMouseEvent:
    return QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5),
                       Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)


def test_mouse_press_after_stage_window_is_gone_does_not_raise(teacher_win) -> None:
    w = teacher_win
    target = QWidget(w.workbench)
    shiboken6.delete(w.stage_mode_window)  # what teardown leaves behind
    assert w.eventFilter(target, _press()) is False
    # and it removed itself from the application, so later events never reach it
    called: list[int] = []
    orig = type(w).eventFilter
    try:
        type(w).eventFilter = lambda self, *a: called.append(1) or False
        QApplication.sendEvent(target, _press())
    finally:
        type(w).eventFilter = orig
    assert not called
