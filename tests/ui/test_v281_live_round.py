"""Found by the v2.8.1 live round on the real laptop, second screen, PowerPoint and phone."""
from __future__ import annotations

from PySide6.QtWidgets import QApplication, QWidget


def test_the_slide_pane_does_not_become_separate_windows(teacher_win) -> None:
    """On the real screen a second copy of the slide was painted beside the first one.

    Asking for the main window's handle while it was being built turned every part of the slide pane
    into its own Windows sub-window, and Qt then paints a transparent one (the ink layer) in the wrong
    place. Only the box that holds live PowerPoint is meant to be a sub-window."""
    w = teacher_win
    w.show()
    QApplication.processEvents()
    stage = w.stage
    native = [type(k).__name__ for k in [stage, *stage.findChildren(QWidget)] if k.internalWinId() and k is not stage.canvas.show_host]
    assert native == []
