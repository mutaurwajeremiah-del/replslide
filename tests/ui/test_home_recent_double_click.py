"""Double-clicking a recent project opens it once and never crashes.

Live run 2026-12-09 (and the 06:35 exe crash in app.log): itemActivated and itemDoubleClicked
were both connected, so one double-click opened the project twice; the list was rebuilt in
between and the late call got no item -> AttributeError -> "Unexpected Error" dialog.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from core.recents import RecentEntry
from theme.tokens import ThemeTokens
from ui.home_view import HomeView


def _double_click(widget, pos: QPointF) -> None:
    """The real event order Windows delivers (QTest.mouseDClick sends nothing offscreen)."""
    glob = QPointF(widget.mapToGlobal(pos.toPoint()))
    for kind in (
        QEvent.Type.MouseButtonPress,
        QEvent.Type.MouseButtonRelease,
        QEvent.Type.MouseButtonPress,
        QEvent.Type.MouseButtonDblClick,
        QEvent.Type.MouseButtonRelease,
    ):
        held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
        QApplication.sendEvent(
            widget, QMouseEvent(kind, pos, glob, Qt.MouseButton.LeftButton, held, Qt.KeyboardModifier.NoModifier)
        )


def _home() -> HomeView:
    home = HomeView(ThemeTokens.load(Path("design/design_tokens.json")))
    home.resize(1200, 800)
    home.set_recents([
        RecentEntry(path="C:/lectures/last", name="Last Lesson", last_opened_utc="2026-12-10"),  # shown large
        RecentEntry(path="C:/lectures/algo", name="Algorithm Lab", last_opened_utc="2026-12-09"),
    ])
    home.show()
    return home


def test_double_click_opens_a_recent_project_once(app) -> None:
    home = _home()
    opened: list[str] = []
    # Opening a project rebuilds the list, as the main window does.
    home.recent_opened.connect(lambda p: (opened.append(p), home.set_recents([])))
    item = home.recents_list.item(0)
    centre = QPointF(home.recents_list.visualItemRect(item).center())
    _double_click(home.recents_list.viewport(), centre)
    assert opened == ["C:/lectures/algo"]
    home.close()


def test_a_late_activation_with_no_item_is_ignored(app) -> None:
    home = _home()
    opened: list[str] = []
    home.recent_opened.connect(opened.append)
    home.recents_list.itemActivated.emit(None)
    assert opened == []
    home.close()
