"""Coming to the front without setting off the taskbar.

Windows lets only the program in front hand the front to another window. Anyone else who asks gets
a flashing taskbar button instead, and a flashing button brings an auto-hidden taskbar up on every
screen, over the slides the room is looking at (v2.9.0 live round). So don't ask then.
"""
from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes
from typing import Optional

from PySide6.QtWidgets import QWidget

# PowerPoint's own show windows: a show ReplSlide starts may take the front for a moment.
_SHOW_CLASSES = frozenset({"screenClass", "PPTFrameClass", "mdiClass"})


def _front_window() -> Optional[tuple[int, str]]:
    """(process id, window class) of the window in front; None when there is none or off Windows."""
    if sys.platform != "win32":
        return None
    try:
        user32 = ctypes.WinDLL("user32")  # own copy: argtypes set here reach nobody else
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        name = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, name, len(name))
        return int(pid.value), name.value
    except Exception:
        return None


def may_come_forward() -> bool:
    """False while the teacher is working in another program."""
    front = _front_window()
    return front is None or front[0] == os.getpid() or front[1] in _SHOW_CLASSES


def come_forward(window: QWidget) -> None:
    """``activateWindow`` for moments the app chooses itself, such as a show starting."""
    if may_come_forward():
        window.activateWindow()
