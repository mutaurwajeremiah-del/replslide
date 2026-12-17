"""Regression tests for ReplSlide 2.0.3: the morning hardware check of 2026-12-17."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from contracts.enums import SessionState


def _pump(n: int = 20) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _two_screens(w, monkeypatch) -> None:
    one = list(w.display_manager.descriptors())
    monkeypatch.setattr(w.display_manager, "descriptors", lambda: one * 2)


def _running(w) -> bool:
    return w.controller.presentation.view_state().session_state is SessionState.RUNNING


def test_end_show_from_the_main_window_closes_the_projector_present_opened(teacher_win, monkeypatch) -> None:
    w = teacher_win
    _two_screens(w, monkeypatch)
    w.btn_present.click()
    _pump()
    assert _running(w) and w.stage_mode_window.isVisible()

    w.btn_present.click()  # now "End Show"
    _pump()
    assert not _running(w)
    assert not w.stage_mode_window.isVisible(), "the projector stayed up after End Show"
    assert not w.presenter.view.isVisible()


def test_end_show_keeps_a_projector_the_teacher_opened_before_the_show(teacher_win, monkeypatch) -> None:
    w = teacher_win
    _two_screens(w, monkeypatch)
    w.execute_command("view.stage_mode")  # F11 first
    _pump()
    assert w.stage_mode_window.isVisible()
    w.btn_present.click()
    _pump()
    w.btn_present.click()
    _pump()
    assert not _running(w)
    assert w.stage_mode_window.isVisible()
    w.execute_command("view.stage_mode")
    _pump()


def test_present_puts_a_projector_left_on_the_whiteboard_back_on_the_slides(teacher_win, monkeypatch) -> None:
    w = teacher_win
    _two_screens(w, monkeypatch)
    w.controller.settings.set("display.projector_source", "whiteboard")
    w.btn_present.click()
    _pump()
    assert w.controller.settings.get("display.projector_source") == "follow"
    assert w.stage_mode_window.projector_layout.slides

    # A layout that already shows slides is the teacher's choice and stays.
    w.btn_present.click()
    _pump()
    w.controller.settings.set("display.projector_source", "slides_code")
    w.btn_present.click()
    _pump()
    assert w.controller.settings.get("display.projector_source") == "slides_code"


def test_one_screen_present_asks_each_time(teacher_win, monkeypatch) -> None:
    w = teacher_win
    answers = ["slides", "presenter", ""]
    asked: list[str] = []

    def ask() -> str:
        asked.append("asked")
        return answers[len(asked) - 1]

    monkeypatch.setattr(w, "_ask_single_screen_present", ask)

    w.btn_present.click()  # Slides only: the projector window on this screen
    _pump()
    assert _running(w) and w.stage_mode_window.isVisible() and not w.presenter.view.isVisible()
    w.btn_present.click()
    _pump()
    assert not w.stage_mode_window.isVisible(), "Slides only closes with the show"

    w.btn_present.click()  # Presenter View
    _pump()
    assert w.presenter.view.isVisible() and not w.stage_mode_window.isVisible()
    w.btn_present.click()
    _pump()
    assert not w.presenter.view.isVisible()

    w.btn_present.click()  # Stay in ReplSlide: the show runs in the Stage pane
    _pump()
    assert _running(w)
    assert not w.presenter.view.isVisible() and not w.stage_mode_window.isVisible()
    assert asked == ["asked"] * 3


def test_a_show_started_without_present_does_not_ask(teacher_win, monkeypatch) -> None:
    w = teacher_win
    monkeypatch.setattr(w, "_ask_single_screen_present", lambda: (_ for _ in ()).throw(AssertionError("asked")))
    w.controller.presentation.start_show(from_current=True)
    _pump()
    assert _running(w)


# -- projector views ----------------------------------------------------------------------

def test_code_on_the_projector_fills_the_width_instead_of_a_thin_strip(app) -> None:
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

    from ui.projector_mirror import ProjectorMirror

    pane = QPixmap(300, 900)  # a tall, narrow code pane
    pane.fill(QColor("red"))
    mirror = ProjectorMirror()
    img = QImage(1600, 450, QImage.Format.Format_RGB32)  # a wide projector
    img.fill(QColor("black"))
    p = QPainter(img)
    mirror._draw_filled(p, pane, QRect(0, 0, 1600, 450), (850, 870), 0)
    p.end()
    # Letterboxed, the copy was 150 px wide in the middle; filled, it is 750 px wide
    # (scaled up at most 2.5x), centred.
    assert img.pixelColor(450, 225) == QColor("red")
    assert img.pixelColor(1150, 225) == QColor("red")
    assert img.pixelColor(200, 225) == QColor("black")
    assert mirror._tops[0] > 0, "the caret band near the bottom scrolled into view"


def test_code_plus_output_draws_the_output_itself_under_the_code(teacher_win, monkeypatch) -> None:
    w = teacher_win
    pw = w.stage_mode_window
    w.execute_command("projector.show_code_output")
    _pump()
    assert pw.isVisible()
    assert pw.mirror.surface == "code"
    assert pw.output_view.isVisible() and pw.mirror.isVisible()
    assert pw.output_view.geometry().top() >= pw.mirror.geometry().bottom()
    assert pw.mirror.height() > pw.output_view.height(), "the code gets more room than the output"
    assert pw.mirror.width() == pw.body.width()
    w.execute_command("view.stage_mode")
    _pump()


def test_choosing_whiteboard_or_image_for_the_room_keeps_workbench_independent(teacher_win) -> None:
    from contracts.enums import WorkbenchMode

    w = teacher_win
    pw = w.stage_mode_window
    assert w.workbench.mode is WorkbenchMode.CODE
    w.execute_command("projector.show_whiteboard")
    _pump()
    assert w.workbench.mode is WorkbenchMode.CODE
    assert w.controller.settings.get("display.projector_source") == "whiteboard"
    assert pw.isVisible()
    w.execute_command("projector.show_image")
    _pump()
    assert w.workbench.mode is WorkbenchMode.CODE
    assert w.controller.settings.get("display.projector_source") == "image"
    w.execute_command("projector.show_code")
    _pump()
    assert w.workbench.mode is WorkbenchMode.CODE
    assert w.controller.settings.get("display.projector_source") == "code"
    w.execute_command("view.stage_mode")
    _pump()


# -- Control: Whole app / Code only --------------------------------------------------------

def test_control_code_or_app_keeps_a_way_back_and_a_way_to_end_the_show(teacher_win) -> None:
    w = teacher_win
    w.btn_present.click()  # one screen: the fixture answers "Presenter View"
    _pump()
    pc = w.presenter
    bar = pc.control_bar
    assert pc.view.isVisible() and not bar.isVisible()

    pc.view.control_actions["code"].trigger()  # Control: Code only (full screen)
    _pump()
    assert w.code_focus.active and not pc.view.isVisible()
    assert bar.isVisible(), "full-screen code hides the status bar: the bar is the way out"
    assert bar.btn_source.menu() is w.stage_mode_window.source_menu

    bar.btn_back.click()
    _pump()
    assert pc.mode == "slides" and pc.view.isVisible()
    assert not w.code_focus.active, "back to Presenter View leaves full-screen code"
    assert not bar.isVisible()

    pc.view.control_actions["app"].trigger()  # Control: Whole app
    _pump()
    assert bar.isVisible()
    bar.btn_end.click()
    _pump()
    assert _running(w), "End show only asks (v2.1: Keep presenting / End show)"
    bar.btn_end_confirm.click()
    _pump()
    assert not _running(w)
    assert not bar.isVisible() and not pc.view.isVisible()


def test_the_show_ending_in_code_only_leaves_no_full_screen_code(teacher_win) -> None:
    w = teacher_win
    w.btn_present.click()
    _pump()
    w.presenter.view.control_actions["code"].trigger()
    _pump()
    assert w.code_focus.active
    w.controller.presentation.end_show()
    _pump()
    assert not w.code_focus.active
    assert not w.presenter.control_bar.isVisible()


# -- title bar -------------------------------------------------------------------------------

def test_title_bar_takes_the_accent_colour_when_windows_shows_accent_title_bars(app, monkeypatch) -> None:
    import sys

    from PySide6.QtWidgets import QWidget

    import ui.studio_art as art

    calls: list[tuple[int, int]] = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(art, "_dwm_set", lambda hwnd, attr, value: calls.append((attr, value)) or 0)
    w = QWidget()

    monkeypatch.setattr(art, "titlebar_accent_colorref", lambda: 0x4C6899)
    art.apply_windows_titlebar_theme(w, True)
    # Dark title bar asked for, then the accent caption that keeps Minimise/Maximise visible.
    assert calls == [(20, 1), (35, 0x4C6899)]

    # Windows drops a caption colour set before the window's first show: set it again
    # once the event loop has run.
    _pump()
    assert calls == [(20, 1), (35, 0x4C6899), (20, 1), (35, 0x4C6899)]

    # A window that started minimised loses it again when restored (2.0.3 live check).
    calls.clear()
    w.show()
    w.showMinimized()
    _pump()
    calls.clear()
    w.showNormal()
    _pump()
    assert (35, 0x4C6899) in calls, "restored: the caption colour is set again"
    w.hide()

    calls.clear()
    monkeypatch.setattr(art, "titlebar_accent_colorref", lambda: None)
    art.apply_windows_titlebar_theme(w, True)
    _pump()
    assert calls == [(20, 1), (20, 1)], "accent title bars off: Windows draws the dark title bar itself"
    w.deleteLater()


def test_the_show_control_bar_stays_where_the_teacher_dragged_it(app) -> None:
    from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
    from PySide6.QtGui import QMouseEvent

    from ui.presenter_window import PresenterControlBar

    bar = PresenterControlBar()
    bar.place_on(QRect(0, 0, 1280, 720))
    start = bar.pos()

    def mouse(kind, at: QPoint) -> QMouseEvent:
        g = QPointF(at)
        return QMouseEvent(kind, QPointF(at - bar.pos()), g, g, Qt.MouseButton.LeftButton,
                           Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)

    grab = start + QPoint(5, 5)
    bar.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, grab))
    bar.mouseMoveEvent(mouse(QEvent.Type.MouseMove, grab + QPoint(-300, 500)))
    bar.mouseReleaseEvent(mouse(QEvent.Type.MouseButtonRelease, grab + QPoint(-300, 500)))
    assert bar.pos() == start + QPoint(-300, 500)
    bar.place_on(QRect(0, 0, 1280, 720))  # Control changed again: it does not jump back
    assert bar.pos() == start + QPoint(-300, 500)
    bar.deleteLater()


def test_presenter_view_themes_its_own_title_bar(app, monkeypatch) -> None:
    import ui.studio_art as art
    from ui.presenter_window import PresenterWindow

    themed: list[object] = []
    monkeypatch.setattr(art, "apply_windows_titlebar_theme", lambda w, dark: themed.append(w))
    pv = PresenterWindow()
    pv.show()
    _pump()
    assert pv in themed
    pv.close()


# -- projector plugged in after ReplSlide started ---------------------------------------------

def test_projector_is_put_on_the_screen_it_was_sent_to_if_it_lands_elsewhere(teacher_win, monkeypatch) -> None:
    """Live 2.0.3 check: with the projector connected after start, Present put the slides
    full screen on the laptop. The window is now told the screen, and checked after."""
    from PySide6.QtCore import QRect

    smw = teacher_win.stage_mode_window
    real = smw.screen()

    class _Projector:
        def name(self) -> str:
            return "\\\\.\\DISPLAY20"

        def geometry(self) -> QRect:
            return QRect(0, 0, 800, 600)

    projector = _Projector()
    placed: list[object] = []
    monkeypatch.setattr(smw, "_place_on", lambda target, rect: placed.append(target) or smw.show())
    smw.enter_on_geometry(QRect(0, 0, 800, 600), projector)
    assert placed == [projector]
    _pump(3)
    smw._check_landed_screen()  # the window is still on the laptop screen: move it once
    assert placed == [projector, projector]
    assert smw.screen() is real
    smw._check_landed_screen()
    assert placed == [projector, projector], "one correction only, never a loop"
    smw.hide()


def test_screen_for_falls_back_to_the_screen_that_overlaps_most(app, monkeypatch) -> None:
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QGuiApplication

    import ui.stage_mode as sm

    only = QGuiApplication.primaryScreen()
    monkeypatch.setattr(sm.QGuiApplication, "screenAt", staticmethod(lambda _p: None))
    assert sm._screen_for(only.geometry()) is only
    assert sm._screen_for(QRect(-50000, -50000, 10, 10)) is None


def test_a_short_file_is_shown_whole_on_the_projector_not_cropped(app) -> None:
    """Live 2.0.3 check: a 16-line file filled the width but lost main() off the bottom."""
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

    from ui.projector_mirror import ProjectorMirror

    pane = QPixmap(300, 900)  # the code pane: text down to y=400, then empty
    pane.fill(QColor("black"))
    p = QPainter(pane)
    p.fillRect(0, 0, 300, 400, QColor("red"))
    p.end()
    mirror = ProjectorMirror()
    img = QImage(1600, 450, QImage.Format.Format_RGB32)
    img.fill(QColor("blue"))
    p = QPainter(img)
    mirror._draw_filled(p, pane, QRect(0, 0, 1600, 450), (0, 20, 400), 0)
    p.end()
    # Scaled to fit 412 px of source in 450: ~1.09x, so the last line (y=399 -> ~436) shows.
    assert img.pixelColor(800, 430) == QColor("red"), "the end of the file is on the projector"
    assert img.pixelColor(800, 5) == QColor("red")


def test_code_plus_output_text_is_large_and_right_under_the_code(teacher_win) -> None:
    w = teacher_win
    pw = w.stage_mode_window
    w.execute_command("projector.show_code_output")
    _pump()
    assert pw.output_view.text.top_anchored and pw.output_view.text.lines_on_screen == 6
    w.execute_command("projector.show_output")
    _pump()
    assert not pw.output_view.text.top_anchored and pw.output_view.text.lines_on_screen == 16
    w.execute_command("view.stage_mode")
    _pump()
