from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Mapping, Optional

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter
from PySide6.QtWidgets import QVBoxLayout, QWidget

from contracts.enums import TargetPane
from contracts.ports import Clock, Scheduler
from ui.overlays.annotation_overlay import AnnotationOverlay

_GWL_EXSTYLE = -20
_WS_EX_LAYERED = 0x00080000
_WS_EX_TRANSPARENT = 0x00000020
_WS_EX_NOACTIVATE = 0x08000000
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_SWP_FRAMECHANGED = 0x0020


def _apply_win32_click_through(hwnd: int, click_through: bool) -> bool:
    """Toggle WS_EX_TRANSPARENT on a Win32 HWND without recreating the window."""
    if sys.platform != "win32" or hwnd <= 0:
        return False
    try:
        user32 = ctypes.windll.user32
        get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        current = int(get_long(wintypes.HWND(hwnd), _GWL_EXSTYLE))
        desired = current | _WS_EX_LAYERED | _WS_EX_NOACTIVATE
        if click_through:
            desired |= _WS_EX_TRANSPARENT
        else:
            desired &= ~_WS_EX_TRANSPARENT
        if desired != current:
            set_long(wintypes.HWND(hwnd), _GWL_EXSTYLE, desired)
            user32.SetWindowPos(
                wintypes.HWND(hwnd),
                wintypes.HWND(0),
                0,
                0,
                0,
                0,
                _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE | _SWP_FRAMECHANGED,
            )
        return True
    except Exception:
        return False


_HWND_TOPMOST = -1


def raise_topmost(hwnd: int) -> bool:
    """Lift a window above other topmost windows (e.g. PowerPoint's slideshow) without
    activating it. No-op (False) off Windows. Used for the F11 pill and ink overlay (P1-6)."""
    if sys.platform != "win32" or hwnd <= 0:
        return False
    try:
        user32 = ctypes.windll.user32
        return bool(
            user32.SetWindowPos(
                wintypes.HWND(hwnd),
                wintypes.HWND(_HWND_TOPMOST),
                0,
                0,
                0,
                0,
                _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE,
            )
        )
    except Exception:
        return False


_HWND_NOTOPMOST = -2


def set_window_topmost(hwnd: int, on: bool) -> bool:
    """Put a foreign window (the windowed PowerPoint show) in or out of the topmost band
    without activating it: in while it sits on the full-screen projector, out otherwise."""
    if sys.platform != "win32" or hwnd <= 0:
        return False
    try:
        user32 = ctypes.windll.user32
        return bool(
            user32.SetWindowPos(
                wintypes.HWND(hwnd),
                wintypes.HWND(_HWND_TOPMOST if on else _HWND_NOTOPMOST),
                0,
                0,
                0,
                0,
                _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE,
            )
        )
    except Exception:
        return False


_GWLP_HWNDPARENT = -8


def set_window_owner(hwnd: int, owner: int) -> bool:
    """Make ``owner`` the native owner of a top-level window, or nobody (0).

    Windows hides owned windows when their owner is minimised. Qt's setTransientParent is no
    help here: a window that has been closed and shown again is owned once more."""
    if sys.platform != "win32" or hwnd <= 0:
        return False
    try:
        user32 = ctypes.windll.user32
        if not user32.IsWindow(wintypes.HWND(hwnd)):
            return False
        set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        # Declared as in infrastructure/powerpoint/aligned_window.py: the function is shared.
        set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        set_long.restype = ctypes.c_ssize_t
        set_long(wintypes.HWND(hwnd), _GWLP_HWNDPARENT, int(owner))
        return True
    except Exception:
        return False


def _query_external_hwnd_client_rect(hwnd: int) -> Optional[tuple[int, int, int, int]]:
    """Return physical screen (x, y, w, h) of an external Win32 window client area, or None."""
    if sys.platform != "win32" or hwnd <= 0:
        return None
    try:
        user32 = ctypes.windll.user32
        h = wintypes.HWND(hwnd)
        if not user32.IsWindow(h) or not user32.IsWindowVisible(h) or user32.IsIconic(h):
            return None
        crect = wintypes.RECT()
        if not user32.GetClientRect(h, ctypes.byref(crect)):
            return None
        pt = wintypes.POINT(0, 0)
        if not user32.ClientToScreen(h, ctypes.byref(pt)):
            return None
        w = int(crect.right - crect.left)
        h_px = int(crect.bottom - crect.top)
        if w <= 0 or h_px <= 0:
            return None
        return (int(pt.x), int(pt.y), w, h_px)
    except Exception:
        return None


def _screen_for_physical_rect(px_rect: tuple[int, int, int, int]):
    """The screen that holds most of a rectangle given in physical pixels. QScreen geometry is
    logical, so asking screenAt() with a physical point picked the wrong screen at 200 %
    scaling (HPB-021). Qt 6 keeps a screen's origin native and scales only its size."""
    px, py, pw, ph = px_rect
    best, best_area = None, 0
    for scr in QGuiApplication.screens():
        dpr_s = max(1.0, float(scr.devicePixelRatio()))
        sg = scr.geometry()
        w = min(px + pw, sg.x() + round(sg.width() * dpr_s)) - max(px, sg.x())
        h = min(py + ph, sg.y() + round(sg.height() * dpr_s)) - max(py, sg.y())
        if w > 0 and h > 0 and w * h > best_area:
            best, best_area = scr, w * h
    return best


def _physical_to_logical_rect(px_rect: tuple[int, int, int, int]) -> QRect:
    """Convert physical Win32 screen coordinates into Qt logical geometry across mixed-DPI displays."""
    px, py, pw, ph = px_rect
    cx, cy = px + pw // 2, py + ph // 2
    best_screen = None
    best_nat_origin: Optional[tuple[int, int]] = None

    if sys.platform == "win32":
        try:
            user32 = ctypes.windll.user32

            class _MONITORINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD),
                ]

            hmon = user32.MonitorFromPoint(wintypes.POINT(cx, cy), 2)  # MONITOR_DEFAULTTONEAREST = 2
            mi = _MONITORINFO()
            mi.cbSize = ctypes.sizeof(_MONITORINFO)
            if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                mon_left, mon_top = int(mi.rcMonitor.left), int(mi.rcMonitor.top)
                mon_w = max(1, int(mi.rcMonitor.right - mi.rcMonitor.left))
                mon_h = max(1, int(mi.rcMonitor.bottom - mi.rcMonitor.top))
                # Match the monitor by its native size first; the logical origin of a screen on
                # a mixed-DPI desktop need not equal (or scale to) its native origin (HPB-021).
                sized = []
                for scr in QGuiApplication.screens():
                    dpr_s = max(1.0, float(scr.devicePixelRatio()))
                    sg = scr.geometry()
                    if abs(round(sg.width() * dpr_s) - mon_w) <= 4 and abs(round(sg.height() * dpr_s) - mon_h) <= 4:
                        sized.append(scr)
                if sized:
                    def _origin_gap(scr) -> int:
                        dpr_s = max(1.0, float(scr.devicePixelRatio()))
                        sg = scr.geometry()
                        return min(abs(sg.x() - mon_left) + abs(sg.y() - mon_top),
                                   abs(round(sg.x() * dpr_s) - mon_left) + abs(round(sg.y() * dpr_s) - mon_top))
                    best_screen = min(sized, key=_origin_gap)
                    best_nat_origin = (mon_left, mon_top)
        except Exception:
            best_screen = None

    screen = best_screen or _screen_for_physical_rect(px_rect) or QGuiApplication.primaryScreen()
    if screen is None:
        return QRect(px, py, pw, ph)
    dpr = max(1.0, float(screen.devicePixelRatio()))
    s_geom = screen.geometry()
    if best_nat_origin is not None:
        lx = s_geom.x() + round((px - best_nat_origin[0]) / dpr)
        ly = s_geom.y() + round((py - best_nat_origin[1]) / dpr)
    else:
        # Qt 6 keeps each screen's top-left at its native (physical) position and
        # scales only the size, so the logical origin doubles as the native one.
        # (QScreen has no public handle() in PySide6.)
        lx = s_geom.x() + round((px - s_geom.x()) / dpr)
        ly = s_geom.y() + round((py - s_geom.y()) / dpr)
    return QRect(lx, ly, max(1, round(pw / dpr)), max(1, round(ph / dpr)))


class StageOverlayWindow(QWidget):
    """Frameless top-level transparent overlay tracking an external slideshow HWND or Stage widget."""

    target_lost = Signal()
    raised_topmost = Signal()

    def __init__(
        self,
        clock: Clock,
        scheduler: Scheduler,
        colors: Mapping[str, str],
        owner: Optional[QWidget] = None,
    ) -> None:
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(owner, flags)
        self.setObjectName("stageOverlayWindow")
        self.setAccessibleName("Stage annotation overlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._overlay = AnnotationOverlay(TargetPane.STAGE, clock, scheduler, colors, self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._overlay)

        self._target_hwnd: int = 0
        self._target_widget: Optional[QWidget] = None
        # Set while a child (P3-26 temporary slide) must stay on screen without ink or Spotlight.
        self.hold_visible = False
        self._last_click_through: Optional[bool] = None

        self._track_timer = QTimer(self)
        self._track_timer.setInterval(32)
        self._track_timer.timeout.connect(self.sync_geometry_and_styles)

        self._overlay.armed_changed.connect(lambda _on: self.sync_win32_click_through())
        self._overlay.spotlight_changed.connect(lambda _st: self.sync_win32_click_through())

    @property
    def overlay(self) -> AnnotationOverlay:
        """Return the inner AnnotationOverlay rendering marks and Spotlight."""
        return self._overlay

    @property
    def is_click_through(self) -> bool:
        """Return True when top-level window passes clicks through to PowerPoint."""
        return self._overlay.is_click_through()

    def attach_hwnd(self, hwnd: int) -> None:
        """Track an external Win32 slideshow HWND."""
        self._target_hwnd = max(0, int(hwnd))
        self._target_widget = None
        if self._target_hwnd > 0:
            self.sync_geometry_and_styles()
            self._track_timer.start()
        else:
            self._track_timer.stop()
            self.hide()

    def attach_widget(self, widget: Optional[QWidget]) -> None:
        """Track a Qt widget's global screen rectangle."""
        self._target_widget = widget
        self._target_hwnd = 0
        if widget is not None:
            self.sync_geometry_and_styles()
            self._track_timer.start()
        else:
            self._track_timer.stop()
            self.hide()

    def detach(self) -> None:
        """Stop tracking any target and hide the overlay window."""
        self._target_hwnd = 0
        self._target_widget = None
        self._track_timer.stop()
        self.hide()

    def closeEvent(self, event) -> None:
        self._track_timer.stop()
        self._overlay.close()
        super().closeEvent(event)

    def paintEvent(self, event) -> None:
        # Windows hit-tests a see-through window per pixel: where alpha is 0 the mouse goes to
        # the window below. An armed overlay with nothing drawn yet was all alpha 0, so every
        # pen stroke went to PowerPoint instead (live click run 2026-12-10). Alpha 1/255 is
        # invisible on the slide and on the projector but makes the whole overlay catch the pen.
        if not self._overlay.is_click_through():
            painter = QPainter(self)
            painter.fillRect(self.rect(), QColor(0, 0, 0, 1))
            painter.end()

    def sync_win32_click_through(self) -> None:
        """Update Qt attribute and Win32 extended style without recreating HWND."""
        ct = self._overlay.is_click_through()
        if self.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents) != ct:
            self.update()  # repaint the input-catching fill (paintEvent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, ct)
        if self.isVisible():
            hwnd = int(self.winId())
            if self._last_click_through != ct:
                _apply_win32_click_through(hwnd, ct)
                self._last_click_through = ct

    def sync_geometry_and_styles(self) -> None:
        """Align top-level overlay geometry with tracked HWND or widget."""
        need_visible = (
            self.hold_visible
            or self._overlay.mark_count() > 0
            or self._overlay._armed
            or self._overlay.spotlight_machine.active
            or self._overlay.spotlight_machine.should_render()
        )
        if self._target_hwnd > 0:
            px_rect = _query_external_hwnd_client_rect(self._target_hwnd)
            if px_rect is None:
                if self.isVisible():
                    self.hide()
                    self.target_lost.emit()
                return
            logical = _physical_to_logical_rect(px_rect)
            if self.geometry() != logical:
                self.setGeometry(logical)
            if need_visible and not self.isVisible():
                self.show()
                self._last_click_through = None
            elif not need_visible and self.isVisible():
                self.hide()
            if self.isVisible():
                # PowerPoint's slideshow window is itself topmost; re-assert our z-order (P1-6).
                raise_topmost(int(self.winId()))
                # Windows that must stay above this overlay (the F11 pill host) re-assert after us.
                self.raised_topmost.emit()
            self.sync_win32_click_through()
            return

        if self._target_widget is not None:
            w = self._target_widget
            if not w.isVisible() or w.window().isMinimized():
                if self.isVisible():
                    self.hide()
                return
            top_left = w.mapToGlobal(QPoint(0, 0))
            logical = QRect(top_left.x(), top_left.y(), max(1, w.width()), max(1, w.height()))
            if self.geometry() != logical:
                self.setGeometry(logical)
            if need_visible and not self.isVisible():
                self.show()
                self._last_click_through = None
                # Windows that must stay above this overlay (the F11 pill host) re-assert after us.
                self.raised_topmost.emit()
            elif not need_visible and self.isVisible():
                self.hide()
            self.sync_win32_click_through()
