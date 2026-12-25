"""Pure-PySide6 atmospheric studio graphics, brand emblem, and live preview canvas."""
from __future__ import annotations

import logging

import ctypes
import sys
from pathlib import Path
from typing import Mapping, Optional

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtSvg import QSvgRenderer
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


class BrandEmblemWidget(QWidget):
    """The ReplSlide app mark (R monogram tile from the brand kit), dark or light to match the theme."""

    def __init__(self, size: int = 56, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._size = max(20, int(size))
        self._colors: dict[str, str] = {}
        self.setFixedSize(self._size + 12, self._size + 12)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAccessibleName("ReplSlide")

    def set_colors(self, colors: Mapping[str, str]) -> None:
        self._colors = dict(colors)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        is_dark = is_dark_colors(self._colors) if self._colors else True
        renderer = _brand_renderer("replslide-app-icon.svg" if is_dark else "replslide-app-icon-light.svg")
        if renderer is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        s = float(self._size)
        renderer.render(painter, QRectF((self.width() - s) / 2.0, (self.height() - s) / 2.0, s, s))
        painter.end()


_BRAND_RENDERERS: dict[str, Optional[QSvgRenderer]] = {}


def brand_asset(name: str) -> Path:
    """Path of a brand-kit file in resources/brand (source checkout or frozen build)."""
    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) if base else Path(__file__).resolve().parents[1]
    return root / "resources" / "brand" / name


def _brand_renderer(name: str) -> Optional[QSvgRenderer]:
    if name not in _BRAND_RENDERERS:
        path = brand_asset(name)
        renderer = QSvgRenderer(str(path)) if path.is_file() else None
        _BRAND_RENDERERS[name] = renderer if renderer is not None and renderer.isValid() else None
    return _BRAND_RENDERERS[name]


_LANG_SNIPPETS: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "c": (
        "src/main.c",
        [
            ("#include <stdio.h>", "preproc"),
            ("int main(void) {", "keyword"),
            ("  printf(\"Ready\\n\");", "string"),
            ("  return 0;", "control"),
            ("}", "text"),
        ],
    ),
    "cpp": (
        "src/main.cpp",
        [
            ("#include <iostream>", "preproc"),
            ("int main() {", "keyword"),
            ("  std::cout << \"Hi\";", "function"),
            ("  return 0;", "control"),
            ("}", "text"),
        ],
    ),
    "python": (
        "src/main.py",
        [
            ("def lecture_demo():", "keyword"),
            ("  items = [4, 2, 7]", "number"),
            ("  print(sorted(items))", "function"),
            ("", "text"),
            ("lecture_demo()", "text"),
        ],
    ),
    "": (
        "notes/lecture.md",
        [
            ("# Lecture Notes", "keyword"),
            ("", "text"),
            ("- Live examples", "text"),
            ("- Slide outline", "live"),
            ("- Q&A checkpoints", "text"),
        ],
    ),
}


class ProjectPreviewCanvas(QWidget):
    """Live miniature dual-pane workspace preview inside NewProjectDialog."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._project_name = "Lecture_01"
        self._language = "c"
        self._deck_name = ""
        self._ref_name = ""
        self._storage_mode = "link"
        self._colors: dict[str, str] = {}
        self._is_dark = True
        self.setMinimumHeight(188)
        self.setMaximumHeight(208)

    def update_preview(
        self,
        *,
        project_name: str,
        language: str,
        deck_name: str,
        ref_name: str,
        storage_mode: str,
        colors: Mapping[str, str],
        is_dark: bool,
    ) -> None:
        self._project_name = project_name.strip() or "Untitled_Project"
        self._language = language
        self._deck_name = deck_name
        self._ref_name = ref_name
        self._storage_mode = storage_mode
        self._colors = dict(colors)
        self._is_dark = is_dark
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        colors = self._colors
        dark = self._is_dark
        surface = _qcolor(colors, "surface", QColor(19, 22, 30) if dark else QColor(255, 255, 255))
        elevated = _qcolor(colors, "surface-elevated", QColor(27, 32, 44) if dark else QColor(255, 255, 255))
        sunken = _qcolor(colors, "surface-sunken", QColor(10, 12, 16) if dark else QColor(235, 240, 247))
        ed_bg = _qcolor(colors, "ed-bg", QColor(16, 19, 26) if dark else QColor(255, 255, 255))
        border = _qcolor(colors, "border", QColor(35, 40, 54) if dark else QColor(221, 227, 238))
        text = _qcolor(colors, "text", QColor(238, 241, 248) if dark else QColor(20, 24, 36))
        muted = _qcolor(colors, "text-muted", QColor(150, 160, 184) if dark else QColor(85, 96, 120))
        accent = _qcolor(colors, "accent")
        live = _qcolor(colors, "live")
        stage_bg = _qcolor(colors, "stage-letterbox")
        on_accent = _qcolor(colors, "on-accent")

        outer = QRectF(self.rect()).adjusted(4, 4, -4, -6)

        painter.setPen(Qt.PenStyle.NoPen)
        for idx, alpha in enumerate((38, 22, 10) if dark else (22, 12, 6)):
            grow = idx * 2.5
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(outer.adjusted(-grow, -grow + 3, grow, grow + 5), 12 + grow, 12 + grow)

        painter.setBrush(surface)
        rim = QColor(255, 255, 255, 36) if dark else border
        painter.setPen(QPen(rim, 1.0))
        painter.drawRoundedRect(outer, 12.0, 12.0)

        clip = QPainterPath()
        clip.addRoundedRect(outer, 12.0, 12.0)
        painter.setClipPath(clip)

        bar_h = 28.0
        bar_rect = QRectF(outer.left(), outer.top(), outer.width(), bar_h)
        painter.fillRect(bar_rect, elevated)
        painter.setPen(QPen(border, 1.0))
        painter.drawLine(QPointF(bar_rect.left(), bar_rect.bottom()), QPointF(bar_rect.right(), bar_rect.bottom()))

        dot_y = bar_rect.center().y()
        for idx, col in enumerate((QColor(255, 95, 86), QColor(255, 189, 46), QColor(39, 201, 63))):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(col)
            painter.drawEllipse(QPointF(bar_rect.left() + 12 + idx * 10, dot_y), 3.0, 3.0)

        f_ui = QFont(self.font())
        f_ui.setPixelSize(10)
        f_ui.setWeight(QFont.Weight.DemiBold)
        painter.setFont(f_ui)
        painter.setPen(text)
        title_rect = QRectF(bar_rect.left() + 44, bar_rect.top(), bar_rect.width() - 106, bar_h)
        elided_title = painter.fontMetrics().elidedText(self._project_name, Qt.TextElideMode.ElideRight, int(title_rect.width()))
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided_title)

        pill_r = QRectF(bar_rect.right() - 56, bar_rect.center().y() - 8, 48, 16)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawRoundedRect(pill_r, 5.0, 5.0)
        f_tiny = QFont(self.font())
        f_tiny.setPixelSize(9)
        f_tiny.setWeight(QFont.Weight.DemiBold)
        painter.setFont(f_tiny)
        painter.setPen(on_accent)
        painter.drawText(pill_r, Qt.AlignmentFlag.AlignCenter, "Present")

        body = QRectF(outer.left(), bar_rect.bottom(), outer.width(), outer.height() - bar_h)
        split_x = body.left() + body.width() * 0.52
        left_rect = QRectF(body.left(), body.top(), split_x - body.left(), body.height())
        right_rect = QRectF(split_x, body.top(), body.right() - split_x, body.height())

        painter.fillRect(left_rect, ed_bg)
        tab_strip = QRectF(left_rect.left(), left_rect.top(), left_rect.width(), 22.0)
        painter.fillRect(tab_strip, sunken)
        painter.setPen(QPen(border, 1.0))
        painter.drawLine(QPointF(tab_strip.left(), tab_strip.bottom()), QPointF(tab_strip.right(), tab_strip.bottom()))

        tab_name, lines = _LANG_SNIPPETS.get(self._language, _LANG_SNIPPETS["c"])
        tab_pill = QRectF(tab_strip.left(), tab_strip.top(), min(105.0, tab_strip.width() * 0.62), tab_strip.height())
        painter.fillRect(tab_pill, ed_bg)
        painter.fillRect(QRectF(tab_pill.left(), tab_pill.bottom() - 2, tab_pill.width(), 2), accent)
        painter.setPen(text)
        painter.setFont(f_tiny)
        painter.drawText(tab_pill.adjusted(8, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, tab_name)

        code_font = QFont("Consolas")
        code_font.setPixelSize(9)
        painter.setFont(code_font)
        token_colors = {
            "preproc": _qcolor(colors, "ed-preproc"),
            "keyword": _qcolor(colors, "ed-keyword"),
            "string": _qcolor(colors, "ed-string"),
            "control": _qcolor(colors, "ed-control"),
            "function": _qcolor(colors, "ed-function"),
            "number": _qcolor(colors, "ed-number"),
            "live": live,
            "text": _qcolor(colors, "ed-text", text),
        }
        line_num_col = _qcolor(colors, "ed-line-number", muted)
        y = tab_strip.bottom() + 12.0
        for idx, (code_line, tok_key) in enumerate(lines, start=1):
            if y + 14 > left_rect.bottom() - 6:
                break
            painter.setPen(line_num_col)
            painter.drawText(QRectF(left_rect.left() + 6, y, 14, 14), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(idx))
            painter.setPen(token_colors.get(tok_key, text))
            painter.drawText(QRectF(left_rect.left() + 25, y, left_rect.width() - 30, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, code_line)
            y += 17.5

        painter.setPen(QPen(border, 1.0))
        painter.drawLine(QPointF(split_x, body.top()), QPointF(split_x, body.bottom()))

        painter.fillRect(right_rect, stage_bg)
        stage_glow = QRadialGradient(right_rect.center(), right_rect.width() * 0.72)
        sg = QColor(accent)
        sg.setAlpha(48)
        stage_glow.setColorAt(0.0, sg)
        stage_glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(right_rect, stage_glow)

        sw = right_rect.width() - 24.0
        sh = sw * 9.0 / 16.0
        if sh > right_rect.height() - 34.0:
            sh = right_rect.height() - 34.0
            sw = sh * 16.0 / 9.0
        slide = QRectF(
            right_rect.center().x() - sw / 2.0,
            right_rect.center().y() - sh / 2.0 - 4.0,
            sw,
            sh,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 90))
        painter.drawRoundedRect(slide.adjusted(-2, 2, 2, 5), 6.0, 6.0)
        painter.setBrush(QColor(248, 250, 252))
        painter.setPen(QPen(QColor(255, 255, 255, 90), 0.8))
        painter.drawRoundedRect(slide, 5.0, 5.0)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawRoundedRect(QRectF(slide.left() + 10, slide.top() + 11, 3.0, 13.0), 1.5, 1.5)

        painter.setFont(f_tiny)
        painter.setPen(QColor(15, 23, 42))
        slide_title = painter.fontMetrics().elidedText(
            self._project_name.replace("_", " "),
            Qt.TextElideMode.ElideRight,
            int(slide.width() - 26),
        )
        painter.drawText(QRectF(slide.left() + 16, slide.top() + 9, slide.width() - 22, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, slide_title)

        painter.setPen(Qt.PenStyle.NoPen)
        for b_idx, frac in enumerate((0.68, 0.52, 0.60)):
            by = slide.top() + 31 + b_idx * 10.0
            if by + 6 > slide.bottom() - 10:
                break
            painter.setBrush(accent)
            painter.drawEllipse(QPointF(slide.left() + 13, by + 2.5), 1.8, 1.8)
            painter.setBrush(QColor(203, 213, 225))
            painter.drawRoundedRect(QRectF(slide.left() + 18, by, (slide.width() - 28) * frac, 4.0), 2.0, 2.0)

        f_micro = QFont(self.font())
        f_micro.setPixelSize(8)
        painter.setFont(f_micro)
        painter.setPen(QColor(148, 163, 184))
        deck_label = self._deck_name or "Outline Ready"
        deck_elided = painter.fontMetrics().elidedText(deck_label, Qt.TextElideMode.ElideMiddle, int(right_rect.width() - 24))
        painter.drawText(QRectF(right_rect.left() + 12, right_rect.bottom() - 20, right_rect.width() - 24, 14), Qt.AlignmentFlag.AlignCenter, deck_elided)

        painter.end()
