"""Filled panels, and the soft light behind them that takes its colour from the slide (v2.9.1).

One ``SlideLight`` belongs to a window. The backdrop and every panel paint the same lights at the
same place in the window, so the light runs on across the gaps. Each picture is drawn small,
scaled up once and kept: while nothing changes, a repaint only copies it.

Off means off: flat colour, no gradient. The projector never uses this module.
"""
from __future__ import annotations

from pathlib import Path
from typing import Mapping, Optional

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QImageReader, QPainter, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget

from application.slide_light import main_colour
from ui import motion
from ui.studio_art import is_dark_colors
from ui.widgets.shared_chrome import token_qcolor

Light = tuple[float, float, float, float, float, tuple[tuple[float, float], ...]]

# The drawing's lights (Figma 3:362) on its 1366 x 736 window: centre, size, strength, falloff.
_ON = (1366.0, 736.0)
_NEAR_SLIDE = ((0.0, 1.0), (0.55, 0.45), (1.0, 0.0))
_WIDE = ((0.0, 1.0), (0.45, 0.42), (0.75, 0.12), (1.0, 0.0))
BACKDROP: tuple[Light, ...] = (
    (1090, 298, 900, 620, 0.55, _NEAR_SLIDE),
    (120, 588, 900, 640, 0.30, _WIDE),
)
PANELS: tuple[Light, ...] = (
    (1060, 308, 1040, 840, 0.14, _WIDE),
    (1243, 688, 1040, 480, 0.13, _WIDE),
    (90, 528, 840, 720, 0.12, _WIDE),
)
PRESENTER: tuple[Light, ...] = ((420, 288, 1000, 640, 0.35, _NEAR_SLIDE),)  # behind the slide (Figma 4:564)
ONE_CORNER: tuple[Light, ...] = ((1040, 218, 960, 620, 0.50, _NEAR_SLIDE),)  # Home (Figma 4:376)

_NEUTRAL_STRENGTH = 0.4  # a white, grey or missing slide
_LIGHT_THEME_STRENGTH = 0.5
_BRIGHTEST = 0.36  # the drawn green; yellow and cyan are dimmed to it so quiet text stays readable
_SHRINK = 6  # soft light has no detail: a sixth of the size looks the same and costs 1/36
_SAMPLE = QSize(64, 36)


def glow_allowed(*, wanted: bool, high_contrast: bool, battery_saver: bool) -> bool:
    return bool(wanted) and not high_contrast and not battery_saver


def _luminance(rgb: tuple[int, int, int]) -> float:
    r, g, b = ((v / 255) ** 2.2 for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def slide_colour(path: str) -> Optional[tuple[int, int, int]]:
    """The main colour of a slide picture, read at thumbnail size."""
    reader = QImageReader(path)
    reader.setScaledSize(_SAMPLE)
    img = reader.read()
    if img.isNull():
        return None
    img = img.scaled(_SAMPLE).convertToFormat(QImage.Format.Format_RGB888)
    data, stride, width = bytes(img.constBits()), img.bytesPerLine(), img.width() * 3
    rows = (data[y * stride:y * stride + width] for y in range(img.height()))
    return main_colour((row[i], row[i + 1], row[i + 2]) for row in rows for i in range(0, width, 3))


class SlideLight(QObject):
    """The colour and strength of the light, fading from one slide to the next."""

    changed = Signal()

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.enabled = True
        self._colors: dict[str, str] = {}
        self._known: dict[tuple[str, int], Optional[tuple[int, int, int]]] = {}
        self._slide: Optional[tuple[int, int, int]] = None
        self._now = self._start = self._goal = self._look()
        self._fade = QVariantAnimation(self)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.valueChanged.connect(self._on_fade)

    @property
    def colour(self) -> QColor:
        return QColor(round(self._now[0]), round(self._now[1]), round(self._now[2]))

    @property
    def strength(self) -> float:
        return self._now[3]

    @property
    def fading(self) -> bool:
        return self._fade.state() == QVariantAnimation.State.Running

    @staticmethod
    def fade_ms() -> int:
        return motion.duration_for("dur-slow")

    def base(self, key: str) -> QColor:
        return token_qcolor(key, self._colors or None)

    def set_colors(self, colors: Mapping[str, str]) -> None:
        self._colors = dict(colors)
        self._fade.stop()
        self._now = self._goal = self._look()
        self.changed.emit()

    def set_enabled(self, on: bool) -> None:
        if bool(on) != self.enabled:
            self.enabled = bool(on)
            self.changed.emit()

    def set_slide(self, path: str, colour: Optional[QColor] = None) -> None:
        """Take the colour of this slide picture, or else ``colour``; with neither the light is neutral."""
        self._slide = self._colour_of(path)
        if self._slide is None and colour is not None:
            self._slide = (colour.red(), colour.green(), colour.blue())
        goal = self._look()
        if goal == self._goal:
            return
        self._fade.stop()
        self._start, self._goal = self._now, goal
        ms = self.fade_ms() if self.enabled else 0
        if ms <= 0:
            self.finish()
            return
        self._fade.setDuration(ms)
        self._fade.start()

    def finish(self) -> None:
        """Go straight to the end of a fade."""
        self._fade.stop()
        if self._now != self._goal:
            self._now = self._goal
            self.changed.emit()

    def _colour_of(self, path: str) -> Optional[tuple[int, int, int]]:
        if not path:
            return None
        try:
            key = (path, Path(path).stat().st_mtime_ns)
        except OSError:
            return None
        if key not in self._known:
            self._known[key] = slide_colour(path)
        return self._known[key]

    def _look(self) -> tuple[float, float, float, float]:
        strength = min(1.0, _BRIGHTEST / max(0.01, _luminance(self._slide))) if self._slide else _NEUTRAL_STRENGTH
        if self._colors and not is_dark_colors(self._colors):
            strength *= _LIGHT_THEME_STRENGTH
        if self._slide:
            return (*map(float, self._slide), strength)
        grey = self.base("text-muted")
        return float(grey.red()), float(grey.green()), float(grey.blue()), strength

    def _on_fade(self, value: object) -> None:
        t = float(value)  # type: ignore[arg-type]
        now = tuple(a + (b - a) * t for a, b in zip(self._start, self._goal))
        if now != self._now:
            self._now = now  # type: ignore[assignment]
            self.changed.emit()


def _paint_lights(p: QPainter, lights: tuple[Light, ...], light: SlideLight, window: QSize) -> None:
    """Paint the lights in window coordinates."""
    sx, sy = window.width() / _ON[0], window.height() / _ON[1]
    colour = light.colour
    p.setPen(Qt.PenStyle.NoPen)
    for cx, cy, w, h, strength, falloff in lights:
        gradient = QRadialGradient(QPointF(0, 0), 1.0)
        for at, part in falloff:
            stop = QColor(colour)
            stop.setAlphaF(min(1.0, strength * part * light.strength))
            gradient.setColorAt(at, stop)
        p.save()
        p.translate(cx * sx, cy * sy)
        p.scale(w * sx / 2, h * sy / 2)
        p.setBrush(QBrush(gradient))
        p.drawEllipse(QRectF(-1, -1, 2, 2))
        p.restore()


class _Surface(QObject):
    """Paints one widget's background before the widget paints itself."""

    def __init__(self, widget: QWidget, light: SlideLight, lights: tuple[Light, ...], base: str, radius: int) -> None:
        super().__init__(widget)
        self._widget, self._light, self._lights = widget, light, lights
        self._base, self._radius = base, radius
        self._key: object = None
        self._picture: Optional[QPixmap] = None
        widget.installEventFilter(self)
        light.changed.connect(widget.update)

    @property
    def lights(self) -> tuple[Light, ...]:
        return self._lights

    def set_lights(self, lights: tuple[Light, ...]) -> None:
        if lights != self._lights:
            self._lights = lights
            self._widget.update()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if event.type() == QEvent.Type.Paint and watched is self._widget:
            self._paint(event.region().boundingRect())  # type: ignore[attr-defined]
        return False

    def _paint(self, dirty) -> None:
        w = self._widget
        brush = QBrush(self._light.base(self._base))
        if self._light.enabled:
            brush = QBrush(self._lit_picture())
        p = QPainter(w)
        p.setClipRect(dirty)
        if self._radius:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(brush)
            p.drawRoundedRect(QRectF(w.rect()), self._radius, self._radius)
        else:
            p.fillRect(w.rect(), brush)
        p.end()

    def _lit_picture(self) -> QPixmap:
        w, light = self._widget, self._light
        window = w.window()
        at = w.mapTo(window, QPoint(0, 0)) if window is not w else QPoint(0, 0)
        dpr = w.devicePixelRatioF()
        base = light.base(self._base)
        key = (w.width(), w.height(), at.x(), at.y(), window.width(), window.height(), dpr,
               light.colour.rgb(), round(light.strength, 3), base.rgb(), self._lights)
        if key == self._key and self._picture is not None:
            return self._picture
        small = QImage(max(2, w.width() // _SHRINK), max(2, w.height() // _SHRINK), QImage.Format.Format_RGB32)
        small.fill(base)
        p = QPainter(small)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.scale(small.width() / max(1, w.width()), small.height() / max(1, w.height()))
        p.translate(-at.x(), -at.y())
        _paint_lights(p, self._lights, light, window.size())
        p.end()
        full = small.scaled(
            max(1, round(w.width() * dpr)), max(1, round(w.height() * dpr)),
            Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation,
        )
        self._picture = QPixmap.fromImage(full)
        self._picture.setDevicePixelRatio(dpr)
        self._key = key
        return self._picture


def install_backdrop(widget: QWidget, light: SlideLight, *, lights: tuple[Light, ...] = BACKDROP) -> _Surface:
    """Paint the window colour and its light behind everything in ``widget``."""
    return _Surface(widget, light, lights, "chrome-bg", 0)


def install_panel(widget: QWidget, light: SlideLight, *, radius: int) -> None:
    """Make ``widget`` one filled, rounded panel."""
    _Surface(widget, light, PANELS, "bg", radius)
