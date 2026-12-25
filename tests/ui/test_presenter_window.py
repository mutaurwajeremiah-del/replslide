"""P1-2: presenter window opens only on dual displays (fake screens), syncs, falls back."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from application.presenter_view import PacingLevel, ScreenInfo
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.view_states import PresentationViewState, TimerState
from ui.presenter_window import PresenterCoordinator

LAPTOP = ScreenInfo("laptop", True, (0, 0, 1366, 768))
PROJ = ScreenInfo("proj", False, (1366, 0, 1280, 720))


@pytest.fixture()
def sample(tmp_path: Path):
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg", data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache", log_dir=tmp_path / "logs",
    )
    boot = create_application(["--safe"], paths=paths)
    win = boot.window
    win.show()
    win.home_view.btn_sample.click()
    QApplication.processEvents()
    try:
        yield boot, win
    finally:
        win._confirm_unsaved_before_close = lambda: True
        win.stage_mode_window.close()
        win.close()
        boot.uninstall_crash_hook()


def _coordinator(win, screens: list[ScreenInfo], stage: str | None) -> PresenterCoordinator:
    win.presenter.view.close()
    state = {"screens": screens, "stage": stage}
    coord = PresenterCoordinator(win, screens=lambda: state["screens"], stage_screen=lambda: state["stage"])
    coord._fake = state  # type: ignore[attr-defined]
    return coord


def test_single_display_never_opens_presenter(sample) -> None:
    _boot, win = sample
    coord = _coordinator(win, [LAPTOP], "laptop")
    win.stage_mode_window.enter_on_geometry(QRect(0, 0, 800, 600))
    QApplication.processEvents()
    assert not coord.view.isVisible()


def test_dual_display_opens_on_laptop_and_unplug_falls_back(sample) -> None:
    boot, win = sample
    coord = _coordinator(win, [LAPTOP, PROJ], "proj")
    win.stage_mode_window.enter_on_geometry(QRect(1366, 0, 1280, 720))
    QApplication.processEvents()
    assert coord.view.isVisible()
    assert coord.view.geometry().center().x() < 1366  # on the laptop, not the projector
    assert coord.view.lbl_position.accessibleName().startswith("Slide 1 of")

    boot.controller.presentation.goto_slide(2)
    QApplication.processEvents()
    assert coord.view.lbl_position.accessibleName().startswith("Slide 2 of")
    assert coord.view.next.caption.text().startswith("Build 1 of"), "the slide's own steps come before the next slide"

    # Buttons drive the show. Next follows PowerPoint: reveal each build on the slide first,
    # then move to the next slide (slide 2 of the sample deck has bullet builds).
    pres = boot.controller.presentation
    seen = []
    for _ in range(10):
        before = (pres.view_state().slide_index, pres.view_state().step_index or 0)
        coord.view.btn_next.click()
        QApplication.processEvents()
        after = (pres.view_state().slide_index, pres.view_state().step_index or 0)
        assert after > before  # every click moves forward
        seen.append(after)
        if after[0] == 3:
            break
    assert pres.view_state().slide_index == 3
    assert all(s == 2 for s, _ in seen[:-1])  # builds were revealed before leaving slide 2
    coord.view.btn_prev.click()
    QApplication.processEvents()
    assert boot.controller.presentation.view_state().slide_index == 2

    # Projector unplugged mid-show (v2.1): the Presenter View stays with a banner; the
    # projector window closes rather than covering the laptop.
    coord._fake["screens"] = [LAPTOP]
    coord._fake["stage"] = "laptop"
    win.display_manager.screens_changed.emit()
    QApplication.processEvents()
    assert coord.view.isVisible() and coord.view.banner.isVisible()
    assert not win.stage_mode_window.isVisible()

    # Plugged back in: the projector reopens; leaving Stage Mode always closes it.
    coord._fake.update(screens=[LAPTOP, PROJ], stage="proj")
    coord.refresh_placement()
    QApplication.processEvents()
    assert coord.view.isVisible() and win.stage_mode_window.isVisible()
    win.stage_mode_window.close()
    QApplication.processEvents()
    assert not coord.view.isVisible()


def test_pacing_bar_levels_and_notes(sample) -> None:
    _boot, win = sample
    view = win.presenter.view
    st = PresentationViewState(deck_name="d", slide_index=2, slide_count=4,
                               timer=TimerState(elapsed_s=46 * 60, target_s=50 * 60))
    view.apply_state(st, "## Slide 2\nMention the **base case**.")
    assert view.pacing_level is PacingLevel.AMBER
    assert view.lbl_remaining.text() == "04:00 left"
    assert "base case" in view.notes.toPlainText()
    view.apply_state(PresentationViewState(deck_name="d", slide_index=2, slide_count=4,
                                           timer=TimerState(elapsed_s=51 * 60, target_s=50 * 60)), "")
    assert view.pacing_level is PacingLevel.RED
    assert view.lbl_remaining.text().startswith("Over by")


def test_projector_pill_moves_to_the_presenter_view_on_dual_displays(sample) -> None:
    """The audience never sees the control pill while the lecturer has their own screen."""
    _boot, win = sample
    smw = win.stage_mode_window
    coord = _coordinator(win, [LAPTOP, PROJ], "proj")
    smw.enter_on_geometry(QRect(1366, 0, 1280, 720))
    QApplication.processEvents()
    assert coord.view.isVisible()
    assert smw.controls_elsewhere and not smw.pill.isVisible()

    # Moving the mouse over the projector must not bring the pill back.
    smw._wake_controls()
    QApplication.processEvents()
    assert not smw.pill.isVisible()

    # Live PowerPoint hosts the pill in a topmost window: that stays hidden as well.
    smw.set_live_mode(True)
    QApplication.processEvents()
    assert not smw.pill.isVisible() and not smw._pill_host.isVisible()
    smw.set_live_mode(False)

    # The pill's own controls are on the Presenter View.
    coord.view.btn_annot.click()
    QApplication.processEvents()
    assert smw.overlay.armed and coord.view.btn_annot.isChecked()
    coord.view.btn_annot.click()
    QApplication.processEvents()
    assert not smw.overlay.armed and not coord.view.btn_annot.isChecked()
    shown = [k for k, b in coord.view.show_bar.views.items() if b.isChecked()]
    assert shown == [smw.projector_layout.source], "the bar says what the projector shows"

    # Projector unplugged, then "Show on laptop": the pill comes back on the only screen.
    coord._fake["screens"] = [LAPTOP]
    coord._fake["stage"] = "laptop"
    win.display_manager.screens_changed.emit()
    QApplication.processEvents()
    coord.view.btn_show_on_laptop.click()
    QApplication.processEvents()
    assert not coord.view.isVisible() and smw.isVisible()
    assert not smw.controls_elsewhere and smw.pill.isVisible()

    # Back to two screens, then End show (asks first, v2.1) closes the projector.
    coord._fake.update(screens=[LAPTOP, PROJ], stage="proj")
    coord.refresh_placement()
    QApplication.processEvents()
    assert smw.controls_elsewhere and not smw.pill.isVisible()
    coord.view.show_bar.btn_end.click()
    QApplication.processEvents()
    assert coord.view.asking_end and smw.isVisible()
    coord.view.show_bar.btn_end_confirm.click()
    QApplication.processEvents()
    assert not smw.isVisible() and not coord.view.isVisible()
    assert not smw.controls_elsewhere


def test_control_menu_switches_what_the_laptop_controls(sample) -> None:
    """Whole app / Code only hide the Presenter View; the projector keeps its picture and no pill."""
    _boot, win = sample
    smw = win.stage_mode_window
    coord = _coordinator(win, [LAPTOP, PROJ], "proj")
    win.presenter = coord  # the app's Ctrl+Alt+V and status button talk to this coordinator
    smw.enter_on_geometry(QRect(1366, 0, 1280, 720))
    QApplication.processEvents()
    assert coord.view.isVisible() and coord.view.show_bar.my_screen["slides"].isChecked()
    layout_before = smw.projector_layout

    coord.view.show_bar.my_screen["app"].click()
    QApplication.processEvents()
    assert coord.mode == "app" and not coord.view.isVisible()
    assert smw.isVisible() and smw.projector_layout == layout_before
    assert smw.controls_elsewhere and not smw.pill.isVisible(), "the room still sees no control bar"
    assert win.show_bar.isVisible()

    win.show_bar.my_screen["code"].click()
    QApplication.processEvents()
    assert coord.mode == "code" and win.code_focus.active and not coord.view.isVisible()

    # A screen change keeps the chosen mode instead of popping the Presenter View back up.
    win.display_manager.screens_changed.emit()
    QApplication.processEvents()
    assert not coord.view.isVisible() and smw.controls_elsewhere

    win.execute_command("view.presenter_view")  # Ctrl+Alt+V
    QApplication.processEvents()
    assert coord.mode == "slides" and coord.view.isVisible() and not win.show_bar.isVisible()

    coord.view.show_bar.my_screen["app"].click()
    QApplication.processEvents()
    assert not win.code_focus.active, "Whole app leaves Code Focus"
    smw.close()
    QApplication.processEvents()
    assert coord.mode == "slides" and not win.show_bar.isVisible()
    assert coord.view.show_bar.my_screen["slides"].isChecked()
