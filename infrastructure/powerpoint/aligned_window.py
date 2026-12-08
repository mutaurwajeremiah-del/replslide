from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes
from typing import Collection, Optional, Tuple

logger = logging.getLogger(__name__)

_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_SWP_SHOWWINDOW = 0x0040
_PPT_SHOW_CLASSES = frozenset({"screenClass", "PPTFrameClass", "mdiClass"})


def compute_letterbox_rect(
    stage_rect: Tuple[int, int, int, int],
    aspect_ratio: float = 16.0 / 9.0,
) -> Tuple[int, int, int, int]:
    """Fit a slide aspect ratio inside stage_rect (x, y, w, h) with centered letterbox bars."""
    sx, sy, sw, sh = stage_rect
    if sw <= 0 or sh <= 0 or aspect_ratio <= 0.0:
        return (sx, sy, max(1, sw), max(1, sh))
    target_w = sw
    target_h = int(round(sw / aspect_ratio))
    if target_h > sh:
        target_h = sh
        target_w = int(round(sh * aspect_ratio))
    target_w = max(1, min(sw, target_w))
    target_h = max(1, min(sh, target_h))
    ox = sx + (sw - target_w) // 2
    oy = sy + (sh - target_h) // 2
    return (ox, oy, target_w, target_h)


def enumerate_visible_windows() -> list[tuple[int, str, str, int]]:
    """Return list of (hwnd, class_name, title, pid) for visible Win32 top-level windows."""
    if sys.platform != "win32":
        return []
    found: list[tuple[int, str, str, int]] = []
    try:
        user32 = ctypes.windll.user32

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def _enum_cb(hwnd: int, _lparam: int) -> bool:
            if user32.IsWindowVisible(hwnd):
                cls_buf = ctypes.create_unicode_buffer(256)
                user32.GetClassNameW(hwnd, cls_buf, 256)
                txt_buf = ctypes.create_unicode_buffer(512)
                user32.GetWindowTextW(hwnd, txt_buf, 512)
                pid = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                found.append((int(hwnd), cls_buf.value, txt_buf.value, int(pid.value)))
            return True

        user32.EnumWindows(_enum_cb, 0)
    except Exception as exc:
        logger.debug("EnumWindows failed: %s", exc)
    return found


def snapshot_visible_hwnds() -> set[int]:
    """Return the set of currently visible top-level Win32 window handles."""
    return {item[0] for item in enumerate_visible_windows()}


def find_slideshow_hwnd(
    before_hwnds: Collection[int],
    *,
    deck_name: str = "",
) -> Optional[int]:
    """Locate the newly opened PowerPoint slideshow HWND via Win32 EnumWindows diffing.

    On 64-bit PowerPoint 16.0, SlideShowWindow.HWND is restricted from IDispatch and raises
    DISP_E_MEMBERNOTFOUND (-2147352573); EnumWindows reliably finds the live show window.
    """
    if sys.platform != "win32":
        return None
    prior = set(before_hwnds)
    after = enumerate_visible_windows()
    new_wins = [w for w in after if w[0] not in prior]
    stem = deck_name.rsplit(".", 1)[0].lower() if deck_name else ""

    # Priority 1: newly created screenClass or PPTFrameClass window mentioning Slide Show or deck
    for hwnd, cls_name, title, _pid in new_wins:
        t_low = title.lower()
        if cls_name in _PPT_SHOW_CLASSES and (
            "slide show" in t_low or (stem and stem in t_low)
        ):
            return hwnd

    # Priority 2: any newly created PowerPoint show class window
    for hwnd, cls_name, _title, _pid in new_wins:
        if cls_name in _PPT_SHOW_CLASSES:
            return hwnd

    # Priority 3: existing visible window explicitly titled PowerPoint Slide Show for this deck
    for hwnd, cls_name, title, _pid in after:
        t_low = title.lower()
        if cls_name in _PPT_SHOW_CLASSES and "slide show" in t_low:
            if not stem or stem in t_low:
                return hwnd
    return None


def is_hwnd_alive(hwnd: Optional[int]) -> bool:
    """Return True if hwnd refers to an existing, visible, non-minimized Win32 window."""
    if sys.platform != "win32" or not hwnd or hwnd <= 0:
        return False
    try:
        user32 = ctypes.windll.user32
        h = wintypes.HWND(int(hwnd))
        return bool(
            user32.IsWindow(h) and user32.IsWindowVisible(h) and not user32.IsIconic(h)
        )
    except Exception:
        return False


def place_aligned_window(
    hwnd: int,
    x: int,
    y: int,
    width: int,
    height: int,
    *,
    show: bool = False,
) -> bool:
    """Move and resize an external slideshow HWND in physical pixels without stealing focus."""
    if sys.platform != "win32" or hwnd <= 0:
        return False
    try:
        user32 = ctypes.windll.user32
        flags = _SWP_NOACTIVATE | _SWP_NOZORDER
        if show:
            flags |= _SWP_SHOWWINDOW
        ok = user32.SetWindowPos(
            wintypes.HWND(int(hwnd)),
            wintypes.HWND(0),
            int(x),
            int(y),
            max(1, int(width)),
            max(1, int(height)),
            flags,
        )
        return bool(ok)
    except Exception as exc:
        logger.debug("SetWindowPos failed for HWND %s: %s", hwnd, exc)
        return False


def query_window_rects(
    hwnd: int,
) -> Optional[Tuple[Tuple[int, int, int, int], Tuple[int, int, int, int]]]:
    """Return (outer_rect, client_screen_rect) as physical (x, y, w, h) tuples, or None."""
    if not is_hwnd_alive(hwnd):
        return None
    try:
        user32 = ctypes.windll.user32
        h = wintypes.HWND(int(hwnd))
        wrect = wintypes.RECT()
        crect = wintypes.RECT()
        pt = wintypes.POINT(0, 0)
        if not user32.GetWindowRect(h, ctypes.byref(wrect)):
            return None
        if not user32.GetClientRect(h, ctypes.byref(crect)):
            return None
        if not user32.ClientToScreen(h, ctypes.byref(pt)):
            return None
        outer = (
            int(wrect.left),
            int(wrect.top),
            max(0, int(wrect.right - wrect.left)),
            max(0, int(wrect.bottom - wrect.top)),
        )
        client = (
            int(pt.x),
            int(pt.y),
            max(0, int(crect.right - crect.left)),
            max(0, int(crect.bottom - crect.top)),
        )
        return (outer, client)
    except Exception:
        return None
