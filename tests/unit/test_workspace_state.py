from __future__ import annotations

import pytest

from domain.project import BottomPanelState, FilesState, UiState
from domain.workspace_state import MAX_SPLIT, MIN_SPLIT, sanitize_files, sanitize_ui


def test_ratio_clamp_and_nan() -> None:
    """Out-of-range ratios clamp to [MIN_SPLIT, MAX_SPLIT], and NaN/inf reset to 0.5 without mutating input."""
    low = UiState(split_ratio=0.02)
    assert sanitize_ui(low).split_ratio == pytest.approx(MIN_SPLIT)
    assert low.split_ratio == 0.02

    high = UiState(split_ratio=0.99)
    assert sanitize_ui(high).split_ratio == pytest.approx(MAX_SPLIT)

    nan_ui = UiState(split_ratio=float("nan"))
    assert sanitize_ui(nan_ui).split_ratio == pytest.approx(0.5)

    inf_ui = UiState(split_ratio=float("inf"))
    assert sanitize_ui(inf_ui).split_ratio == pytest.approx(0.5)


def test_min_pane_widths_respected() -> None:
    """When window_width is provided, workbench >= 360px and stage >= 400px are enforced, or 0.5 if impossible."""
    # 1000px window: min ratio = 360/1000 = 0.36, max ratio = 1 - 400/1000 = 0.60
    ui_too_left = UiState(split_ratio=0.20)
    res_left = sanitize_ui(ui_too_left, window_width=1000)
    assert res_left.split_ratio == pytest.approx(0.36)

    ui_too_right = UiState(split_ratio=0.80)
    res_right = sanitize_ui(ui_too_right, window_width=1000)
    assert res_right.split_ratio == pytest.approx(0.60)

    # Window too narrow for 360 + 400 = 760 -> falls back to 0.5
    ui_narrow = UiState(split_ratio=0.35)
    res_narrow = sanitize_ui(ui_narrow, window_width=600)
    assert res_narrow.split_ratio == pytest.approx(0.5)


def test_invalid_mode_and_bottom_panel_height() -> None:
    """Invalid left_mode falls back to 'code' and bottom panel height is clamped to [120, 0.8 * window_height]."""
    orig = UiState(
        left_mode="invalid_mode",
        bottom_panel=BottomPanelState(open=True, height=50, tab="terminal"),
    )
    cleaned = sanitize_ui(orig, window_height=500)
    assert cleaned.left_mode == "code"
    assert cleaned.bottom_panel.height == 120
    assert orig.left_mode == "invalid_mode"
    assert orig.bottom_panel.height == 50

    tall = UiState(bottom_panel=BottomPanelState(open=True, height=900, tab="terminal"))
    cleaned_tall = sanitize_ui(tall, window_height=600)
    assert cleaned_tall.bottom_panel.height == 480


def test_files_missing_paths_dropped_active_fixed() -> None:
    """sanitize_files drops non-existent files, preserves active if open, or picks first open / None."""
    orig = FilesState(
        open=["src/a.c", "src/missing.c", "src/b.c"],
        active="src/missing.c",
    )
    res = sanitize_files(orig, existing={"src/a.c", "src/b.c"})
    assert res.open == ["src/a.c", "src/b.c"]
    assert res.active == "src/a.c"
    assert orig.open == ["src/a.c", "src/missing.c", "src/b.c"]

    # Active still valid -> kept
    orig2 = FilesState(open=["src/a.c", "src/b.c"], active="src/b.c")
    res2 = sanitize_files(orig2, existing={"src/a.c", "src/b.c"})
    assert res2.active == "src/b.c"

    # All files missing -> active is None
    orig3 = FilesState(open=["src/gone.c"], active="src/gone.c")
    res3 = sanitize_files(orig3, existing=set())
    assert res3.open == []
    assert res3.active is None
