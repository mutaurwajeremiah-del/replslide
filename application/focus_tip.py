"""Focus Assist lecture tip (P4-33): a one-time hint to silence notifications before presenting.
Qt-free. The app never changes Windows settings itself; it only offers to open the page."""
from __future__ import annotations

import re
from typing import Callable, Optional

SETTING = "presentation.focus_tip_shown"
TIP_TEXT = ("Before you present: turn on Do Not Disturb (Focus) so chat and email pop-ups "
            "don't appear on the projector.")


def should_show(get: Callable[[str], object], *, safe_mode: bool = False) -> bool:
    """Once only: false after it has been shown (or in --safe / demo starts)."""
    return not safe_mode and not bool(get(SETTING))


def windows_build(version: str) -> Optional[int]:
    """'10.0.22631' -> 22631 (platform.version() on Windows)."""
    m = re.search(r"\d+\.\d+\.(\d+)", version or "")
    return int(m.group(1)) if m else None


def settings_uri(platform: str, version: str) -> Optional[str]:
    """The Windows Settings page for notifications quietness, or None off Windows.
    Windows 11 22H2+ calls it Focus / Do not disturb; earlier builds Focus assist."""
    if not platform.startswith("win"):
        return None
    build = windows_build(version) or 0
    return "ms-settings:notifications" if build >= 22621 else "ms-settings:quiethours"


def tip_text(platform: str) -> str:
    if platform.startswith("win"):
        return TIP_TEXT
    return "Before you present: turn on Do Not Disturb so notifications don't appear on the projector."
