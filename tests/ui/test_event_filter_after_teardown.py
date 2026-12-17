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


def test_projector_helpers_after_stage_window_is_gone_do_not_raise(teacher_win) -> None:
    """The full run's warnings: workbench mode changes and enablement refreshes of a torn-down
    window reached a deleted StageModeWindow (and broke a later Spotlight test)."""
    w = teacher_win
    shiboken6.delete(w.stage_mode_window)
    w._refresh_projector_layout_if_open()
    assert w._projector_owns_ink() is False
    assert w._projector_window_active() is False


def test_notes_split_restore_after_the_view_is_gone_does_not_raise(app) -> None:
    """Luna's C4 queued a split restore that ran after its splitter was deleted; in the merged
    run that error opened the crash box and hung the suite."""
    from ui.widgets.notes_view import NotesView

    seen: list[str] = []
    import sys

    prev = sys.excepthook
    sys.excepthook = lambda t, e, tb: seen.append(repr(e))
    try:
        view = NotesView()
        view.set_mode("split")  # queues the restore
        shiboken6.delete(view)
        QApplication.processEvents()
    finally:
        sys.excepthook = prev
    assert seen == []
