"""Slice F (spec 2.8 & 2.9): Stage mini filmstrip, pre-show browsing on all backends, Presenter View."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import BackendMode, SessionState
from contracts.view_states import PresentationViewState, SlideSummary, TimerState


def _flush() -> None:
    for _ in range(4):
        QApplication.processEvents()


@pytest.fixture()
def stage_win(tmp_path: Path):
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg", data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache", log_dir=tmp_path / "logs",
    )
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    w.show()
    w.home_view.btn_sample.click()
    _flush()
    try:
        yield w
    finally:
        w.controller.presentation.end_show()
        w.close()
        boot.uninstall_crash_hook()


def test_stage_has_mini_filmstrip_without_spin_goto_and_renders_preshow_label(stage_win, tmp_path: Path) -> None:
    st_pane = stage_win.stage
    assert not hasattr(st_pane, "spin_goto")
    thumb = tmp_path / "t1.png"
    img = QImage(160, 90, QImage.Format.Format_ARGB32)
    img.fill(QColor(60, 120, 200))
    assert img.save(str(thumb))

    slides = (
        SlideSummary(index=1, title="Intro", thumbnail_path=str(thumb)),
        SlideSummary(index=2, title="Hidden Slide", hidden=True),
        SlideSummary(index=3, title="Sort", thumbnail_path=str(thumb)),
    )
    st = PresentationViewState(
        deck_name="Lecture.pptx",
        backend_mode=BackendMode.COM_LIVE,
        session_state=SessionState.READY,
        slide_index=2,
        slide_count=3,
        slides=slides,
    )
    st_pane.apply_state(st)
    _flush()
    assert st_pane.filmstrip.isVisible() and st_pane.filmstrip.count() == 3
    assert st_pane.lbl_position.text() == "Preview · 2 / 3"
    assert st_pane.btn_prev.isEnabled() and st_pane.btn_next.isEnabled()

    # Paints without error and caches thumbnails (before triggering real controller goto_slide)
    pm = QPixmap(st_pane.filmstrip._canvas.size())
    st_pane.filmstrip._canvas.render(pm)
    assert len(st_pane.filmstrip._canvas._thumb_cache) == 1

    clicked: list[int] = []
    st_pane.goto_slide_requested.connect(clicked.append)
    st_pane.filmstrip._canvas.slide_clicked.emit(3)
    assert clicked == [3]


def test_presenter_view_conditional_pacing_notes_zoom_and_two_click_end(stage_win) -> None:
    view = stage_win.presenter.view
    # Unset target hides pacing bar and shows Set target link; Shows button has normal weight font.
    st_no_target = PresentationViewState(
        deck_name="d.pptx", slide_index=1, slide_count=3,
        timer=TimerState(elapsed_s=75.0, running=True, target_s=None),
    )
    view.apply_state(st_no_target, "# Heading\nNote body")
    assert view.pacing_bar.isHidden() and view.lbl_remaining.isHidden()
    assert not view.btn_set_target.isHidden()
    assert not view.btn_source.font().bold()
    assert view.btn_timer_pause.text() == "Pause"

    # Paused timer flips Pause -> Resume; Set target reveals pacing bar.
    st_target = PresentationViewState(
        deck_name="d.pptx", slide_index=1, slide_count=3,
        timer=TimerState(elapsed_s=120.0, running=False, target_s=600.0),
    )
    view.apply_state(st_target, "# Heading\nNote body")
    assert view.btn_timer_pause.text() == "Resume"
    assert not view.pacing_bar.isHidden() and view.btn_set_target.isHidden()

    # Notes A+ / A- zoom
    before_px = view.notes.font().pixelSize()
    view.btn_notes_larger.click()
    assert view.notes.font().pixelSize() > before_px
    view.btn_notes_smaller.click()
    assert view.notes.font().pixelSize() == before_px

    # v2.1: End show asks in a bar (Keep presenting / End show) that never expires
    ended: list[str] = []
    view.end_show_requested.connect(lambda: ended.append("ended"))
    view.btn_end.click()
    assert ended == [] and view.asking_end
    view.btn_keep.click()
    assert ended == [] and not view.asking_end
    view.btn_end.click()
    view.btn_end_confirm.click()
    assert ended == ["ended"] and not view.asking_end
