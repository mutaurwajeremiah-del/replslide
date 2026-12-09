"""Shared gradient, tick, and colorblind-accessible drawing helpers for charts."""
from __future__ import annotations

import math
from typing import Mapping

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)

# Distinct dash patterns (in pen-width units) so curves remain distinguishable without colour.
SERIES_DASH_PATTERNS: tuple[tuple[float, ...], ...] = (
    (6.0, 3.0),
    (2.5, 2.5),
    (7.0, 2.5, 1.8, 2.5),
    (4.5, 2.2, 1.5, 2.2, 1.5, 2.2),
)


def token_color(colors: Mapping[str, str], key: str, fallback: QColor) -> QColor:
    """Resolve a theme colour token with a safe QColor fallback."""
    raw = colors.get(key, "")
    if raw:
        c = QColor(raw)
        if c.isValid():
            return c
    return QColor(fallback)


def is_dark_surface(colors: Mapping[str, str], fallback_bg: QColor) -> bool:
    """Return True when the active chart background is dark."""
    bg = token_color(colors, "chart-bg", token_color(colors, "surface", fallback_bg))
    return bg.lightnessF() < 0.5


def gradient_pair(base: QColor, colors: Mapping[str, str], *, end_key: str = "") -> tuple[QColor, QColor]:
    """Return a colorblind-safe (start, end) gradient pair for ``base``."""
    start = QColor(base)
    if end_key and end_key in colors:
        end = QColor(colors[end_key])
        if end.isValid():
            return start, end
    if start.isValid():
        target_name = start.name().casefold()
        for idx in range(1, 9):
            tok = colors.get(f"file-{idx}", "")
            end_tok = colors.get(f"file-{idx}-end", "")
            if tok and end_tok and QColor(tok).name().casefold() == target_name:
                end = QColor(end_tok)
                if end.isValid():
                    return start, end
    # Derive a subtle analogous/luminance-shifted partner without leaving the hue family.
    hsl = start.toHsl()
    h = hsl.hueF()
    s = hsl.saturationF()
    l = hsl.lightnessF()
    if h < 0.0:
        h = 0.6
    new_h = (h + (0.025 if l < 0.55 else -0.025)) % 1.0
    new_s = min(1.0, max(0.25, s * 1.05))
    new_l = min(0.84, l + 0.16) if l < 0.6 else max(0.24, l - 0.16)
    partner = QColor.fromHslF(new_h, new_s, new_l, start.alphaF())
    return start, partner


def _blend_colors(a: QColor, b: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor.fromRgbF(
        a.redF() + (b.redF() - a.redF()) * t,
        a.greenF() + (b.greenF() - a.greenF()) * t,
        a.blueF() + (b.blueF() - a.blueF()) * t,
        a.alphaF() + (b.alphaF() - a.alphaF()) * t,
    )


def vertical_bar_gradient(rect: QRectF, start: QColor, end: QColor, *, dark: bool) -> QLinearGradient:
    """Bottom-to-top 3-stop gradient for vertical bars."""
    grad = QLinearGradient(rect.left(), rect.bottom(), rect.left(), rect.top())
    anchor = QColor(start)
    cap = QColor(end)
    if dark:
        anchor = anchor.darker(118)
        mid = _blend_colors(start, end, 0.55)
        cap = cap.lighter(108)
    else:
        mid = _blend_colors(start, end, 0.5)
    grad.setColorAt(0.0, anchor)
    grad.setColorAt(0.55, mid)
    grad.setColorAt(1.0, cap)
    return grad


def horizontal_bar_gradient(rect: QRectF, start: QColor, end: QColor, *, dark: bool) -> QLinearGradient:
    """Left-to-right 3-stop gradient for horizontal bars."""
    grad = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.top())
    anchor = QColor(start)
    tip = QColor(end)
    if dark:
        anchor = anchor.darker(115)
        mid = _blend_colors(start, end, 0.55)
        tip = tip.lighter(108)
    else:
        mid = _blend_colors(start, end, 0.5)
    grad.setColorAt(0.0, anchor)
    grad.setColorAt(0.58, mid)
    grad.setColorAt(1.0, tip)
    return grad


def area_fade_gradient(
    top_y: float,
    bottom_y: float,
    color: QColor,
    *,
    dark: bool,
    top_alpha: int,
    bottom_alpha: int,
) -> QLinearGradient:
    """Vertical translucent gradient fade for confidence bands and area fills."""
    grad = QLinearGradient(0.0, top_y, 0.0, bottom_y)
    c_top = QColor(color)
    c_mid = QColor(color)
    c_bot = QColor(color)
    if dark:
        c_top = c_top.lighter(110)
    c_top.setAlpha(max(0, min(255, top_alpha)))
    c_mid.setAlpha(max(0, min(255, (top_alpha + bottom_alpha) // 2)))
    c_bot.setAlpha(max(0, min(255, bottom_alpha)))
    grad.setColorAt(0.0, c_top)
    grad.setColorAt(0.5, c_mid)
    grad.setColorAt(1.0, c_bot)
    return grad


def paint_chart_card(
    painter: QPainter,
    rect: QRectF,
    colors: Mapping[str, str],
    fallback_bg: QColor,
    *,
    radius: float = 12.0,
) -> QColor:
    """Paint a rounded gradient chart card and return its representative background colour."""
    surface = token_color(colors, "surface", fallback_bg)
    sunken = token_color(colors, "surface-sunken", surface)
    bg_top = token_color(colors, "chart-bg", surface)
    bg_bot = token_color(colors, "chart-bg-end", sunken)
    border = token_color(colors, "border", bg_top.darker(120) if bg_top.lightnessF() >= 0.5 else bg_top.lighter(140))

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    card_rect = rect.adjusted(0.5, 0.5, -0.5, -0.5)
    path = QPainterPath()
    path.addRoundedRect(card_rect, radius, radius)
    grad = QLinearGradient(card_rect.left(), card_rect.top(), card_rect.left(), card_rect.bottom())
    grad.setColorAt(0.0, bg_top)
    grad.setColorAt(1.0, bg_bot)
    painter.setPen(QPen(border, 1.0))
    painter.setBrush(grad)
    painter.drawPath(path)
    painter.restore()
    return bg_top


def rounded_top_bar_path(rect: QRectF, radius: float) -> QPainterPath:
    """Vertical bar path with rounded top corners and a flat bottom edge."""
    r = max(0.0, min(radius, rect.width() / 2.0, rect.height() / 2.0))
    path = QPainterPath()
    if r <= 0.5:
        path.addRect(rect)
        return path
    x0, y0, x1, y1 = rect.left(), rect.top(), rect.right(), rect.bottom()
    path.moveTo(x0, y1)
    path.lineTo(x0, y0 + r)
    path.quadTo(x0, y0, x0 + r, y0)
    path.lineTo(x1 - r, y0)
    path.quadTo(x1, y0, x1, y0 + r)
    path.lineTo(x1, y1)
    path.closeSubpath()
    return path


def rounded_right_bar_path(rect: QRectF, radius: float) -> QPainterPath:
    """Horizontal bar path anchored flat on the left with rounded right corners."""
    r = max(0.0, min(radius, rect.width() / 2.0, rect.height() / 2.0))
    path = QPainterPath()
    if r <= 0.5:
        path.addRect(rect)
        return path
    x0, y0, x1, y1 = rect.left(), rect.top(), rect.right(), rect.bottom()
    path.moveTo(x0, y0)
    path.lineTo(x1 - r, y0)
    path.quadTo(x1, y0, x1, y0 + r)
    path.lineTo(x1, y1 - r)
    path.quadTo(x1, y1, x1 - r, y1)
    path.lineTo(x0, y1)
    path.closeSubpath()
    return path


def _nice_num(span: float, round_step: bool) -> float:
    if span <= 0.0 or not math.isfinite(span):
        return 1.0
    exp = math.floor(math.log10(span))
    frac = span / (10.0 ** exp)
    if round_step:
        if frac < 1.5:
            nice = 1.0
        elif frac < 3.0:
            nice = 2.0
        elif frac < 7.0:
            nice = 5.0
        else:
            nice = 10.0
    else:
        if frac <= 1.0:
            nice = 1.0
        elif frac <= 2.0:
            nice = 2.0
        elif frac <= 5.0:
            nice = 5.0
        else:
            nice = 10.0
    return nice * (10.0 ** exp)


def nice_linear_ticks(lo: float, hi: float, target: int = 5) -> list[float]:
    """Return readable linear tick positions within ``[lo, hi]``."""
    if not (math.isfinite(lo) and math.isfinite(hi)):
        return [0.0, 1.0]
    if hi < lo:
        lo, hi = hi, lo
    if math.isclose(lo, hi, rel_tol=1e-9, abs_tol=1e-12):
        return [lo]
    target = max(2, int(target))
    raw_range = _nice_num(hi - lo, False)
    step = _nice_num(raw_range / max(1, target - 1), True)
    if step <= 0.0:
        return [lo, hi]
    start = math.ceil((lo - 1e-12 * step) / step) * step
    ticks: list[float] = []
    cur = start
    limit = 0
    while cur <= hi + 1e-9 * step and limit < 40:
        val = 0.0 if abs(cur) < 1e-12 * step else cur
        ticks.append(val)
        cur += step
        limit += 1
    if not ticks:
        return [lo, hi]
    return ticks


def nice_log_ticks(lo: float, hi: float) -> list[float]:
    """Return powers-of-10 (plus 2x/5x subticks on narrow spans) within ``[lo, hi]``."""
    if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= 0.0:
        return [1.0]
    lo = max(lo, 1e-9)
    if hi < lo:
        lo, hi = hi, lo
    e0 = math.floor(math.log10(lo))
    e1 = math.ceil(math.log10(hi))
    decades = math.log10(hi) - math.log10(lo)
    mults = (1.0, 2.0, 5.0) if decades <= 2.2 else (1.0,)
    ticks: list[float] = []
    for exp in range(e0, e1 + 1):
        base = 10.0 ** exp
        for m in mults:
            val = m * base
            if lo * (1.0 - 1e-9) <= val <= hi * (1.0 + 1e-9):
                ticks.append(val)
    if len(ticks) < 2:
        ticks = sorted({lo, hi})
    return ticks


def format_compact_n(n: float) -> str:
    """Format an input size N compactly (e.g. ``100``, ``2.5k``, ``1M``)."""
    if not math.isfinite(n):
        return "0"
    an = abs(n)
    if an >= 1_000_000:
        val = n / 1_000_000.0
        return f"{val:.3g}M"
    if an >= 1_000:
        val = n / 1_000.0
        return f"{val:.3g}k"
    if abs(n - round(n)) < 1e-6:
        return f"{int(round(n))}"
    return f"{n:.3g}"


def draw_series_marker(
    painter: QPainter,
    center: QPointF,
    radius: float,
    series_idx: int,
    fill: QColor,
    halo: QColor,
    *,
    dark: bool,
) -> None:
    """Draw a colorblind-distinct series marker (circle, diamond, square, triangle) with halo."""
    painter.save()
    shape = series_idx % 4
    if dark:
        glow = QColor(fill)
        glow.setAlpha(68)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(center, radius * 1.75, radius * 1.75)

    painter.setPen(QPen(halo, max(1.3, radius * 0.42)))
    painter.setBrush(fill)

    if shape == 0:
        painter.drawEllipse(center, radius, radius)
    elif shape == 1:
        d = radius * 1.25
        poly = QPolygonF([
            QPointF(center.x(), center.y() - d),
            QPointF(center.x() + d, center.y()),
            QPointF(center.x(), center.y() + d),
            QPointF(center.x() - d, center.y()),
        ])
        painter.drawPolygon(poly)
    elif shape == 2:
        side = radius * 1.75
        rect = QRectF(center.x() - side / 2.0, center.y() - side / 2.0, side, side)
        painter.drawRoundedRect(rect, radius * 0.45, radius * 0.45)
    else:
        r = radius * 1.25
        poly = QPolygonF([
            QPointF(center.x(), center.y() - r * 1.05),
            QPointF(center.x() + r * 0.98, center.y() + r * 0.85),
            QPointF(center.x() - r * 0.98, center.y() + r * 0.85),
        ])
        painter.drawPolygon(poly)
    painter.restore()
