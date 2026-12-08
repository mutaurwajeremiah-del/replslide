"""Workspace layout presets (P2-15): one click sets the Workbench's share of the width."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class LayoutPreset:
    id: str
    label: str
    workbench_share: float  # fraction of the Workbench + Stage width given to the Workbench
    hint: str


LAYOUT_PRESETS: tuple[LayoutPreset, ...] = (
    LayoutPreset("presentation_focus", "Presentation Focus", 0.44, "Slides a little larger than code"),
    LayoutPreset("balanced", "Balanced", 0.50, "Code and slides 50/50"),
    LayoutPreset("slide_heavy", "Slide Heavy", 0.36, "Big slides, narrow code"),
    LayoutPreset("live_coding", "Live Coding", 0.62, "Wide code, slides to the side"),
    LayoutPreset("chalk_talk", "Chalk Talk", 0.54, "Room for the whiteboard"),
)
PRESETS_BY_ID = {p.id: p for p in LAYOUT_PRESETS}


def preset(preset_id: str) -> Optional[LayoutPreset]:
    return PRESETS_BY_ID.get(preset_id)


def split_sizes(total: int, share: float, *, min_pane: int = 240) -> tuple[int, int]:
    """Workbench/Stage pixel widths for a share, keeping both panes usable."""
    total = max(0, int(total))
    if total <= 2 * min_pane:
        half = total // 2
        return half, total - half
    left = int(round(total * min(1.0, max(0.0, share))))
    left = min(max(left, min_pane), total - min_pane)
    return left, total - left


def matching_preset(left: int, right: int, *, tolerance: float = 0.01) -> Optional[str]:
    """The preset whose share the current split matches, if any (for the checked menu item)."""
    total = left + right
    if total <= 0:
        return None
    share = left / total
    for p in LAYOUT_PRESETS:
        if abs(share - p.workbench_share) <= tolerance:
            return p.id
    return None
