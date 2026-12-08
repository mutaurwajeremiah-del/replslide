from __future__ import annotations

# NOTE: Bottom panel height is clamped to >= 120 when window_height is omitted or when 0.8 * window_height < 120.
import copy
import math
from typing import Collection, Optional

from domain.project import BottomPanelState, FilesState, UiState

MIN_SPLIT: float = 0.15
MAX_SPLIT: float = 0.85

_MIN_WORKBENCH_PX: int = 360
_MIN_STAGE_PX: int = 400
_MIN_BOTTOM_PANEL_PX: int = 120
_COLLAPSED_BOTTOM_PANEL_PX: int = 28
_VALID_LEFT_MODES: frozenset[str] = frozenset({"code", "notes", "board", "image"})


def sanitize_ui(
    ui: UiState,
    *,
    window_width: Optional[int] = None,
    window_height: Optional[int] = None,
) -> UiState:
    """Return a defensively sanitized copy of UiState respecting pane minimums and bounds."""
    mode = ui.left_mode if ui.left_mode in _VALID_LEFT_MODES else "code"

    raw_ratio = ui.split_ratio
    if (
        not isinstance(raw_ratio, (int, float))
        or isinstance(raw_ratio, bool)
        or not math.isfinite(float(raw_ratio))
    ):
        ratio = 0.5
    else:
        ratio = float(raw_ratio)

    ratio = max(MIN_SPLIT, min(MAX_SPLIT, ratio))

    if window_width is not None:
        if window_width < (_MIN_WORKBENCH_PX + _MIN_STAGE_PX) or window_width <= 0:
            ratio = 0.5
        else:
            min_r = max(MIN_SPLIT, _MIN_WORKBENCH_PX / window_width)
            max_r = min(MAX_SPLIT, 1.0 - (_MIN_STAGE_PX / window_width))
            if min_r > max_r:
                ratio = 0.5
            else:
                ratio = max(min_r, min(max_r, ratio))

    bp = ui.bottom_panel
    raw_height = bp.height if isinstance(bp.height, int) and not isinstance(bp.height, bool) else 240
    height = max(_MIN_BOTTOM_PANEL_PX, raw_height)
    if window_height is not None and window_height > 0:
        max_h = max(_MIN_BOTTOM_PANEL_PX, int(0.8 * window_height))
        height = min(height, max_h)

    bp_open = bp.open if isinstance(bp.open, bool) else True
    bp_tab = bp.tab if isinstance(bp.tab, str) and bp.tab else "terminal"

    new_bp = BottomPanelState(
        open=bp_open,
        height=height,
        tab=bp_tab,
        extra=copy.deepcopy(bp.extra),
    )

    last_slide = (
        ui.last_slide
        if isinstance(ui.last_slide, int) and not isinstance(ui.last_slide, bool) and ui.last_slide >= 1
        else None
    )

    return UiState(
        left_mode=mode,
        split_ratio=ratio,
        bottom_panel=new_bp,
        last_slide=last_slide,
        extra=copy.deepcopy(ui.extra),
    )


def sanitize_files(files: FilesState, existing: Collection[str]) -> FilesState:
    """Return a copy of FilesState with missing paths dropped and active file reconciled."""
    existing_set = set(existing)
    seen: set[str] = set()
    valid_open: list[str] = []
    if isinstance(files.open, list):
        for path in files.open:
            if isinstance(path, str) and path in existing_set and path not in seen:
                seen.add(path)
                valid_open.append(path)

    if files.active in seen:
        active: Optional[str] = files.active
    elif valid_open:
        active = valid_open[0]
    else:
        active = None

    return FilesState(
        open=valid_open,
        active=active,
        extra=copy.deepcopy(files.extra),
    )
