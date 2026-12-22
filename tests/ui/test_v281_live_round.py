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


def test_the_first_present_fills_the_projector_with_the_slide(teacher_win) -> None:
    """Students saw the slide on the left half and nothing on the right, until the view was changed once."""
    from PySide6.QtCore import QRect

    sm = teacher_win.stage_mode_window
    sm.setGeometry(QRect(0, 0, 780, 400))
    sm.show()
    QApplication.processEvents()
    assert sm.canvas.width() == sm.body.width()
    sm.hide()


def test_scene_icons_use_the_theme_colours_and_follow_a_theme_change(teacher_win) -> None:
    w = teacher_win
    view = w.presenter.view
    btn = next(iter(view.scene_buttons.values()))

    def middle_left() -> str:
        return btn.icon().pixmap(28, 16).toImage().pixelColor(5, 8).name()

    for theme in ("light", "dark"):
        w.controller.settings.set("appearance.theme", theme)
        w._apply_all_settings_and_theme()
        assert middle_left() == w.theme_manager.colors()["accent"].lower(), theme


def test_pause_and_predict_shows_its_ampersand(teacher_win) -> None:
    view = teacher_win.presenter.view
    for b in view.activity_buttons.values():
        assert "&" not in b.text().replace("&&", ""), b.text()
        assert "&&" not in b.accessibleName()
