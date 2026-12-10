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


def is_hwnd_valid(hwnd: Optional[int]) -> bool:
    """Return True if hwnd still names a window, visible or not.

    An embedded slide show is hidden whenever its host pane is hidden; it is still alive."""
    if sys.platform != "win32" or not hwnd or hwnd <= 0:
        return False
    try:
        return bool(ctypes.windll.user32.IsWindow(wintypes.HWND(int(hwnd))))
    except Exception:
        return False


_GWL_STYLE = -16
_GWL_EXSTYLE = -20
_WS_CHILD = 0x40000000
_WS_POPUP = 0x80000000
_WS_CAPTION = 0x00C00000
_WS_THICKFRAME = 0x00040000
_WS_VSCROLL = 0x00200000
_WS_HSCROLL = 0x00100000
_WS_SYSMENU = 0x00080000
_WS_MINIMIZEBOX = 0x00020000
_WS_MAXIMIZEBOX = 0x00010000
_WS_EX_APPWINDOW = 0x00040000
_WS_EX_TOPMOST = 0x00000008
_WS_EX_WINDOWEDGE = 0x00000100
_WS_EX_CLIENTEDGE = 0x00000200
_SWP_FRAMECHANGED = 0x0020
_CHROME_STYLES = (
    _WS_CAPTION | _WS_THICKFRAME | _WS_VSCROLL | _WS_HSCROLL | _WS_SYSMENU
    | _WS_MINIMIZEBOX | _WS_MAXIMIZEBOX | _WS_POPUP
)


def _user32_longptr():
    user32 = ctypes.windll.user32
    get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
    set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
    get_long.restype = ctypes.c_ssize_t
    get_long.argtypes = [wintypes.HWND, ctypes.c_int]
    set_long.restype = ctypes.c_ssize_t
    set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetParent.restype = wintypes.HWND
    user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    user32.GetParent.argtypes = [wintypes.HWND]
    return user32, get_long, set_long


def embedded_style(style: int) -> int:
    """Window style for a slide show living inside a ReplSlide pane: a plain child, no chrome."""
    return (int(style) & ~_CHROME_STYLES & 0xFFFFFFFF) | _WS_CHILD


def embed_child_window(
    hwnd: int,
    parent_hwnd: int,
    x: int,
    y: int,
    width: int,
    height: int,
    *,
    accept_input: bool = False,
) -> bool:
    """Put PowerPoint's slide-show window inside ``parent_hwnd`` as a borderless child.

    A child window moves, hides and clips with its host widget, so the slide show stays in
    its box: it can no longer drift, float over other apps or fall behind ReplSlide. With
    ``accept_input`` False it is disabled, so clicks and keys stay with ReplSlide (which
    drives the show over COM) instead of PowerPoint taking focus. Coordinates are physical
    pixels relative to the parent's client area.
    """
    if sys.platform != "win32" or hwnd <= 0 or parent_hwnd <= 0:
        return False
    try:
        user32, get_long, set_long = _user32_longptr()
        h = wintypes.HWND(int(hwnd))
        if not user32.IsWindow(h):
            return False
        parent = wintypes.HWND(int(parent_hwnd))
        current_parent = user32.GetParent(h) or 0
        if int(current_parent or 0) != int(parent_hwnd):
            style = int(get_long(h, _GWL_STYLE))
            set_long(h, _GWL_STYLE, embedded_style(style))
            ex = int(get_long(h, _GWL_EXSTYLE))
            set_long(h, _GWL_EXSTYLE, ex & ~(_WS_EX_APPWINDOW | _WS_EX_TOPMOST | _WS_EX_WINDOWEDGE | _WS_EX_CLIENTEDGE))
            user32.SetParent(h, parent)
        user32.EnableWindow(h, bool(accept_input))
        ok = user32.SetWindowPos(
            h,
            wintypes.HWND(0),
            int(x),
            int(y),
            max(1, int(width)),
            max(1, int(height)),
            _SWP_NOACTIVATE | _SWP_NOZORDER | _SWP_SHOWWINDOW | _SWP_FRAMECHANGED,
        )
        return bool(ok)
    except Exception as exc:
        logger.debug("Embedding HWND %s failed: %s", hwnd, exc)
        return False


def child_window_rect(hwnd: int, parent_hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    """(x, y, width, height) of ``hwnd`` in ``parent_hwnd``'s client pixels, or None when it is
    not (or no longer) a visible child of that parent."""
    if sys.platform != "win32" or hwnd <= 0 or parent_hwnd <= 0:
        return None
    try:
        user32, _get, _set = _user32_longptr()
        h = wintypes.HWND(int(hwnd))
        if not user32.IsWindow(h) or int(user32.GetParent(h) or 0) != int(parent_hwnd):
            return None
        if not user32.IsWindowVisible(h):
            return None
        r = wintypes.RECT()
        if not user32.GetWindowRect(h, ctypes.byref(r)):
            return None
        pts = (wintypes.POINT * 2)(wintypes.POINT(r.left, r.top), wintypes.POINT(r.right, r.bottom))
        user32.MapWindowPoints(wintypes.HWND(0), wintypes.HWND(int(parent_hwnd)), pts, 2)
        return (int(pts[0].x), int(pts[0].y), int(pts[1].x - pts[0].x), int(pts[1].y - pts[0].y))
    except Exception as exc:
        logger.debug("Reading embedded HWND %s failed: %s", hwnd, exc)
        return None


def child_window_matches(hwnd: int, parent_hwnd: int, x: int, y: int, width: int, height: int) -> bool:
    """True when ``hwnd`` is still a child of ``parent_hwnd`` at exactly (x, y, width, height).

    PowerPoint can re-apply its remembered window position after it has been embedded, so a
    repeated embed request is only skipped when the window really is where it was put."""
    if sys.platform != "win32" or hwnd <= 0 or parent_hwnd <= 0:
        return False
    try:
        user32, _get, _set = _user32_longptr()
        h = wintypes.HWND(int(hwnd))
        if not user32.IsWindow(h) or int(user32.GetParent(h) or 0) != int(parent_hwnd):
            return False
        r = wintypes.RECT()
        if not user32.GetWindowRect(h, ctypes.byref(r)):
            return False
        pts = (wintypes.POINT * 2)(wintypes.POINT(r.left, r.top), wintypes.POINT(r.right, r.bottom))
        user32.MapWindowPoints(wintypes.HWND(0), wintypes.HWND(int(parent_hwnd)), pts, 2)
        return (
            int(pts[0].x) == int(x)
            and int(pts[0].y) == int(y)
            and int(pts[1].x - pts[0].x) == max(1, int(width))
            and int(pts[1].y - pts[0].y) == max(1, int(height))
            and bool(user32.IsWindowVisible(h))
        )
    except Exception as exc:
        logger.debug("Checking embedded HWND %s failed: %s", hwnd, exc)
        return False


def release_child_window(hwnd: int) -> bool:
    """Give an embedded slide show back to the desktop, hidden and off screen.

    Called before the host widget's native window goes away (app exit), because destroying
    a parent destroys its children: PowerPoint must never lose its window that way."""
    if sys.platform != "win32" or hwnd <= 0:
        return False
    try:
        user32, get_long, set_long = _user32_longptr()
        h = wintypes.HWND(int(hwnd))
        if not user32.IsWindow(h):
            return False
        user32.ShowWindow(h, 0)  # SW_HIDE
        style = int(get_long(h, _GWL_STYLE))
        set_long(h, _GWL_STYLE, (style & ~_WS_CHILD & 0xFFFFFFFF) | _WS_POPUP)
        user32.SetParent(h, wintypes.HWND(0))
        user32.EnableWindow(h, True)
        user32.SetWindowPos(h, wintypes.HWND(0), -32000, -32000, 640, 360,
                            _SWP_NOACTIVATE | _SWP_NOZORDER | _SWP_FRAMECHANGED)
        return True
    except Exception as exc:
        logger.debug("Releasing HWND %s failed: %s", hwnd, exc)
        return False


def capture_window_image(hwnd: int) -> Optional[Tuple[int, int, bytes]]:
    """Return (width, height, BGRA bytes) of a window's client area via PrintWindow.

    PW_RENDERFULLCONTENT captures DirectX/composited content (PowerPoint's show), and works
    while other windows cover it. Used to mirror exactly what is on the Stage to phones."""
    if sys.platform != "win32" or hwnd <= 0:
        return None
    try:
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        h = wintypes.HWND(int(hwnd))
        if not user32.IsWindow(h):
            return None
        rc = wintypes.RECT()
        if not user32.GetClientRect(h, ctypes.byref(rc)):
            return None
        w, ht = int(rc.right - rc.left), int(rc.bottom - rc.top)
        if w <= 1 or ht <= 1:
            return None
        hdc_win = user32.GetDC(h)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_win)
        hbmp = gdi32.CreateCompatibleBitmap(hdc_win, w, ht)
        old = gdi32.SelectObject(hdc_mem, hbmp)
        try:
            # PW_CLIENTONLY | PW_RENDERFULLCONTENT
            ok = user32.PrintWindow(h, hdc_mem, 0x1 | 0x2)
            if not ok:
                return None

            class BITMAPINFOHEADER(ctypes.Structure):
                _fields_ = [
                    ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                    ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                    ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
                ]

            bmi = BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.biWidth = w
            bmi.biHeight = -ht  # top-down rows
            bmi.biPlanes = 1
            bmi.biBitCount = 32
            buf = ctypes.create_string_buffer(w * ht * 4)
            rows = gdi32.GetDIBits(hdc_mem, hbmp, 0, ht, buf, ctypes.byref(bmi), 0)
            if rows != ht:
                return None
            return (w, ht, buf.raw)
        finally:
            gdi32.SelectObject(hdc_mem, old)
            gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(h, hdc_win)
    except Exception as exc:
        logger.debug("PrintWindow capture failed for HWND %s: %s", hwnd, exc)
        return None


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
