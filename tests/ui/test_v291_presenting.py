"""v2.9.1: one bar for both screens, and the redrawn Presenter View."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QWidget

from application.presenter_view import ScreenInfo
from application.projector_layout import FOLLOW, PROJECTOR_SOURCES, normalize_source
from application.teaching_scenes import BUILT_IN_SCENES
from contracts.enums import BlankKind
from domain.cues import Cue, CueKind
from ui.presenter_window import APP, CODE, SLIDES, PresenterCoordinator
from ui.widgets.show_bar import BLANK, ShowBar

LAPTOP = ScreenInfo("laptop", True, (0, 0, 1280, 672))
PROJ = ScreenInfo("proj", False, (1366, 0, 1280, 720))


def _pump(n: int = 5) -> None:
    for _ in range(n):
        QApplication.processEvents()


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
        for cue in c.cues.cues:
            c.cues.remove(cue.id)
        coord.set_mode(SLIDES)
        if c.presentation.view_state().blank is not BlankKind.NONE:
            coord._toggle_blank()
        coord.view.close()
        win.stage_mode_window.close()
        c.presentation.end_show()
        c.settings.set("display.projector_source", FOLLOW)
        win.presenter = before
        _pump()


@pytest.fixture
def bar(app):
    host = QWidget()
    b = ShowBar(host, scenes=BUILT_IN_SCENES)
    host.resize(1366, 60)
    b.setGeometry(16, 4, 1334, 48)
    host.show()
    _pump()
    yield b
    host.close()


def _chosen(win) -> tuple[str, str]:
    lay = win.stage_mode_window.projector_layout
    return normalize_source(win.controller.settings.get("display.projector_source")), lay.source


# -- 4.1 one bar, in the same place --------------------------------------------------

def test_the_bar_sits_in_the_same_place_on_all_three_screens(show) -> None:
    win, coord = show
    places = []
    for mode, bar in ((SLIDES, coord.view.show_bar), (APP, win.show_bar), (CODE, win.show_bar)):
        coord.set_mode(mode)
        _pump()
        assert bar.isVisible(), mode
        assert bar.my_screen[mode].isChecked() and sum(b.isChecked() for b in bar.my_screen.values()) == 1
        places.append((bar.mapTo(bar.window(), QPoint(0, 0)), bar.height()))
    assert places[1] == places[2] and places[0][0] == places[1][0] and places[0][1] == places[1][1]


def test_the_bar_is_only_there_during_a_show(show) -> None:
    win, coord = show
    coord.set_mode(APP)
    _pump()
    assert win.show_bar.isVisible()
    win.stage_mode_window.close()
    _pump()
    assert not win.show_bar.isVisible()


@pytest.mark.parametrize("source", [*PROJECTOR_SOURCES, BLANK])
def test_my_screen_never_changes_what_students_see(show, source) -> None:
    win, coord = show
    coord.view.show_bar.view_chosen.emit(source)
    _pump()
    before = _chosen(win), win.controller.presentation.view_state().blank
    for mode in (APP, CODE, SLIDES, CODE, APP, SLIDES):
        (coord.view.show_bar if coord.mode == SLIDES else win.show_bar).my_screen[mode].click()
        _pump()
        assert coord.mode == mode
        assert (_chosen(win), win.controller.presentation.view_state().blank) == before, mode


@pytest.mark.parametrize("mode", [SLIDES, APP, CODE])
def test_students_see_never_changes_my_screen(show, mode) -> None:
    win, coord = show
    coord.set_mode(mode)
    _pump()
    bar = coord.view.show_bar if mode == SLIDES else win.show_bar
    for key, source in (("code", "code"), ("whiteboard", "whiteboard"), ("slides", "slides")):
        bar.views[key].click()
        _pump()
        assert _chosen(win)[1] == source and coord.mode == mode and bar.isVisible()
        assert bar.views[key].isChecked()


def test_blank_covers_the_slides_and_another_choice_lifts_it(show) -> None:
    win, coord = show
    bar, pres = coord.view.show_bar, win.controller.presentation
    bar.views["slides"].click()
    bar.views[BLANK].click()
    _pump()
    assert pres.view_state().blank is not BlankKind.NONE and bar.views[BLANK].isChecked()
    assert not bar.views["slides"].isChecked()
    bar.views["slides"].click()
    _pump()
    assert pres.view_state().blank is BlankKind.NONE and bar.views["slides"].isChecked()
    bar.views[BLANK].click()
    bar.views[BLANK].click()  # pressed again: back to what was there
    _pump()
    assert pres.view_state().blank is BlankKind.NONE


def test_blank_from_another_view_blanks_the_projector(show) -> None:
    win, coord = show
    bar = coord.view.show_bar
    bar.views["code"].click()
    bar.views[BLANK].click()
    _pump()
    assert win.controller.presentation.view_state().blank is not BlankKind.NONE
    assert win.stage_mode_window.projector_layout.slides  # the blank is really what the room sees
    assert bar.views[BLANK].isChecked()


def _source(win) -> str:
    return normalize_source(win.controller.settings.get("display.projector_source"))


def test_blank_never_forgets_the_view_students_had(show) -> None:
    """Whatever lifts the blank (the bar, a key, the clicker), the chosen view comes back."""
    win, coord = show
    bar, pres = coord.view.show_bar, win.controller.presentation
    bar.views["code"].click()
    bar.views[BLANK].click()
    _pump()
    assert _source(win) == "code"  # what is kept for the next show
    pres.set_blank(pres.view_state().blank)  # a key or the clicker lifts it
    _pump()
    assert win.stage_mode_window.projector_layout.source == "code" and bar.views["code"].isChecked()
    bar.views[BLANK].click()
    bar.views["slides"].click()  # another choice while it is blank is kept
    _pump()
    assert _source(win) == "slides" and pres.view_state().blank is BlankKind.NONE


def test_blank_can_be_undone_without_a_projector_window(show) -> None:
    win, coord = show
    bar, pres = coord.view.show_bar, win.controller.presentation
    win.stage_mode_window.hide()
    for source in ("slides", "code"):
        win.controller.settings.set("display.projector_source", source)
        coord.choose_view(BLANK)
        _pump()
        assert pres.view_state().blank is not BlankKind.NONE and bar.views[BLANK].isChecked()
        coord.choose_view(BLANK)
        _pump()
        assert pres.view_state().blank is BlankKind.NONE and not bar.views[BLANK].isChecked()
        assert not win.stage_mode_window.isVisible() and _source(win) == source


def test_a_shortcut_does_not_end_the_hold_of_follow_me(show) -> None:
    win, coord = show
    win.hold_projector_view()
    held = win._held_view
    assert held is not None
    for text, mods in (("\x03", Qt.KeyboardModifier.ControlModifier), ("4", Qt.KeyboardModifier.AltModifier)):
        win.eventFilter(win.workbench.editor, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F24, mods, text))
        assert win._held_view == held
    win.eventFilter(win.workbench.editor, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F24, Qt.KeyboardModifier.NoModifier, "a"))
    assert win._held_view is None
    win.hold_projector_view()
    win._exit_stage_mode()
    _pump()
    assert win._held_view is None  # the next show starts afresh


# -- the bar by itself -----------------------------------------------------------------

def test_more_names_the_view_that_has_no_button(bar) -> None:
    bar.apply(mode=SLIDES, seen="Code + Output", view="code_output", scene=None, live=True, output="HDMI-1")
    assert bar.btn_more.text() == "Code + Output" and bar.btn_more.isChecked()
    assert not any(b.isChecked() for b in bar.views.values())
    bar.apply(mode=SLIDES, seen="Code", view="code", scene=None, live=True, output="HDMI-1")
    assert bar.btn_more.text() == "More" and not bar.btn_more.isChecked() and bar.views["code"].isChecked()


def test_more_says_when_the_projector_follows_me(bar) -> None:
    """2.9.0 showed "Following you" or "Fixed"; the pressed view alone would not say which."""
    said = dict(mode=APP, seen="Code", view="code", scene=None, live=True, output="HDMI-1")
    bar.apply(**said, following=True)
    assert bar.btn_more.text() == "Follow me" and not bar.btn_more.isChecked() and bar.views["code"].isChecked()
    assert bar.view_actions["follow"].isChecked()
    bar.apply(**said, following=False)
    assert bar.btn_more.text() == "More" and not bar.view_actions["follow"].isChecked()


def test_the_cue_message_does_not_cover_the_strip(show) -> None:
    win, coord = show
    win.showNormal()
    win.setGeometry(0, 0, 1366, 736)
    coord.set_mode(APP)
    _pump()
    pill, strip = win.cue_ui.pill, win.stage.filmstrip
    pill.setParent(win.stage)
    pill.show_text("Slide 2 cue: run main.c", applicable=True)
    _pump()
    assert strip.isVisible()
    assert pill.geometry().bottom() < strip.mapTo(win.stage, QPoint(0, 0)).y()
    pill.hide()


def test_more_holds_every_other_view_and_the_scenes(bar) -> None:
    chosen, scenes = [], []
    bar.view_chosen.connect(chosen.append)
    bar.scene_requested.connect(scenes.append)
    for key in PROJECTOR_SOURCES:
        (bar.views[key].click if key in bar.views else bar.view_actions[key].trigger)()
    assert chosen == list(PROJECTOR_SOURCES)
    for scene in BUILT_IN_SCENES:
        bar.scene_actions[scene.id].trigger()
    assert scenes == [s.id for s in BUILT_IN_SCENES]


def test_live_is_said_only_while_a_projector_shows_it(bar) -> None:
    bar.apply(mode=SLIDES, seen="Slides", view="slides", scene=None, live=True, output="HDMI-1")
    assert bar.lbl_live.text() == "Live" and "HDMI-1" in bar.lbl_live.toolTip()
    bar.apply(mode=SLIDES, seen="No projector", view="", scene=None, live=False, output="")
    assert bar.lbl_live.text() == "No projector" and bar.lbl_live.objectName() != "showLive"


def test_end_show_asks_in_the_bar_and_nothing_expires(bar) -> None:
    ended = []
    bar.end_show_requested.connect(lambda: ended.append(1))
    bar.btn_end.click()
    assert bar.asking_end and bar.btn_keep.isVisible() and not ended
    bar.btn_keep.click()
    assert not bar.asking_end and not ended and bar.btn_end.isVisible()
    bar.btn_end.click()
    bar.btn_end_confirm.click()
    assert ended == [1] and not bar.asking_end


@pytest.mark.parametrize("width", [1334, 1240, 1000, 880, 780])
@pytest.mark.parametrize("code_only", [False, True])
def test_every_control_fits_at_every_width(bar, width, code_only) -> None:
    bar.set_time("1:12:40")
    bar.set_run_visible(code_only)
    bar.apply(mode=CODE, seen="Slides + Whiteboard", view="slides_whiteboard", scene=None, live=True, output="HDMI-1",
              code=True)
    bar.window().resize(width + 32, 60)
    bar.setGeometry(16, 4, width, 48)
    _pump()
    shown = [w for w in bar.controls.findChildren(QWidget) if w.isVisible()]
    assert bar.btn_end in shown
    for w in shown:
        at = w.mapTo(bar, QPoint(0, 0)).x()
        assert at >= 0 and at + w.width() <= width, w
        assert w.width() >= w.minimumSizeHint().width(), (w, getattr(w, "text", str)())
    for key in PROJECTOR_SOURCES:  # whatever has no button at this width is in More
        assert (key in bar.views and bar.views[key].isVisible()) or bar.view_actions[key].isVisible(), key
    for mode in (SLIDES, APP, CODE):
        assert bar.my_screen[mode].isVisible() or bar.mode_actions[mode].isVisible()


# -- 4.2 Presenter View ------------------------------------------------------------------

def test_next_runs_the_cue_when_this_slide_has_one(show) -> None:
    win, coord = show
    view = coord.view
    ran, went = [], []
    view.apply_cue_requested.connect(lambda: ran.append(1))
    view.next_requested.connect(lambda: went.append(1))
    view.apply_state(win.controller.presentation.view_state(), "", cue_text="run main.c")
    assert view.next.lbl_what.text() == "Run main.c"
    view.next.click()
    assert ran == [1] and not went
    view.apply_state(win.controller.presentation.view_state(), "", cue_text=None)
    assert "Run" not in view.next.lbl_what.text()
    view.next.click()
    assert ran == [1] and went == [1]


def test_the_strip_mixes_slides_and_cues(show) -> None:
    win, coord = show
    win.controller.cues.add(Cue(id="c1", slide=1, kind=CueKind.BOTTOM_TAB, tab="terminal"))
    coord._on_state(win.controller.presentation.view_state())
    _pump()
    entries = coord.view.strip.entries()
    assert entries[:2] == [("slide", 1), ("cue", "c1")] and ("slide", 2) in entries
    jumped = []
    coord.view.jump_requested.connect(jumped.append)
    coord.view.strip.slide_clicked.emit(2)
    assert jumped == [2]


def test_the_first_line_of_the_notes_is_the_large_one(show) -> None:
    _win, coord = show
    view = coord.view
    view._show_notes("Ask: how many passes?\n\nGive them 30 seconds.")
    doc = view.notes.document()
    first, last = doc.firstBlock(), doc.lastBlock()
    size = lambda b: b.begin().fragment().charFormat().font().pixelSize()  # noqa: E731
    assert first.text().startswith("Ask") and last.text().startswith("Give")
    assert size(first) > size(last)


def test_every_290_control_is_still_there(show) -> None:
    _win, coord = show
    v = coord.view
    for b in (v.btn_prev, v.btn_next, v.btn_spot, v.btn_annot, v.btn_undo_ink, v.btn_clear_ink, v.btn_poll, v.btn_predict,
              v.btn_quiz, v.btn_student_code, v.btn_phone_remote, v.btn_share, v.btn_timer_pause, v.btn_timer_reset,
              v.btn_set_target, v.btn_notes_smaller, v.btn_notes_larger, v.show_bar.btn_end, v.next):
        assert b.isVisible() and b.accessibleName(), b.objectName() or b
        assert b.toolTip(), b.accessibleName()
