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


def test_scene_buttons_have_different_icons_that_follow_the_theme(teacher_win) -> None:
    """They were small filled boxes: grey ones at first, and three of the four looked the same."""
    w = teacher_win
    buttons = list(w.presenter.view.scene_buttons.values())
    seen = {}
    for theme in ("light", "dark"):
        w.controller.settings.set("appearance.theme", theme)
        w._apply_all_settings_and_theme()
        seen[theme] = [b.icon().pixmap(b.iconSize()).toImage() for b in buttons]
        for i, a in enumerate(seen[theme]):
            assert all(a != other for other in seen[theme][i + 1:]), theme
    assert all(a != b for a, b in zip(seen["light"], seen["dark"]))


def test_pause_and_predict_shows_its_ampersand(teacher_win) -> None:
    view = teacher_win.presenter.view
    for b in view.activity_buttons.values():
        assert "&" not in b.text().replace("&&", ""), b.text()
        assert "&&" not in b.accessibleName()


def test_the_projector_slide_goes_edge_to_edge(teacher_win) -> None:
    """The laptop pane's decorative margin was also taken off every side of the projector's slide."""
    sm = teacher_win.stage_mode_window
    sm.canvas.resize(1280, 720)
    assert sm.canvas.slide_viewport_rect().getRect() == (0, 0, 1280, 720)
    assert teacher_win.stage.canvas.slide_viewport_rect().x() > 0, "the laptop pane keeps its margin"


def test_the_laptop_pane_shows_the_slide_while_powerpoint_is_on_the_projector(teacher_win, tmp_path) -> None:
    """It was a dark box with "Live PowerPoint Slide Show"; the projector itself must not flash a finished slide."""
    from dataclasses import replace

    from PySide6.QtGui import QColor, QPixmap

    from contracts.enums import BackendMode, SessionState, WindowMode

    still = tmp_path / "slide.png"
    pm = QPixmap(640, 360)
    pm.fill(QColor("red"))
    pm.save(str(still))

    def middle(canvas) -> str:
        canvas.resize(640, 400)
        canvas.apply_state(replace(
            canvas._state, deck_name="Deck", slide_index=1, slide_count=2, backend_mode=BackendMode.COM_LIVE,
            session_state=SessionState.RUNNING, window_mode=WindowMode.ALIGNED, current_still_path=str(still)))
        img = canvas.grab().toImage()
        return img.pixelColor(img.width() // 2, img.height() // 4).name()

    assert middle(teacher_win.stage.canvas) == "#ff0000"
    assert middle(teacher_win.stage_mode_window.canvas) != "#ff0000"


def test_the_welcome_tip_names_something_that_is_on_the_home_screen(app) -> None:
    """It said to click 'Try Sample Project': that button only exists when there are no projects at all."""
    from PySide6.QtWidgets import QLabel

    from contracts.view_states import EnvironmentViewState
    from ui.dialogs.system_dialogs import FirstRunNoticeDialog

    dlg = FirstRunNoticeDialog(EnvironmentViewState())
    text = " ".join(lab.text() for lab in dlg.findChildren(QLabel))
    dlg.deleteLater()
    assert "Try Sample Project" not in text
    assert "Samples" in text, "the Home screen's filter for the ready-made lessons"


def test_the_first_run_opens_the_terminal_tall_enough_to_use(teacher_win) -> None:
    """The first time it opened it got the bare minimum: the input box sat under the status bar."""
    w = teacher_win
    w.resize(1366, 768)
    w.show()
    QApplication.processEvents()
    panel = w.bottom_panel
    assert panel.is_collapsed, "a new teacher starts with it folded"
    panel.select_tab("terminal")  # what Run does before any output arrives
    QApplication.processEvents()
    total = sum(w.v_splitter.sizes())
    assert w.v_splitter.sizes()[1] >= int(total * 0.27) - 2


def test_a_blanked_projector_is_blank_to_its_edges(teacher_win) -> None:
    """The strips beside the slide kept their bluish glow, so the room still saw a lit screen."""
    from dataclasses import replace

    from contracts.enums import BlankKind, SessionState

    canvas = teacher_win.stage_mode_window.canvas
    canvas.resize(1600, 720)
    for kind, colour in ((BlankKind.BLACK, "#000000"), (BlankKind.WHITE, "#ffffff")):
        canvas.apply_state(replace(canvas._state, deck_name="Deck", slide_index=1, slide_count=2,
                                   session_state=SessionState.RUNNING, blank=kind))
        img = canvas.grab().toImage()
        assert img.pixelColor(img.width() // 40, img.height() // 2).name() == colour
