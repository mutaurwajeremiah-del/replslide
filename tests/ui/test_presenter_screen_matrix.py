"""A10: the Presenter View fits 911x512 (1366x768 at 150 %) and larger, dark and light
(Build File 3.1.11). Nothing clipped, nothing overlapping, nothing outside the window, and the
colour pairs it uses pass contrast in both themes.
"""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QScrollArea, QAbstractButton, QApplication, QLabel, QWidget

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.view_states import PresentationViewState, SlideSummary, TimerState
from theme.tokens import contrast_ratio
from ui import chrome
from ui.presenter_window import COMPACT_BELOW_W

SIZES = [(911, 512), (1280, 720), (1920, 1080)]
THEMES = ["dark", "light"]
# (foreground, background) token pairs the Presenter View draws text with.
PAIRS = [
    ("text", "surface"), ("text-muted", "surface"), ("text-muted", "surface-elevated"),
    ("accent", "accent-subtle"), ("success", "success-bg"), ("error", "error-bg"),
    ("warning", "warning-bg"), ("on-accent", "accent"),
]


@pytest.fixture()
def booted(tmp_path: Path):
    # Per test: conftest destroys hidden top-level windows after every test.
    tmp = tmp_path
    paths = WorkspacePaths(config_dir=tmp / "cfg", data_dir=tmp / "data", cache_dir=tmp / "cache", log_dir=tmp / "logs")
    boot = create_application(["--safe"], paths=paths)
    boot.uninstall_crash_hook()  # a slot error fails the test instead of opening a modal crash box
    win = boot.window
    win.show()
    QApplication.processEvents()
    try:
        yield boot, win
    finally:
        win._confirm_unsaved_before_close = lambda: True
        win.close()


def _worst_case(view) -> None:
    """Everything the window can show at once, with long texts."""
    slides = tuple(SlideSummary(i, f"Slide title number {i}") for i in range(1, 41))
    st = PresentationViewState(deck_name="Sorting_Algorithms_Slides.pptx", slide_index=12, slide_count=40,
                               slides=slides, timer=TimerState(elapsed_s=38 * 60 + 24, target_s=60 * 60))
    view.apply_state(st, "## Slide 12\nAsk: what does the inner loop bound `n - i - 1` skip?",
                     cue_text="run bubble_sort_with_a_really_long_file_name.c")
    view.btn_source.setText("Students see: Slides + Whiteboard")
    view.set_projector_status("HDMI-1", connected=True)
    view.preview.set_heading("HDMI-1")
    view.preview.set_badge("following")
    view.btn_join.show()
    view.set_jump("25")


def _visible_children(root: QWidget, kinds) -> list[QWidget]:
    # PySide6 6.9's findChildren takes one type, not a tuple.
    return [w for w in root.findChildren(QWidget)
            if isinstance(w, kinds) and w.isVisibleTo(root) and w.window() is root.window()]


def _use_theme(win, theme: str) -> None:
    if win.controller.settings.get("appearance.theme") != theme:  # a restyle takes seconds offscreen
        win.controller.settings.set("appearance.theme", theme)
        win._apply_all_settings_and_theme()


def _rect_in(view: QWidget, w: QWidget) -> QRect:
    return QRect(w.mapTo(view, QPoint(0, 0)), w.size())


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("theme", THEMES)
def test_presenter_view_fits(booted, theme: str, size: tuple[int, int]) -> None:
    _boot, win = booted
    _use_theme(win, theme)
    view = win.presenter.view
    _worst_case(view)
    w, h = size
    view.fit_into(QRect(0, 0, w, h))  # what the coordinator does with the laptop's free area
    view.show()
    for _ in range(3):
        QApplication.processEvents()
    assert view.compact == (w < COMPACT_BELOW_W)
    assert view.minimumSizeHint().width() <= w and view.minimumSizeHint().height() <= h, view.minimumSizeHint()
    assert (view.width(), view.height()) == (w, h)
    whole = view.rect()
    bars = [view.top_bar, view.screens_bar, view.modes_bar, view.tools_bar]
    for bar in bars:
        widgets = _visible_children(bar, (QAbstractButton, QLabel))
        for wdg in widgets:
            r = _rect_in(view, wdg)
            assert whole.contains(r), (theme, size, wdg.accessibleName() or wdg.text(), r)
            if isinstance(wdg, QAbstractButton) and wdg.text():
                assert wdg.width() >= wdg.sizeHint().width() - 1, (theme, size, "clipped", wdg.text())
            if isinstance(wdg, QLabel) and wdg.text() and wdg.parent() is bar:
                assert wdg.width() >= wdg.sizeHint().width() - 1, (theme, size, "clipped", wdg.text())
        buttons = [b for b in widgets if isinstance(b, QAbstractButton)]
        for i, a in enumerate(buttons):
            for b in buttons[i + 1:]:
                ra, rb = _rect_in(view, a), _rect_in(view, b)
                assert not ra.intersects(rb), (theme, size, "overlap", a.accessibleName(), b.accessibleName())
        for b in buttons:  # WCAG 2.2 target size: 24 px at least
            assert b.height() >= 24 and b.width() >= 24, (b.accessibleName(), b.size())
    pv = view.preview
    assert pv.image.width() >= 160 and pv.image.height() >= 80, pv.image.size()
    assert pv.lbl_heading.width() >= pv.lbl_heading.sizeHint().width() - 1, "the projector's name is readable"
    assert view.notes.isVisible() and view.notes.height() >= 60
    # The two other states take the same room: banner and the End show question.
    view.set_disconnected(True)
    view.ask_end()
    QApplication.processEvents()
    try:
        _check_states(view, whole, theme, size)
    finally:
        view.set_disconnected(False)
        view.keep_presenting()
    # A11: Pause & Predict running, worst case, in place of Next up; notes stay readable.
    try:
        _check_predict(win, view, whole, theme, size)
    finally:
        view.host_activity(None)
        view.hide()


def _check_predict(win, view, whole: QRect, theme: str, size) -> None:
    from application.pause_predict import PredictViewState

    panel = win.predict_ui.panel
    panel.btn_hands.setChecked(True)
    panel.apply(PredictViewState(
        active=True, question="What does the first pass of bubble sort print for this array?",
        options=("[12, 8, 42, 23, 4, 15, 50]", "[8, 12, 23, 4, 15, 42, 50]", "It crashes", "Nothing"),
        letters=("A", "B", "C", "D"), explanation="The biggest value bubbles to the end first; the rest keep order.",
        phase="vote2", revealed=True, counts=(14, 30, 1, 0), total=45, vote1=(20, 22, 2, 1), vote2=(14, 30, 1, 0),
        shown=(14, 30, 1, 0), phones=True, students=45, matched=1, match_text="Output matches B"))
    view.host_activity(panel)
    for _ in range(3):
        QApplication.processEvents()
    assert view.minimumSizeHint().width() <= whole.width() and view.minimumSizeHint().height() <= whole.height()
    assert (view.width(), view.height()) == (whole.width(), whole.height())
    assert whole.contains(_rect_in(view, panel)) and panel.height() >= 90, (theme, size, panel.size())
    viewport = panel.findChild(QScrollArea).viewport()
    body = panel.findChild(QScrollArea).widget()
    assert body.minimumSizeHint().width() <= viewport.width(), (theme, size, "panel scrolls sideways",
                                                               body.minimumSizeHint().width(), viewport.width())
    assert view.notes.isVisible() and view.notes.height() >= 40, (theme, size, view.notes.height())


def _check_states(view, whole: QRect, theme: str, size) -> None:
    for wdg in _visible_children(view.banner, QAbstractButton) + _visible_children(view.end_bar, QAbstractButton):
        assert whole.contains(_rect_in(view, wdg)), (theme, size, wdg.text())
        assert wdg.width() >= wdg.sizeHint().width() - 1, (theme, size, "clipped", wdg.text())
    assert view.notes.height() >= 40


@pytest.mark.parametrize("theme", THEMES)
def test_presenter_colour_pairs_pass_contrast(booted, theme: str) -> None:
    _boot, win = booted
    _use_theme(win, theme)
    colors = chrome.current_colors()
    for fg, bg in PAIRS:
        ratio = contrast_ratio(colors[fg], colors[bg])
        assert ratio >= 4.5, (theme, fg, bg, round(ratio, 2))
