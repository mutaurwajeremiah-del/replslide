"""2.9.0: running the class from Presenter View and from the small bar."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from application.presenter_view import ScreenInfo
from application.projector_layout import FOLLOW, normalize_source
from contracts.enums import RunState, WorkbenchMode
from contracts.settings_schema import SETTINGS_BY_KEY
from contracts.view_states import RunViewState
from ui.labels import presenter as L
from ui.presenter_window import APP, CODE, SLIDES, PresenterCoordinator

LAPTOP = ScreenInfo("laptop", True, (0, 0, 1280, 672))
PROJ = ScreenInfo("proj", False, (1366, 0, 1280, 720))


def _pump(n: int = 5) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _key(widget, key, text="") -> None:
    widget.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier, text))


@pytest.fixture
def show(shared_win):
    win = shared_win
    c = win.controller
    before = win.presenter
    c.settings.set("display.projector_source", FOLLOW)
    c.presentation.start_show(from_current=True)
    _pump()
    before.view.close()
    coord = PresenterCoordinator(win, screens=lambda: [LAPTOP, PROJ], stage_screen=lambda: "proj",
                                 output_names=lambda: {"proj": "HDMI-1"})
    coord.set_activity_source(win.predict_ui.current)
    win.presenter = coord
    win.stage_mode_window.enter_on_geometry(QRect(1366, 0, 1280, 720))
    _pump()
    try:
        yield win, coord
    finally:
        c.predict.end(save=False)
        c.polls.end()
        c.share.stop()
        coord.set_mode(SLIDES)
        coord.view.close()
        coord.control_bar.close()
        win.stage_mode_window.close()
        c.presentation.end_show()
        c.settings.set("display.projector_source", FOLLOW)
        win.presenter = before
        _pump()


# -- 7: the small bar ------------------------------------------------------------

def test_the_small_bar_has_the_scenes_and_explain_returns_both_screens(show) -> None:
    win, coord = show
    coord.apply_scene("run_it")
    _pump()
    bar = coord.control_bar
    assert bar.isVisible() and set(bar.scene_buttons) == {"explain", "show_code", "run_it", "board"}
    assert bar.scene_buttons["run_it"].isChecked() and not bar.scene_buttons["explain"].isChecked()
    bar.scene_buttons["board"].click()
    _pump()
    assert win.workbench.mode is WorkbenchMode.BOARD and bar.isVisible()
    bar.scene_buttons["explain"].click()
    _pump()
    assert coord.mode == SLIDES and coord.view.isVisible() and not bar.isVisible()
    assert win.stage_mode_window.projector_layout.source == "slides"


def test_the_small_bar_runs_and_stops_the_program(show) -> None:
    win, coord = show
    coord.set_mode(APP)
    _pump()
    bar, ran = coord.control_bar, []
    real, win.execute_command = win.execute_command, lambda cid, *a, **k: ran.append(cid)
    try:
        assert bar.btn_run.text() == "Run"
        bar.btn_run.click()
        win.controller.bus.publish(RunViewState(state=RunState.RUNNING, run_id="x"))
        _pump()
        assert bar.btn_run.text() == "Stop"
        bar.btn_run.click()
        win.controller.bus.publish(RunViewState(state=RunState.FINISHED, run_id="x"))
        _pump()
        assert bar.btn_run.text() == "Run"
    finally:
        win.execute_command = real
    assert ran == ["run.run", "run.stop"]


def test_the_small_bar_switches_between_following_and_fixed(show) -> None:
    win, coord = show
    coord.set_mode(APP)
    win._set_projector_source(FOLLOW)
    coord.sync_header()
    bar, s = coord.control_bar, win.controller.settings
    assert bar.btn_follow.text() == L.FOLLOWING_YOU
    bar.btn_follow.click()
    _pump()
    assert normalize_source(s.get("display.projector_source")) == win.stage_mode_window.projector_layout.source
    assert bar.btn_follow.text() == L.FIXED
    bar.btn_follow.click()
    _pump()
    assert normalize_source(s.get("display.projector_source")) == FOLLOW


def test_the_small_bar_fits_the_laptop(show) -> None:
    _win, coord = show
    coord.set_mode(APP)
    _pump()
    bar = coord.control_bar
    assert bar.width() <= 1280 and bar.x() >= 0


@pytest.mark.parametrize("where", ["view", "bar"])
def test_projected_code_can_be_made_larger_from_the_laptop(show, where) -> None:
    win, coord = show
    coord.apply_scene("show_code")
    if where == "view":
        coord.set_mode(SLIDES)
    _pump()
    host = coord.view if where == "view" else coord.control_bar
    assert host.btn_code_larger.isVisible() and host.btn_code_smaller.isVisible()
    win.controller.settings.set("display.projector_code_size", 100)
    host.btn_code_larger.click()
    assert win.controller.settings.get("display.projector_code_size") == 110
    host.btn_code_smaller.click()
    assert win.controller.settings.get("display.projector_code_size") == 100
    win._set_projector_source("slides")
    coord.sync_header()
    assert not host.btn_code_larger.isVisible(), "only while code is on the projector"


# -- 8: polls in Presenter View --------------------------------------------------

def _poll(win):
    win.controller.share.start("127.0.0.1", port=0)
    win.controller.polls.start("What does it print?", "predict", ["3", "6", "9"])
    _pump()
    return win.controller.polls.poll


def test_poll_votes_and_show_results_are_in_presenter_view(show) -> None:
    win, coord = show
    poll = _poll(win)
    panel, view = win.polls_ui.presenter_panel, coord.view
    assert view.predict_host.isVisible() and panel.isVisibleTo(view) and not view.next.isVisible()
    poll.vote("a", 1)
    poll.vote("b", 1)
    win.controller.polls._announce()
    _pump()
    assert "2 answers" in panel.lbl_total.text()
    assert [row[1].text() for row in panel.rows if not row[1].isHidden()] == ["0", "2", "0"]
    assert panel.btn_reveal.text() == "Show results"
    panel.btn_reveal.click()
    _pump()
    assert win.polls_ui.card.bars.isVisible() and panel.btn_reveal.text() == "Hide results"
    panel.btn_card.click()
    _pump()
    assert not win.polls_ui.card.isVisible()
    panel.btn_end.click()
    _pump()
    assert view.next.isVisible() and not view.predict_host.isVisible()


def _inside(widget, box) -> bool:
    top = widget.mapTo(box, QPoint(0, 0))
    return widget.isVisibleTo(box) and box.rect().contains(QRect(top, widget.size()))


def test_vote_again_is_always_in_sight(show) -> None:
    win, coord = show
    coord.view.resize(1280, 672)
    win.controller.predict.start("What does the program print first? " * 3, ("8 17 42", "42 17 8", "17 8 42", "none"),
                                 "A long reason only the lecturer reads. " * 6)
    win.predict_ui._place_panel()
    _pump()
    panel = win.predict_ui.panel
    for b in (panel.btn_reveal, panel.btn_revote, panel.btn_hands, panel.btn_card):
        assert _inside(b, coord.view.predict_host), b.text()
    assert panel.btn_revote.text() == "Vote again" and "neighbour" in panel.btn_revote.toolTip()


# -- 9: more of the class from Presenter View -------------------------------------

def test_sharing_quiz_and_student_code_start_from_presenter_view(show) -> None:
    win, coord = show
    view, asked = coord.view, []
    real, win.execute_command = win.execute_command, lambda cid, *a, **k: asked.append(cid)
    try:
        assert view.btn_share.text() == "Start sharing"
        for b in (view.btn_share, view.btn_quiz, view.btn_student_code):
            assert b.isVisible()
            b.click()
    finally:
        win.execute_command = real
    assert asked == ["share.start", "share.quiz", "share.submissions"]
    win.controller.share.start("127.0.0.1", port=0)
    _pump()
    assert "sharing" in view.btn_share.text().lower() and "start" not in view.btn_share.text().lower()


# -- 10: "Students see" is the truth ----------------------------------------------

def test_students_see_names_what_covers_the_projector(show) -> None:
    win, coord = show
    view = coord.view
    _poll(win)
    assert view.btn_source.text() == "Students see: Poll"
    win.controller.polls.end()
    win.share_ui.show_join_slide()
    _pump()
    coord.sync_header()
    assert view.btn_source.text() == coord.control_bar.btn_source.text() == "Students see: Join slide"
    win.share_ui.hide_join_slide()
    coord._toggle_blank()
    assert view.btn_source.text() == "Students see: Blank screen"
    coord._toggle_blank()
    assert view.btn_source.text().startswith("Students see: Slides")


def test_no_connected_chip_without_a_projector(show) -> None:
    win, coord = show
    win.stage_mode_window.close()
    _pump()
    coord._screens = lambda: [LAPTOP]
    coord.open_for_present()
    _pump()
    assert coord.view.isVisible()
    assert "connected" not in coord.view.chip_projector.text() or not coord.view.chip_projector.isVisible()
    assert coord.view.btn_source.text() == "Students see: No projector"


# -- 11 and 12: ink ----------------------------------------------------------------

def test_drawings_stay_by_default() -> None:
    spec = SETTINGS_BY_KEY["annotation.duration_s"]
    assert spec.default == 0 and spec.maximum > 0, "fading can still be chosen"


def test_a_drawing_has_no_end_time(show) -> None:
    win, _coord = show
    for ov in win._all_overlays():
        assert not ov._duration, "0 or None: until cleared or the slide changes"


def test_esc_puts_the_pen_down_before_it_asks_about_ending(show) -> None:
    win, coord = show
    view, ov = coord.view, win._stage_mode_overlay()
    coord._toggle_annotation()
    assert ov.armed
    _key(view, Qt.Key.Key_Escape)
    _pump()
    assert not ov.armed and not view.asking_end and not view.btn_annot.isChecked()
    ov.set_spotlight_active(True)
    _key(view, Qt.Key.Key_Escape)
    _pump()
    assert not ov.spotlight_view_state().active and not view.asking_end
    _key(view, Qt.Key.Key_Escape)
    assert view.asking_end
    view.keep_presenting()


# -- 13: maths ---------------------------------------------------------------------

def test_maths_in_the_notes_is_drawn_as_maths(show) -> None:
    win, coord = show
    nv = win.workbench.notes_view
    old = nv.text()
    try:
        nv.set_text("## Slide 1\nCompare $O(n^2)$ with $O(n \\log n)$.")
        coord._on_state(win.controller.presentation.view_state())
        _pump()
        notes = coord.view.notes
        assert "$" not in notes.toPlainText()
        assert len(notes.math_images) == 2 and all(not i.isNull() for i in notes.math_images.values())
        before = {k: i.height() for k, i in notes.math_images.items()}
        coord.view._zoom_notes(8)
        assert max(i.height() for i in notes.math_images.values()) > max(before.values()), "grows with A+"
    finally:
        coord.view._zoom_notes(-8)
        nv.set_text(old)


def test_the_small_bar_has_its_own_row_and_covers_no_button_of_the_app(show) -> None:
    win, coord = show
    win.showNormal()
    win.setGeometry(0, 0, 1280, 672)
    coord.set_mode(APP)
    _pump()
    bar, rc = coord.control_bar, win.ribbon_chrome
    row = QRect(rc.utility_row.mapToGlobal(QPoint(0, 0)), rc.utility_row.size())
    assert row.contains(bar.geometry())
    tall = rc.utility_row.height()
    coord.set_mode(SLIDES)
    _pump()
    assert rc.utility_row.height() < tall and win.workspace_picker.isVisibleTo(win), "the row is as before"
    # Dragged aside: the app gets its row back and the bar stays where it was put.
    coord.set_mode(APP)
    _pump()
    bar.moved_by_hand = True
    bar.moved.emit()
    _pump()
    assert rc.utility_row.height() < tall and win.workspace_picker.isVisibleTo(win)


def test_the_small_bar_follows_its_row_when_the_window_settles_late(show) -> None:
    win, coord = show
    win.showNormal()
    win.setGeometry(0, 0, 1280, 672)
    coord.set_mode(APP)
    _pump()
    bar, row = coord.control_bar, win.ribbon_chrome.utility_row
    row.setFixedHeight(row.height() + 40)  # the layout moves the row after the bar was placed
    _pump()
    at = QRect(row.mapToGlobal(QPoint(0, 0)), row.size())
    assert at.contains(bar.geometry()) and abs(at.center().y() - bar.geometry().center().y()) <= 2


def test_an_ampersand_shows_in_students_see(show) -> None:
    win, coord = show
    win.controller.predict.start("What prints?", ("1", "2"))
    _pump()
    coord.sync_header()
    assert coord.view.btn_source.text() == "Students see: Pause && Predict"  # && is drawn as &
