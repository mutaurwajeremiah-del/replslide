"""The painted background behind the windows, and the title bar colour."""
from __future__ import annotations

import logging

import ctypes
import sys
from typing import Mapping, Optional

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QMainWindow, QWidget

# The dark theme of design_tokens.json, for painting before a theme is known (a test keeps them equal).
_FALLBACK_RGB: dict[str, tuple[int, int, int]] = {
    "chrome-bg": (23, 24, 26),
    "bg": (31, 32, 35),
    "surface": (38, 39, 43),
    "surface-sunken": (23, 24, 26),
    "surface-elevated": (50, 52, 57),
    "border": (59, 61, 65),
    "text": (242, 240, 233),
    "text-muted": (176, 176, 172),
    "accent": (107, 152, 255),
    "accent-hover": (131, 168, 255),
    "live": (127, 214, 164),
    "stage-letterbox": (16, 17, 19),
    "ed-bg": (26, 27, 30),
    "ed-control": (201, 166, 255),
    "ed-preproc": (201, 166, 255),
    "ed-keyword": (143, 180, 255),
    "ed-string": (169, 213, 138),
    "ed-function": (138, 220, 230),
    "ed-number": (242, 184, 102),
    "ed-text": (242, 240, 233),
    "ed-line-number": (138, 140, 144),
    "on-accent": (27, 28, 31),
    "surface-hover": (53, 55, 59),
    "surface-active": (61, 63, 68),
    "control": (43, 44, 48),
    "border-strong": (138, 140, 144),
    "text-disabled": (138, 140, 144),
    "accent-subtle": (55, 57, 61),
    "accent-tint": (49, 57, 77),
    "attention": (242, 184, 102),
    "success": (127, 214, 164),
    "warning": (242, 184, 102),
    "error": (255, 122, 107),
}


def fallback_colors() -> dict[str, str]:
    """Return token-shaped fallback colours built from RGB tuples (no hex literals)."""
    return {k: QColor(r, g, b).name() for k, (r, g, b) in _FALLBACK_RGB.items()}


def _qcolor(colors: Mapping[str, str], key: str, fallback: Optional[QColor] = None) -> QColor:
    raw = colors.get(key, "")
    if raw:
        c = QColor(raw)
        if c.isValid():
            return c
    if fallback is not None:
        return QColor(fallback)
    r, g, b = _FALLBACK_RGB.get(key, _FALLBACK_RGB["text-muted"])
    return QColor(r, g, b)


def is_dark_colors(colors: Mapping[str, str]) -> bool:
    """Return True when the active colour tokens represent a dark surface."""
    bg = _qcolor(colors, "bg")
    return bg.lightnessF() < 0.5


_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_USE_IMMERSIVE_DARK_MODE_OLD = 19
_DWMWA_CAPTION_COLOR = 35


def _dwm_set(hwnd: int, attribute: int, value: int) -> int:
    """DwmSetWindowAttribute with a 4-byte value; returns the HRESULT (0 = done)."""
    val = ctypes.c_int(value)
    return int(ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(val), ctypes.sizeof(val)))


def titlebar_accent_colorref() -> Optional[int]:
    """The Windows accent colour (0x00BBGGRR) when "Show accent colour on title and window
    borders" is on, else None."""
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as key:
            if int(winreg.QueryValueEx(key, "ColorPrevalence")[0]) != 1:
                return None
            return int(winreg.QueryValueEx(key, "AccentColor")[0]) & 0xFFFFFF
    except (OSError, ValueError):
        return None


def apply_windows_titlebar_theme(widget: QWidget, is_dark: bool) -> None:
    """Ask Windows DWM to tint the native window titlebar to match dark/light mode.

    With "accent colour on title bars" on, a dark title bar drew the Minimise and Maximise
    glyphs black on black (2.0.3 hardware check): the caption then takes the accent colour,
    as Windows' own windows do, and all three buttons show.

    Windows drops a caption colour set before a window's first show, and again when a
    window that started minimised is restored (2.0.3 live check), so a small filter sets it
    again whenever the window is shown, restored or activated."""
    if sys.platform != "win32":
        return
    keeper = getattr(widget, "_titlebar_keeper", None)
    if keeper is None:
        keeper = _TitlebarKeeper(widget, is_dark)
        widget.installEventFilter(keeper)
        widget._titlebar_keeper = keeper
    keeper.is_dark = is_dark
    _apply_titlebar_now(widget, is_dark)
    try:
        from PySide6.QtCore import QTimer

        QTimer.singleShot(0, widget, lambda: _apply_titlebar_now(widget, keeper.is_dark))
    except Exception as exc:  # cosmetic only
        logging.getLogger(__name__).debug("Title bar re-theme not scheduled: %s", exc)


class _TitlebarKeeper(QObject):
    _EVENTS = (QEvent.Type.Show, QEvent.Type.WindowStateChange, QEvent.Type.WindowActivate)

    def __init__(self, widget: QWidget, is_dark: bool) -> None:
        super().__init__(widget)
        self.is_dark = is_dark

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt API
        if event.type() in self._EVENTS and isinstance(obj, QWidget) and obj.isWindow():
            from PySide6.QtCore import QTimer

            # After Qt has handled the event, so the native window is in its new state.
            QTimer.singleShot(0, obj, lambda: _apply_titlebar_now(obj, self.is_dark))
        return False


def caption_colorref(colour: str) -> int:
    """"#RRGGBB" as Windows writes it: 0x00BBGGRR."""
    c = QColor(colour)
    return c.blue() << 16 | c.green() << 8 | c.red()


def _window_caption(widget: QWidget) -> Optional[int]:
    """The title bar runs into the window below it (v2.9.1)."""
    from ui import chrome

    colour = chrome.current_colors().get("chrome-bg" if isinstance(widget, QMainWindow) else "bg")
    return caption_colorref(colour) if colour else None


def _apply_titlebar_now(widget: QWidget, is_dark: bool) -> None:
    try:
        if widget.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen):
            return
        hwnd = int(widget.winId())
        if not hwnd:
            return
        flag = 1 if is_dark else 0
        if _dwm_set(hwnd, _DWMWA_USE_IMMERSIVE_DARK_MODE, flag) != 0:
            _dwm_set(hwnd, _DWMWA_USE_IMMERSIVE_DARK_MODE_OLD, flag)
        accent = titlebar_accent_colorref()
        colour = accent if accent is not None else _window_caption(widget)
        if colour is not None:
            _dwm_set(hwnd, _DWMWA_CAPTION_COLOR, colour)
    except Exception as exc:  # cosmetic only: an unthemed title bar is harmless
        logging.getLogger(__name__).debug("Title bar theming skipped: %s", exc)


def paint_studio_backdrop(
    painter: QPainter,
    rect: QRectF,
    colors: Mapping[str, str],
    *,
    is_dark: bool,
    variant: str = "home",
) -> None:
    """Paint an atmospheric layered studio backdrop with aurora gradients and subtle dot grid."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    base = _qcolor(
        colors,
        "surface-sunken" if variant == "onboarding" else "bg",
        QColor(13, 15, 20) if is_dark else QColor(244, 246, 250),
    )
    accent = _qcolor(colors, "accent")
    live = _qcolor(colors, "live")
    control = _qcolor(colors, "ed-control")
    border = _qcolor(colors, "border")

    painter.fillRect(rect, base)

    w = max(1.0, rect.width())
    h = max(1.0, rect.height())

    if variant == "onboarding":
        g1 = QRadialGradient(QPointF(rect.left() + w * 0.85, rect.top() + h * 0.14), max(w, h) * 0.95)
        c1 = QColor(accent)
        c1.setAlpha(64 if is_dark else 36)
        c1_mid = QColor(accent)
        c1_mid.setAlpha(20 if is_dark else 10)
        g1.setColorAt(0.0, c1)
        g1.setColorAt(0.45, c1_mid)
        g1.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(rect, g1)

        g2 = QRadialGradient(QPointF(rect.left() + w * 0.15, rect.top() + h * 0.86), max(w, h) * 0.85)
        c2 = QColor(live)
        c2.setAlpha(38 if is_dark else 20)
        g2.setColorAt(0.0, c2)
        g2.setColorAt(0.55, QColor(live.red(), live.green(), live.blue(), 10 if is_dark else 6))
        g2.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(rect, g2)

        g3 = QRadialGradient(QPointF(rect.left() + w * 0.25, rect.top() + h * 0.12), max(w, h) * 0.65)
        c3 = QColor(control)
        c3.setAlpha(30 if is_dark else 14)
        g3.setColorAt(0.0, c3)
        g3.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(rect, g3)
    else:
        g1 = QRadialGradient(QPointF(rect.left() + w * 0.52, rect.top() + h * 0.08), max(w, h) * 0.72)
        c1 = QColor(accent)
        c1.setAlpha(48 if is_dark else 26)
        g1.setColorAt(0.0, c1)
        g1.setColorAt(0.45, QColor(accent.red(), accent.green(), accent.blue(), 16 if is_dark else 8))
        g1.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(rect, g1)

        g2 = QRadialGradient(QPointF(rect.left() + w * 0.88, rect.top() + h * 0.35), max(w, h) * 0.55)
        c2 = QColor(live)
        c2.setAlpha(24 if is_dark else 14)
        g2.setColorAt(0.0, c2)
        g2.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(rect, g2)

        g3 = QRadialGradient(QPointF(rect.left() + w * 0.14, rect.top() + h * 0.26), max(w, h) * 0.5)
        c3 = QColor(control)
        c3.setAlpha(20 if is_dark else 12)
        g3.setColorAt(0.0, c3)
        g3.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(rect, g3)

    step = 24.0
    cx = rect.left() + w * 0.5
    cy = rect.top() + h * (0.38 if variant == "onboarding" else 0.28)
    max_dist = max(1.0, (w * w + h * h) ** 0.5 * 0.58)
    dot_base = QColor(255, 255, 255) if is_dark else QColor(30, 41, 59)
    painter.setPen(Qt.PenStyle.NoPen)
    y = rect.top() + 12.0
    while y < rect.bottom() - 8.0:
        x = rect.left() + 12.0
        while x < rect.right() - 8.0:
            dist = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
            falloff = max(0.0, 1.0 - (dist / max_dist))
            alpha = int((22 if is_dark else 16) * (falloff ** 1.4))
            if alpha >= 3:
                dot_base.setAlpha(alpha)
                painter.setBrush(dot_base)
                painter.drawEllipse(QPointF(x, y), 1.05, 1.05)
            x += step
        y += step

    top_line = QLinearGradient(rect.topLeft(), rect.topRight())
    spec = QColor(255, 255, 255, 26 if is_dark else 160)
    top_line.setColorAt(0.0, QColor(0, 0, 0, 0))
    top_line.setColorAt(0.5, spec)
    top_line.setColorAt(1.0, QColor(0, 0, 0, 0))
    painter.setPen(QPen(top_line, 1.0))
    painter.drawLine(QPointF(rect.left(), rect.top() + 0.5), QPointF(rect.right(), rect.top() + 0.5))

    if variant == "onboarding":
        edge = QColor(border)
        edge.setAlpha(150)
        painter.setPen(QPen(edge, 1.0))
        painter.drawLine(QPointF(rect.right() - 0.5, rect.top()), QPointF(rect.right() - 0.5, rect.bottom()))

    painter.restore()
