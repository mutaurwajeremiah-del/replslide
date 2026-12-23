"""Name each display by its connector ("HDMI-1"), as lecturers see it on the cable.

Windows reports a connector kind per display (DISPLAYCONFIG_VIDEO_OUTPUT_TECHNOLOGY); the UI
reads it (``ui.display_outputs``) and this module turns it into names. Never "Primary": that
word usually means the laptop (Build File 2.1 item 15). Qt-free.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Sequence

INTERNAL = 0x80000000

# DISPLAYCONFIG_OUTPUT_TECHNOLOGY values -> connector family.
_FAMILY = {
    0: "VGA",  # HD15
    4: "DVI",
    5: "HDMI",
    10: "DisplayPort",  # external
    12: "UDI",
    15: "Wireless",  # Miracast
    18: "USB-C",  # DisplayPort over a USB tunnel
}
_BUILT_IN = {6, 11, 13, INTERNAL}  # LVDS, embedded DisplayPort / UDI, internal


@dataclass(frozen=True)
class OutputInfo:
    device: str  # Qt's QScreen.name() on Windows: the GDI name, e.g. \\.\DISPLAY2
    technology: int  # DISPLAYCONFIG_VIDEO_OUTPUT_TECHNOLOGY, -1 when unknown
    friendly: str = ""  # the monitor's own name, e.g. "EPSON PJ" or "spacedesk"


def _screen_number(device: str, fallback: int) -> int:
    m = re.search(r"(\d+)\s*$", device or "")
    return int(m.group(1)) if m else fallback


def name_outputs(outputs: Sequence[OutputInfo]) -> dict[str, str]:
    """``{device: name}``: "HDMI-1", "HDMI-2", "DisplayPort-1", "Built-in display"; an
    indirect or unknown display (Spacedesk, DisplayLink) by its own name, else "Screen N"."""
    counts: dict[str, int] = {}
    names: dict[str, str] = {}
    for i, out in enumerate(sorted(outputs, key=lambda o: _screen_number(o.device, 0)), start=1):
        tech = out.technology & 0xFFFFFFFF  # signed or unsigned read: -1 (other) = 0xFFFFFFFF
        if tech in _BUILT_IN:
            names[out.device] = "Built-in display"
            continue
        family = _FAMILY.get(tech)
        if family:
            counts[family] = counts.get(family, 0) + 1
            names[out.device] = f"{family}-{counts[family]}"
            continue
        names[out.device] = out.friendly.strip() or f"Screen {_screen_number(out.device, i)}"
    return names


def plain_name(device: str) -> str:
    """A Windows device path (``\\\\.\\DISPLAY4``) in words ("Screen 4"); a real name is kept."""
    return f"Screen {_screen_number(device, 2)}" if device.startswith("\\\\") else device


def output_name(names: dict[str, str], device: str, fallback: str = "") -> str:
    """The name for one Qt screen, or a neutral fallback; never "Primary"."""
    found: Optional[str] = names.get(device)
    if found:
        return found
    if fallback and "primary" not in fallback.lower():
        return fallback
    return f"Screen {_screen_number(device, 2)}"
