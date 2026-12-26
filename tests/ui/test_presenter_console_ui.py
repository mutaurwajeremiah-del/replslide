"""v2.1 Presenter console (Build File 3.1.1-3.1.9) on fake screens.

Offscreen Qt has one real screen, so the projector screen is faked the same way as
test_presenter_window.py: the coordinator is told there are two screens and where Stage is.
"""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel

from application.cue_service import CueOffer
from application.presenter_view import ScreenInfo
from application.projector_layout import PROJECTOR_SOURCES
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.commands import COMMAND_BY_ID
from contracts.enums import BlankKind
from domain.cues import Cue, CueKind
from ui.labels import presenter as L
from ui.presenter_window import PresenterCoordinator

LAPTOP = ScreenInfo("laptop", True, (0, 0, 1366, 768))
PROJ = ScreenInfo("proj", False, (1366, 0, 1280, 720))
NAMES = {"proj": "HDMI-1", "laptop": "Built-in display"}


@pytest.fixture()
def show(tmp_path: Path):
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg", data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache", log_dir=tmp_path / "logs",
    )
    boot = create_application(["--safe"], paths=paths)
    win = boot.window
    win.show()
    win.home_view.btn_sample.click()
    QApplication.processEvents()
    boot.controller.presentation.start_show(from_current=True)
    QApplication.processEvents()
    win.presenter.view.close()
    state = {"screens": [LAPTOP, PROJ], "stage": "proj"}
    coord = PresenterCoordinator(
        win, screens=lambda: state["screens"], stage_screen=lambda: state["stage"],
        output_names=lambda: dict(NAMES),
    )
    coord._fake = state  # type: ignore[attr-defined]
    win.presenter = coord
    win.stage_mode_window.enter_on_geometry(QRect(1366, 0, 1280, 720))
    QApplication.processEvents()
    try:
        yield boot, win, coord
    finally:
        win._confirm_unsaved_before_close = lambda: True  # a test typed code: no modal on close
        coord.view.close()
        win.stage_mode_window.close()
        win.close()
        boot.uninstall_crash_hook()


def _pump(n: int = 3) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _texts(widget) -> list[str]:
    out = [w.text() for w in widget.findChildren(QLabel)]
    out += [w.text() for w in widget.findChildren(QAbstractButton)]
    out += [w.toolTip() for w in widget.findChildren(QAbstractButton)]
    return out


def _key(view, key, text: str = "", mods=Qt.KeyboardModifier.NoModifier) -> None:
    view.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, key, mods, text))


# -- A1 "Students see now" ------------------------------------------------------

def test_students_see_now_is_a_live_copy_of_the_projector_for_every_view(show) -> None:
    boot, win, coord = show
    view, pv = coord.view, coord.view.preview
    assert view.isVisible() and pv.refreshing, "grabs only while the preview is on screen"
    assert pv.heading == "Students see now - Projector (HDMI-1)" and pv.heading in pv.accessibleDescription()
    hashes: dict[str, str] = {}
    for key in PROJECTOR_SOURCES:
        win._set_projector_source(key)
        _pump()
        pv.refresh()
        assert pv.last_hash and not pv.showing_fallback, key
        hashes[key] = pv.last_hash
    # Follow me resolves to one of the fixed views; every fixed view looks different.
    fixed = {k: h for k, h in hashes.items() if k != "follow"}
    assert len(set(fixed.values())) == len(fixed), fixed

    # Content changes show up: a slide change on Slides, typing on Code.
    win._set_projector_source("slides")
    _pump()
    pv.refresh()
    before = pv.last_hash
    boot.controller.presentation.goto_slide(3)
    _pump()
    pv.refresh()
    assert pv.last_hash != before
    win._set_projector_source("code")
    _pump()
    pv.refresh()
    before = pv.last_hash
    win.workbench.editor.insertPlainText("\n# students can see this line\n" * 3)
    _pump()
    win.stage_mode_window.mirror.update()
    _pump()
    pv.refresh()
    assert pv.last_hash != before

    view.hide()
    assert not pv.refreshing


def test_preview_grab_is_cheap_at_1080p(show) -> None:
    _boot, win, coord = show
    win.stage_mode_window.enter_on_geometry(QRect(1366, 0, 1920, 1080))
    _pump()
    pv = coord.view.preview
    costs = []
    for _ in range(5):
        pv.refresh()
        costs.append(pv.last_cost_ms)
    costs.sort()
    assert costs[2] < 40.0, costs  # spec budget 8 ms on the real GPU; offscreen is software


def test_live_powerpoint_that_grabs_black_falls_back_to_a_labelled_slide_picture(show) -> None:
    _boot, win, coord = show
    pv = coord.view.preview
    pv._live = lambda: True  # live PowerPoint on the projector
    pv._grab_screen = lambda *_a: None  # ...and the screen grab failed
    pv.refresh()
    assert pv.showing_fallback
    from PySide6.QtGui import QImage
    black = QImage(64, 36, QImage.Format.Format_ARGB32)
    black.fill(0xFF000000)
    pv._grab_screen = lambda *_a: black  # ...or came back black (a native window Qt can't read)
    pv.refresh()
    assert pv.showing_fallback
    assert pv.caption.text() == L.PREVIEW_SLIDE_PICTURE and pv.caption.isVisible()


# -- A2 names and badge -----------------------------------------------------------

def test_students_see_my_screen_and_following_fixed_badge(show) -> None:
    _boot, win, coord = show
    view = coord.view
    win._set_projector_source("slides")
    _pump()
    bar = view.show_bar
    assert bar.views["slides"].isChecked() and bar.btn_more.text() == "More"
    assert bar.my_screen["slides"].isChecked() and bar.my_screen["slides"].text() == "Presenter View"
    win._set_projector_source("follow")
    _pump()
    assert bar.btn_more.text() == "Follow me"
    assert [k for k, b in bar.views.items() if b.isChecked()], "names the concrete view"
    assert bar.lbl_live.text() == "Live" and bar.lbl_live.toolTip() == "Projector: HDMI-1, connected"
    for text in _texts(view) + _texts(win.show_bar) + _texts(win.stage_mode_window):
        for banned in ("Primary", "Shows:", "Control:", "Apply Cue", "Confirm End Show", "CURRENT SLIDE"):
            assert banned not in text, (banned, text)


# -- A3 Back to slides --------------------------------------------------------------

def test_back_to_slides_key_and_button(show) -> None:
    _boot, win, coord = show
    assert COMMAND_BY_ID["projector.show_slides"].shortcut == "Ctrl+Alt+S"
    others = [c.id for c in COMMAND_BY_ID.values() if c.shortcut == "Ctrl+Alt+S"]
    assert others == ["projector.show_slides"]
    win._set_projector_source("code_output")
    _pump()
    assert not win.stage_mode_window.projector_layout.slides
    coord.view.show_bar.views["slides"].click()
    _pump()
    assert win.stage_mode_window.projector_layout.source == "slides"
    assert coord.view.show_bar.btn_more.text() == "More", "fixed, not following"
    win._set_projector_source("whiteboard")
    win.execute_command("projector.show_slides")
    _pump()
    assert win.stage_mode_window.projector_layout.source == "slides"


# -- A4 projector chip, disconnect banner, restore ------------------------------------

def test_unplugged_projector_keeps_the_show_and_comes_back_as_it_was(show) -> None:
    boot, win, coord = show
    view, smw = coord.view, win.stage_mode_window
    boot.controller.presentation.goto_slide(3)
    win._set_projector_source("code_output")
    _pump()

    coord._fake.update(screens=[LAPTOP], stage="laptop")
    win.display_manager.screens_changed.emit()
    _pump()
    assert coord.disconnected
    assert view.isVisible() and view.banner.isVisible()
    assert view.lbl_banner.text() == L.PROJECTOR_DISCONNECTED
    assert view.show_bar.lbl_live.text() == L.NO_PROJECTOR
    assert not smw.isVisible(), "the projector window must not cover the laptop"
    assert boot.controller.presentation.view_state().slide_index == 3

    coord._fake.update(screens=[LAPTOP, PROJ], stage="proj")
    win.display_manager.screens_changed.emit()
    _pump()
    assert not coord.disconnected and not view.banner.isVisible()
    assert smw.isVisible() and smw.projector_layout.source == "code_output"
    assert boot.controller.presentation.view_state().slide_index == 3
    assert view.isVisible() and view.show_bar.lbl_live.text() == "Live"


def test_banner_back_to_slides_and_show_on_laptop(show) -> None:
    _boot, win, coord = show
    view, smw = coord.view, win.stage_mode_window
    win._set_projector_source("whiteboard")
    coord._fake.update(screens=[LAPTOP], stage="laptop")
    win.display_manager.screens_changed.emit()
    _pump()
    view.btn_banner_back_slides.click()
    _pump()
    assert not smw.isVisible(), "Back to slides while lost does not throw the projector on the laptop"
    assert win.controller.settings.get("display.projector_source") == "slides"
    view.btn_show_on_laptop.click()
    _pump()
    assert smw.isVisible() and not coord.disconnected and not view.isVisible()
    assert not smw.controls_elsewhere, "one screen again: the pill is the control"


# -- A5 End show confirm bar -----------------------------------------------------------

def test_end_show_asks_in_a_bar_that_never_expires(show) -> None:
    _boot, win, coord = show
    view, smw = coord.view, win.stage_mode_window
    bar = view.show_bar
    bar.btn_end.click()
    _pump()
    assert view.asking_end and bar.btn_end_confirm.isVisible() and smw.isVisible()
    assert bar.btn_keep.isDefault()
    QApplication.processEvents()
    _key(view, Qt.Key.Key_Escape)
    assert not view.asking_end and smw.isVisible()
    _key(view, Qt.Key.Key_Escape)  # Esc on its own only asks
    assert view.asking_end and smw.isVisible()
    bar.btn_end_confirm.click()
    _pump()
    assert not smw.isVisible()


# -- A6 slide strip + number jump ---------------------------------------------------------

def test_slide_strip_and_typed_number_jump(show) -> None:
    boot, _win, coord = show
    view = coord.view
    pres = boot.controller.presentation
    count = pres.view_state().slide_count
    assert count >= 4
    assert [n for kind, n in view.strip.entries() if kind == "slide"] == list(range(1, count + 1))
    view.strip.slide_clicked.emit(3)
    _pump()
    assert pres.view_state().slide_index == 3
    # the lecturer always sees where they are (PowerPoint: "Slide 3 of 12")
    assert view.lbl_position.text() == f"3 of {count}"
    assert view.lbl_position.accessibleName() == f"Slide 3 of {count}"
    _key(view, Qt.Key.Key_4, "4")
    assert view.lbl_jump.text() == "Go to slide 4"
    assert not view.lbl_position.isVisible(), "the typed number takes the position's place"
    _key(view, Qt.Key.Key_Return)
    _pump()
    assert pres.view_state().slide_index == 4 and not view.lbl_jump.isVisible()
    assert view.lbl_position.isVisible() and view.lbl_position.text() == f"4 of {count}"
    _key(view, Qt.Key.Key_9, "9")
    _key(view, Qt.Key.Key_9, "9")
    _key(view, Qt.Key.Key_Return)
    _pump()
    assert pres.view_state().slide_index == 4, "99 is no slide: nothing moves"


# -- A7 notes splitter and timer ------------------------------------------------------------

def test_notes_split_and_text_size_are_remembered_and_timer_reads_three_ways(show) -> None:
    boot, win, coord = show
    view = coord.view
    sizes = view.splitter.sizes()
    view.splitter.moveSplitter(sizes[0] - 120, 1)
    _pump()
    saved = win.controller.settings.get("presenter.splitter_state")
    assert saved
    view.btn_notes_larger.click()
    assert win.controller.settings.get("presenter.notes_font_px") == 18
    again = PresenterCoordinator(win, screens=lambda: [LAPTOP, PROJ], stage_screen=lambda: "proj",
                                 output_names=lambda: dict(NAMES))
    assert again.view.notes.font().pixelSize() == 18
    assert bytes(again.view.splitter.saveState().toBase64()).decode() == saved
    again.view.close()

    assert view.lbl_elapsed.text().replace(":", "").isdigit()
    assert not view.lbl_remaining.isVisible() and view.btn_set_target.text() == "Set length", "no target, no schedule"
    win.controller.settings.set("presentation.timer_target_min", 50)
    win._apply_all_settings_and_theme()
    coord._on_state(boot.controller.presentation.view_state())
    assert view.lbl_remaining.text().endswith(" left") and view.btn_set_target.text() == "of 50:00"
    assert view.lbl_elapsed not in view.preview.findChildren(QLabel), "the timer is never inside the preview"


# -- A8 grouped bar, pressed states, ink, Run cue -----------------------------------------------

def test_toggles_look_pressed_and_ink_undo_clear(show) -> None:
    boot, win, coord = show
    view = coord.view
    blank = view.show_bar.views["blank"]
    blank.click()
    _pump()
    assert boot.controller.presentation.view_state().blank is not BlankKind.NONE
    assert blank.isChecked()
    blank.click()
    _pump()
    assert not blank.isChecked()
    view.btn_annot.click()
    _pump()
    assert view.btn_annot.isChecked()
    calls = []
    ov = win._stage_mode_overlay()
    ov.undo_last_mark = lambda: calls.append("undo") or True
    ov.clear_all = lambda: calls.append("clear")
    view.btn_undo_ink.click()
    view.btn_clear_ink.click()
    assert calls == ["undo", "clear"]
    assert view.btn_undo_ink.accessibleName() == "Undo ink" and view.btn_clear_ink.accessibleName() == "Clear ink"
    view.btn_spot.click()
    _pump()
    assert view.btn_spot.isChecked() == bool(ov.spotlight_machine.active)


def test_run_cue_says_what_it_does_and_space_enter_never_fire_it(show, monkeypatch) -> None:
    boot, win, coord = show
    view = coord.view
    cue = Cue(id="c1", slide=2, kind=CueKind.RUN_FILE, file="bubble.c")
    offer = CueOffer(slide=2, step=None, cues=(cue,))
    monkeypatch.setattr(type(boot.controller.cues), "pending", property(lambda _self: offer))
    applied = []
    real = win.execute_command
    monkeypatch.setattr(win, "execute_command", lambda c, *a, **k: applied.append(c) if c == "cue.apply" else real(c, *a, **k))
    coord._on_state(boot.controller.presentation.view_state())
    assert view.next.lbl_what.toolTip() == "Run bubble.c" or view.next.lbl_what.text() == "Run bubble.c"
    assert view.next.focusPolicy() in (Qt.FocusPolicy.NoFocus, Qt.FocusPolicy.TabFocus)
    _key(view, Qt.Key.Key_Return)
    _key(view, Qt.Key.Key_Space, " ")
    assert applied == []
    view.next.click()
    assert applied == ["cue.apply"]


# -- A9 Teaching Scenes, Activities apart ----------------------------------------------------------

def test_scenes_set_both_screens_and_show_pressed(show) -> None:
    _boot, win, coord = show
    view = coord.view
    scenes = view.show_bar.scene_actions
    assert [a.text().split(":")[0] for a in scenes.values()] == ["Explain", "Show code", "Run it", "Board"]
    assert [b.text().replace("&&", "&") for b in view.activity_buttons.values()] == ["Poll", "Pause and predict"]
    assert not any(view.show_bar.isAncestorOf(b) for b in view.activity_buttons.values())

    scenes["run_it"].trigger()
    _pump()
    assert win.stage_mode_window.projector_layout.source == "code_output"
    assert coord.mode == "app" and not view.isVisible()
    coord.set_mode("slides")
    _pump()
    scenes["explain"].trigger()
    _pump()
    assert win.stage_mode_window.projector_layout.source == "slides" and coord.mode == "slides"
    assert scenes["explain"].isChecked()
    assert not scenes["run_it"].isChecked()
    win._set_projector_source("code")
    _pump()
    assert not any(a.isChecked() for a in scenes.values()), "no scene matches: none ticked"
