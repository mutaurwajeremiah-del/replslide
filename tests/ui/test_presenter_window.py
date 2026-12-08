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
    assert coord.view.current.caption.text().startswith("Slide 1 of")

    boot.controller.presentation.goto_slide(2)
    QApplication.processEvents()
    assert coord.view.current.caption.text().startswith("Slide 2 of")
    assert "Next" in coord.view.next.caption.text()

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

    # Projector unplugged mid-show.
    coord._fake["screens"] = [LAPTOP]
    coord._fake["stage"] = "laptop"
    win.display_manager.screens_changed.emit()
    QApplication.processEvents()
    assert not coord.view.isVisible()

    # Leaving Stage Mode always closes it.
    coord._fake.update(screens=[LAPTOP, PROJ], stage="proj")
    coord.refresh_placement()
    assert coord.view.isVisible()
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
    assert view.lbl_remaining.text() == "Remaining 04:00"
    assert "base case" in view.notes.toPlainText()
    view.apply_state(PresentationViewState(deck_name="d", slide_index=2, slide_count=4,
                                           timer=TimerState(elapsed_s=51 * 60, target_s=50 * 60)), "")
    assert view.pacing_level is PacingLevel.RED
    assert view.lbl_remaining.text().startswith("Over by")
    assert not view.btn_cue.isEnabled()  # Cue Engine (P1-1) not on this branch
