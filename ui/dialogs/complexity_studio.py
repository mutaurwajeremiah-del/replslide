"""Empirical Complexity Studio (P2-10): runtime or peak memory against N, on linear or
log-log axes, with best-fit curves, R², crossover points and CSV export.

Each size is timed several times: the point is the median, the error bar the middle half of
the runs, and the shaded band around each dashed curve is its 95% confidence band. The
model is chosen by AICc support, not R², and the table says when two models can't be told
apart. "Export R script" writes a ggplot2 (or plain R) script of the same graph.

Every file keeps its own colour (the same one the projector caption uses), and the table
sets the Big O read from the code next to the one measured, so a class can see whether
the theory holds. "Show on Projector" draws the chart full size on the projector.
Logic: application/complexity_service.py."""
from __future__ import annotations

import math
import logging
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QProgressBar,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from application.complexity_service import StudyResult, StudySpec
from contracts.errors import AppError
from core.atomicio import atomic_write_text
from domain.complexity import INPUT_KINDS, make_input, sizes
from domain.complexity_estimate import Estimate
from domain.complexity_r import r_script
from ui import chrome
from ui.chart_style import (
    area_fade_gradient,
    deoverlap_y,
    draw_glow_curve,
    draw_series_marker,
    format_compact_n,
    gradient_pair,
    is_dark_surface,
    multi_stop_area_gradient,
    nice_linear_ticks,
    nice_log_ticks,
    paint_chart_card,
    sig3,
    token_color,
)
from ui.dialogs.help_dialogs import field
from ui.widgets.card_rows import CardRow
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.info_line import InfoLine
from ui.widgets.scroll_card import ScrollCard
from ui.widgets.version_rows import VersionCard

_log = logging.getLogger(__name__)

_SERIES_KEYS = ("accent", "warning", "success", "error", "text-muted", "text")

TIME = "time"
MEMORY = "memory"


def _fmt_ms(ns: float) -> str:
    ms = ns / 1e6
    if ms >= 999.5:  # one second or more: "1.5 s", never "1.5e+03 ms"
        return f"{sig3(ms / 1e3)} s"
    return f"{sig3(ms)} ms" if ms >= 0.01 else f"{sig3(ns / 1e3)} µs"


def _round(n: float) -> int:
    """Two figures: 2,222 is "about 2,200"."""
    return int(float(f"{n:.1e}"))


def _fmt_bytes(b: float) -> str:
    for unit, size in (("GB", 1 << 30), ("MB", 1 << 20), ("KB", 1 << 10)):
        if b >= size:
            return f"{sig3(b / size)} {unit}"
    return f"{b:.0f} B"


def match_mark(expected: Optional[str], measured: Optional[str]) -> str:
    """✓ when the code's Big O and the measured fit agree, ≠ when not, blank if unknown."""
    if not expected or not measured:
        return ""
    return "✓" if expected == measured else "≠"


class ComplexityChart(QWidget):
    """Runtime (or peak memory) vs N: points and a dashed best-fit curve per file."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("benchmarkChart")
        self.setAccessibleName("Runtime against input size chart")
        self.bare = False
        self.setMinimumSize(300, 160)
        self.setMouseTracking(True)
        self.result: Optional[StudyResult] = None
        self.log_log = False
        self.graph_metric = TIME
        self.scale = 1.0  # text and markers grow with it (the projector draws this chart too)
        self.color_for: Optional[Callable[[str], QColor]] = None
        self.expected_for: Callable[[str], Optional[Estimate]] = lambda _p: None
        self._colors: dict[str, str] = {}
        self._hover_n_idx: Optional[int] = None
        self._hit_xs: list[float] = []
        self._plot_rect: QRectF = QRectF()

    def set_colors(self, colors: Mapping[str, str]) -> None:
        self._colors = dict(colors)
        self.update()

    def set_result(self, result: Optional[StudyResult]) -> None:
        self.result = result
        self._hover_n_idx = None
        if result is not None:
            parts = [
                (
                    f"{Path(name).name}: {result.fits[name].verdict}, R² {result.fits[name].best.r2:.3f}, "
                    f"{result.fits[name].support_of(result.fits[name].best.model):.0%} support"
                )
                if result.fits[name].conclusive
                else f"{Path(name).name}: inconclusive ({result.fits[name].inconclusive_reason})"
                for name in result.series if name in result.fits
            ]
            self.setAccessibleDescription("; ".join(parts))
        self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if not self._hit_xs or not self._plot_rect.contains(event.position()):
            if self._hover_n_idx is not None:
                self._hover_n_idx = None
                self.update()
            super().mouseMoveEvent(event)
            return
        mx = event.position().x()
        best_i = min(range(len(self._hit_xs)), key=lambda idx: abs(self._hit_xs[idx] - mx))
        threshold = max(20.0, 28.0 * float(self.scale))
        new_idx = best_i if abs(self._hit_xs[best_i] - mx) <= threshold else None
        if new_idx != self._hover_n_idx:
            self._hover_n_idx = new_idx
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._hover_n_idx is not None:
            self._hover_n_idx = None
            self.update()
        super().leaveEvent(event)

    def set_bare(self, on: bool) -> None:
        """Only the curves: the page around it names them. The projector's copy always says it all."""
        self.bare = on
        self.update()

    def set_log_log(self, on: bool) -> None:
        self.log_log = bool(on)
        self.update()

    def set_metric(self, metric: str) -> None:
        self.graph_metric = MEMORY if metric == MEMORY else TIME
        self.setAccessibleName(
            "Peak memory against input size chart" if self.graph_metric == MEMORY else "Runtime against input size chart"
        )
        self.update()

    def copy_settings_from(self, other: "ComplexityChart") -> None:
        self.color_for = other.color_for
        self.expected_for = other.expected_for
        self._colors = dict(other._colors)
        self.log_log = other.log_log
        self.graph_metric = other.graph_metric
        self.set_result(other.result)

    def series_color(self, i: int, name: str = "") -> QColor:
        if self.color_for is not None and name:
            c = self.color_for(name)
            if c.isValid():
                return c
        c = QColor(self._colors.get(_SERIES_KEYS[i % len(_SERIES_KEYS)], ""))
        if c.isValid():
            return c
        return QColor.fromHslF((0.58 + i * 0.6180339887498949) % 1.0, 0.78, 0.64)

    def _data(self) -> tuple[dict[str, list[Optional[float]]], dict]:
        r = self.result
        if r is None:
            return {}, {}
        if self.graph_metric == MEMORY:
            return r.memory, r.memory_fits
        return r.series, r.fits

    def _axes(self):
        r = self.result
        series, _fits = self._data()
        ns = [n for n in (r.sizes if r else []) if n > 0]
        ts = [t for s in series.values() for t in s if t]
        if not ns or not ts:
            return None
        if self.graph_metric == TIME and r is not None:
            ts += [q[1] for sp in r.spread.values() for q in sp if q]
        if self.log_log:
            fx, fy = math.log10, math.log10
        else:
            fx = fy = float
        x0, x1 = fx(min(ns)), fx(max(ns))
        y0, y1 = (fy(min(ts)), fy(max(ts))) if self.log_log else (0.0, float(max(ts)))
        if x1 == x0:
            x1 = x0 + 1
        if y1 == y0:
            y1 = y0 + 1
        return fx, fy, x0, x1, y0, y1

    def _fmt(self, v: float) -> str:
        return _fmt_bytes(v) if self.graph_metric == MEMORY else _fmt_ms(v)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        s = max(1.0, float(self.scale))
        if s > 1.0:
            font = p.font()
            font.setPixelSize(int(12 * s))
            p.setFont(font)
        fm = QFontMetricsF(p.font())
        line_h = fm.height() + 2 * s

        card_bg = paint_chart_card(
            p,
            QRectF(self.rect()),
            self._colors,
            self.palette().color(self.backgroundRole()),
            radius=12.0 * s,
        )
        dark = is_dark_surface(self._colors, card_bg)
        fg_fallback = self.palette().color(self.foregroundRole())
        muted = token_color(self._colors, "text-muted", fg_fallback)
        text_c = token_color(self._colors, "text", fg_fallback)
        accent_c = token_color(self._colors, "accent", text_c)
        axis_c = token_color(self._colors, "border-strong", muted)
        grid_c = token_color(self._colors, "chart-grid", muted)
        grid_c.setAlpha(74 if dark else 120)
        legend_bg = token_color(self._colors, "chart-legend-bg", card_bg)
        legend_bg.setAlpha(235)
        legend_border = token_color(self._colors, "border", muted)

        axes = self._axes()
        if axes is not None:
            fx, fy, x0, x1, y0, y1 = axes
            y_lo_v = 10.0 ** y0 if self.log_log else y0
            y_hi_v = 10.0 ** y1 if self.log_log else y1
            y_ticks = nice_log_ticks(y_lo_v, y_hi_v) if self.log_log else nice_linear_ticks(y_lo_v, y_hi_v, target=5)
            tick_w = max((fm.horizontalAdvance(self._fmt(v)) for v in y_ticks), default=fm.horizontalAdvance("999 ms"))
        else:
            y_ticks = []
            tick_w = fm.horizontalAdvance("999 ms")

        # Header row: metric title on the left, band/bar key on the right.
        y_unit = "Peak memory" if self.graph_metric == MEMORY else "Run time"
        if not self.bare:
            header_font = p.font()
            header_font.setWeight(header_font.Weight.DemiBold)
            p.setFont(header_font)
            p.setPen(text_c)
            p.drawText(QRectF(14 * s, 6 * s, 180 * s, line_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, y_unit)
            header_font.setWeight(header_font.Weight.Normal)
            p.setFont(header_font)

        if axes is None or self.result is None:
            left = max(fm.horizontalAdvance("99 ms") + 16 * s, tick_w + 22 * s)
            top_pad = line_h + 14 * s
            bottom_pad = line_h * 2.1 + 10 * s
            plot = QRectF(
                left,
                top_pad,
                max(10.0, self.width() - left - 20 * s),
                max(10.0, self.height() - top_pad - bottom_pad),
            )
            self._hit_xs = []
            self._plot_rect = plot
            p.setPen(QPen(axis_c, 1.2 * s))
            p.drawLine(plot.bottomLeft(), plot.bottomRight())
            p.drawLine(plot.bottomLeft(), plot.topLeft())
            msg = "The curves appear here when the study is done"
            if self.result is not None and self.graph_metric == MEMORY:
                msg = "No memory measurements for this run"
            p.setPen(muted)
            p.drawText(plot, Qt.AlignmentFlag.AlignCenter, msg)
            p.end()
            return

        r = self.result
        series, fits = self._data()

        has_bars = self.graph_metric == TIME and any(q for sp in r.spread.values() for q in sp)
        key = ("bars: IQR  ·  " if has_bars else "") + "shaded: 95% confidence band"
        if self.bare:
            key = ""
        p.setPen(muted)
        key_text = fm.elidedText(key, Qt.TextElideMode.ElideLeft, max(40.0, self.width() - 160 * s))
        p.drawText(QRectF(140 * s, 6 * s, max(40.0, self.width() - 156 * s), line_h), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, key_text)

        # Top legend strip (outside the plot canvas so curves are never obscured).
        chip_h = line_h + 4 * s
        chip_gap = 8 * s
        chip_x = 14 * s
        chip_y = line_h + 11 * s
        max_row_right = self.width() - 14 * s
        legend_chips: list[tuple[QRectF, int, QColor, QColor, str]] = []
        for i, name in enumerate(() if self.bare else series):
            c_start, c_end = gradient_pair(self.series_color(i, name), self._colors)
            label = self._legend_text(name)
            cw = min(max_row_right - 14 * s, 32 * s + fm.horizontalAdvance(label) + 14 * s)
            if chip_x > 14 * s and chip_x + cw > max_row_right:
                chip_x = 14 * s
                chip_y += chip_h + 5 * s
            legend_chips.append((QRectF(chip_x, chip_y, cw, chip_h), i, c_start, c_end, label))
            chip_x += cw + chip_gap

        for crect, idx, c_start, c_end, label in legend_chips:
            p.setPen(QPen(legend_border, 1.0))
            p.setBrush(legend_bg)
            p.drawRoundedRect(crect, chip_h / 2.0, chip_h / 2.0)
            sw = QRectF(crect.left() + 8 * s, crect.top() + (chip_h - 6 * s) / 2.0, 18 * s, 6 * s)
            sw_grad = QLinearGradient(sw.left(), sw.top(), sw.right(), sw.top())
            sw_grad.setColorAt(0.0, c_start)
            sw_grad.setColorAt(1.0, c_end)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(sw_grad)
            p.drawRoundedRect(sw, 3 * s, 3 * s)
            draw_series_marker(p, sw.center(), 3.2 * s, idx, c_end if dark else c_start, legend_bg, dark=False)
            p.setPen(text_c)
            avail = max(16.0, crect.width() - 36 * s)
            p.drawText(
                QRectF(sw.right() + 7 * s, crect.top(), avail, chip_h),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                fm.elidedText(label, Qt.TextElideMode.ElideRight, avail),
            )

        legend_bottom = (chip_y + chip_h) if legend_chips else (8 * s if self.bare else line_h + 6 * s)

        # Direct right-edge endpoint callouts when width allows.
        callout_items: list[tuple[int, QColor, QColor, str, str]] = []
        show_callouts = not self.bare and self.width() >= 540 * s and len(series) > 0
        max_callout_w = 0.0
        if show_callouts:
            for i, (name, ts) in enumerate(series.items()):
                c_start, c_end = gradient_pair(self.series_color(i, name), self._colors)
                last_v = next((v for v in reversed(ts) if v), None)
                if last_v is None:
                    continue
                ctext = f"{Path(name).name}  {self._fmt(last_v)}"
                max_callout_w = max(max_callout_w, fm.horizontalAdvance(ctext))
                callout_items.append((i, c_start, c_end, name, ctext))
        callout_gutter = min(195.0 * s, max(125.0 * s, max_callout_w + 34 * s)) if callout_items else 0.0

        left = max(fm.horizontalAdvance("99 ms") + 16 * s, tick_w + 22 * s)
        top_pad = legend_bottom + 10 * s
        right_pad = (callout_gutter + 16 * s) if callout_items else 22 * s
        bottom_pad = line_h * 2.1 + 10 * s
        plot = QRectF(
            left,
            top_pad,
            max(10.0, self.width() - left - right_pad),
            max(10.0, self.height() - top_pad - bottom_pad),
        )
        self._plot_rect = plot

        def to_px(n: float, t: float) -> QPointF:
            x = plot.left() + (fx(n) - x0) / (x1 - x0) * plot.width()
            y = plot.bottom() - (fy(t) - y0) / (y1 - y0) * plot.height()
            return QPointF(x, y)

        self._hit_xs = [plot.left() + (fx(n) - x0) / (x1 - x0) * plot.width() for n in r.sizes]

        x_lo_v = 10.0 ** x0 if self.log_log else x0
        x_hi_v = 10.0 ** x1 if self.log_log else x1
        x_ticks = nice_log_ticks(x_lo_v, x_hi_v) if self.log_log else nice_linear_ticks(x_lo_v, x_hi_v, target=6)

        # Minimal horizontal-only hairline gridlines & Y ticks.
        grid_pen = QPen(grid_c, 1.0 * s)
        for yv in y_ticks:
            py = plot.bottom() - (fy(yv) - y0) / (y1 - y0) * plot.height()
            if plot.top() - 2 <= py <= plot.bottom() + 2:
                if py < plot.bottom() - 2 * s:
                    p.setPen(grid_pen)
                    p.drawLine(QPointF(plot.left(), py), QPointF(plot.right(), py))
                p.setPen(muted)
                p.drawText(
                    QRectF(4 * s, py - line_h / 2.0, left - 12 * s, line_h),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    self._fmt(yv),
                )

        # Clean open axes.
        p.setPen(QPen(axis_c, 1.2 * s))
        p.drawLine(plot.bottomLeft(), plot.bottomRight())
        p.drawLine(plot.bottomLeft(), plot.topLeft())

        # Crisp X-axis ticks (no noisy vertical gridlines).
        last_x_right = -1e9
        for xv in x_ticks:
            px = plot.left() + (fx(xv) - x0) / (x1 - x0) * plot.width()
            if plot.left() - 2 <= px <= plot.right() + 2:
                p.setPen(QPen(axis_c, 1.1 * s))
                p.drawLine(QPointF(px, plot.bottom()), QPointF(px, plot.bottom() + 3.5 * s))
                lbl = format_compact_n(xv)
                tw = fm.horizontalAdvance(lbl) + 8 * s
                if px - tw / 2.0 >= last_x_right + 4 * s:
                    p.setPen(muted)
                    p.drawText(
                        QRectF(px - tw / 2.0, plot.bottom() + 4 * s, tw, line_h),
                        Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                        lbl,
                    )
                    last_x_right = px + tw / 2.0

        axis_label = "Input size (log scale)" if self.log_log else "Input size"
        p.setPen(text_c)
        p.drawText(
            QRectF(plot.left(), plot.bottom() + line_h + 2 * s, plot.width(), line_h),
            Qt.AlignmentFlag.AlignCenter,
            axis_label,
        )

        lo_n, hi_n = min(r.sizes), max(r.sizes)
        steps = 120

        def curve_ns():
            for k in range(steps + 1):
                yield lo_n * (hi_n / lo_n) ** (k / steps) if lo_n > 0 else lo_n + (hi_n - lo_n) * k / steps

        p.save()
        p.setClipRect(plot.adjusted(-4 * s, -4 * s, 4 * s, 2 * s))

        # Crossover vertical guides behind area fills and curves.
        crossover_xs: list[tuple[float, float]] = []
        if self.graph_metric == TIME:
            cross_pen = QPen(axis_c, 1.0 * s, Qt.PenStyle.DotLine)
            for c in r.crossovers:
                if min(r.sizes) <= c.n <= max(r.sizes):
                    cx = plot.left() + (fx(c.n) - x0) / (x1 - x0) * plot.width()
                    p.setPen(cross_pen)
                    p.drawLine(QPointF(cx, plot.top()), QPointF(cx, plot.bottom()))
                    crossover_xs.append((cx, c.n))

        # Pass 1: Multi-stop gradient area fills and 95% confidence envelopes.
        for i, name in enumerate(series):
            fit = fits.get(name)
            if fit is None:
                continue
            c_start, c_end = gradient_pair(self.series_color(i, name), self._colors)
            upper, lower, curve_pts = [], [], []
            for n in curve_ns():
                t_mid = fit.best.predict(n)
                if not (t_mid <= 0 and self.log_log):
                    curve_pts.append(to_px(n, max(t_mid, 1e-9)))
                iv = fit.best.interval(n)
                if iv is None:
                    continue
                mid = max(t_mid, 1e-9)
                lo_v = iv[0] if iv[0] > 0 else mid / 50.0
                upper.append(to_px(n, max(iv[1], 1e-9)))
                lower.append(to_px(n, max(lo_v, 1e-9)))
            if len(curve_pts) > 1:
                area = QPainterPath(QPointF(curve_pts[0].x(), plot.bottom()))
                for pt in curve_pts:
                    area.lineTo(pt)
                area.lineTo(QPointF(curve_pts[-1].x(), plot.bottom()))
                area.closeSubpath()
                min_cy = min(pt.y() for pt in curve_pts)
                area_grad = multi_stop_area_gradient(
                    min_cy,
                    plot.bottom(),
                    c_start,
                    c_end,
                    dark=dark,
                    peak_alpha=76 if dark else 54,
                )
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(area_grad)
                p.drawPath(area)
            if len(upper) > 1:
                band = QPainterPath(upper[0])
                for pt in upper[1:]:
                    band.lineTo(pt)
                for pt in reversed(lower):
                    band.lineTo(pt)
                band.closeSubpath()
                min_by = min(pt.y() for pt in upper)
                max_by = max(pt.y() for pt in lower)
                band_grad = area_fade_gradient(
                    min_by,
                    max(min_by + 1.0, max_by),
                    c_end,
                    dark=dark,
                    top_alpha=44 if dark else 34,
                    bottom_alpha=12 if dark else 8,
                )
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(band_grad)
                p.drawPath(band)
                edge_c = QColor(c_end)
                edge_c.setAlpha(78)
                p.setPen(QPen(edge_c, 1.0 * s, Qt.PenStyle.DotLine))
                p.setBrush(Qt.BrushStyle.NoBrush)
                up_path = QPainterPath(upper[0])
                for pt in upper[1:]:
                    up_path.lineTo(pt)
                lo_path = QPainterPath(lower[0])
                for pt in lower[1:]:
                    lo_path.lineTo(pt)
                p.drawPath(up_path)
                p.drawPath(lo_path)

        # Hover vertical focus band & crosshair.
        hover_idx = self._hover_n_idx if (self._hover_n_idx is not None and 0 <= self._hover_n_idx < len(r.sizes)) else None
        if hover_idx is not None:
            hx = self._hit_xs[hover_idx]
            band_c = QColor(accent_c)
            band_c.setAlpha(20 if dark else 14)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(band_c)
            p.drawRect(QRectF(hx - 10 * s, plot.top(), 20 * s, plot.height()))
            ch_c = QColor(axis_c)
            ch_c.setAlpha(185)
            p.setPen(QPen(ch_c, 1.2 * s))
            p.drawLine(QPointF(hx, plot.top()), QPointF(hx, plot.bottom()))

        # Pass 2: IQR error bars, glowing gradient curves, and double-ring markers.
        endpoints: dict[str, QPointF] = {}
        for i, (name, ts) in enumerate(series.items()):
            c_start, c_end = gradient_pair(self.series_color(i, name), self._colors)
            pts_indexed = [(k, to_px(n, t)) for k, (n, t) in enumerate(zip(r.sizes, ts)) if t]
            if self.graph_metric == TIME:
                bar_c = QColor(c_start)
                bar_c.setAlpha(200)
                p.setPen(QPen(bar_c, 1.5 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                cap = 3.8 * s
                for n, q in zip(r.sizes, r.spread.get(name, [])):
                    if not q or q[1] <= q[0] or q[0] <= 0:
                        continue
                    top_pt, bot_pt = to_px(n, q[1]), to_px(n, q[0])
                    p.drawLine(top_pt, bot_pt)
                    p.drawLine(QPointF(top_pt.x() - cap, top_pt.y()), QPointF(top_pt.x() + cap, top_pt.y()))
                    p.drawLine(QPointF(bot_pt.x() - cap, bot_pt.y()), QPointF(bot_pt.x() + cap, bot_pt.y()))

            fit = fits.get(name)
            if fit is not None:
                path = QPainterPath()
                first = True
                for n in curve_ns():
                    t = fit.best.predict(n)
                    if t <= 0 and self.log_log:
                        continue
                    pt = to_px(n, max(t, 1e-9))
                    if first:
                        path.moveTo(pt)
                        first = False
                    else:
                        path.lineTo(pt)
                draw_glow_curve(p, path, plot, c_start, c_end, width=2.5 * s, dark=dark)

            marker_fill = c_end if dark else c_start
            last_k = pts_indexed[-1][0] if pts_indexed else -1
            for k, pt in pts_indexed:
                is_hi = (k == last_k) or (hover_idx is not None and k == hover_idx)
                draw_series_marker(p, pt, 4.0 * s, i, marker_fill, card_bg, dark=dark, highlight=is_hi)
            if pts_indexed:
                endpoints[name] = pts_indexed[-1][1]

        # Crossover pill badges along bottom edge of plot with collision avoidance.
        if crossover_xs:
            badge_right = -1e9
            for cx, cn in sorted(crossover_xs, key=lambda item: item[0]):
                tag = f"N≈{format_compact_n(cn)}"
                bw = fm.horizontalAdvance(tag) + 12 * s
                bh = line_h
                bx = max(plot.left() + 4 * s, min(plot.right() - bw - 4 * s, cx - bw / 2.0))
                by = plot.bottom() - bh - 6 * s
                if bx <= badge_right + 4 * s:
                    continue
                brect = QRectF(bx, by, bw, bh)
                p.setPen(QPen(legend_border, 1.0))
                p.setBrush(legend_bg)
                p.drawRoundedRect(brect, bh / 2.0, bh / 2.0)
                p.setPen(muted)
                p.drawText(brect, Qt.AlignmentFlag.AlignCenter, tag)
                badge_right = brect.right()

        p.restore()

        # Right-edge direct curve callout pills.
        active_callouts = [item for item in callout_items if item[3] in endpoints]
        if active_callouts:
            pill_h = line_h + 4 * s
            raw_ys = [endpoints[item[3]].y() - pill_h / 2.0 for item in active_callouts]
            placed_ys = deoverlap_y(raw_ys, pill_h + 5 * s, plot.top(), max(plot.top(), plot.bottom() - pill_h))
            for (idx, c_start, c_end, name, ctext), py in zip(active_callouts, placed_ys):
                ep = endpoints[name]
                px0 = plot.right() + 12 * s
                cy = py + pill_h / 2.0
                leader_c = QColor(c_end if dark else c_start)
                leader_c.setAlpha(155)
                p.setPen(QPen(leader_c, 1.1 * s))
                p.drawLine(QPointF(ep.x() + 5 * s, ep.y()), QPointF(px0, cy))

                pw = min(callout_gutter - 4 * s, fm.horizontalAdvance(ctext) + 26 * s)
                prect = QRectF(px0, py, max(40.0, pw), pill_h)
                pill_border = QColor(c_end if dark else c_start)
                pill_border.setAlpha(150)
                p.setPen(QPen(pill_border, 1.0))
                p.setBrush(legend_bg)
                p.drawRoundedRect(prect, pill_h / 2.0, pill_h / 2.0)
                draw_series_marker(
                    p,
                    QPointF(prect.left() + 10 * s, cy),
                    3.1 * s,
                    idx,
                    c_end if dark else c_start,
                    legend_bg,
                    dark=False,
                )
                p.setPen(text_c)
                tavail = max(14.0, prect.width() - 22 * s)
                p.drawText(
                    QRectF(prect.left() + 18 * s, prect.top(), tavail, pill_h),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    fm.elidedText(ctext, Qt.TextElideMode.ElideRight, tavail),
                )

        # Glass hover tooltip card near crosshair.
        if hover_idx is not None:
            hx = self._hit_xs[hover_idx]
            rows_tip: list[tuple[int, QColor, str]] = []
            for i, (name, ts) in enumerate(series.items()):
                val = ts[hover_idx] if hover_idx < len(ts) else None
                if val is None:
                    continue
                c_start, c_end = gradient_pair(self.series_color(i, name), self._colors)
                rows_tip.append((i, c_end if dark else c_start, f"{Path(name).name}: {self._fmt(val)}"))
            if rows_tip:
                title_tip = f"N = {r.sizes[hover_idx]:,}"
                tip_w = max(
                    fm.horizontalAdvance(title_tip) + 20 * s,
                    max(fm.horizontalAdvance(txt) + 34 * s for _, _, txt in rows_tip),
                )
                tip_h = 10 * s + line_h * (1 + len(rows_tip))
                tx = hx + 14 * s
                if tx + tip_w > plot.right() - 4 * s:
                    tx = max(plot.left() + 4 * s, hx - tip_w - 14 * s)
                ty = plot.top() + 8 * s
                tip_rect = QRectF(tx, ty, tip_w, tip_h)
                tip_bg = QColor(legend_bg)
                tip_bg.setAlpha(242)
                p.setPen(QPen(axis_c, 1.0))
                p.setBrush(tip_bg)
                p.drawRoundedRect(tip_rect, 8 * s, 8 * s)

                bold_f = p.font()
                bold_f.setWeight(bold_f.Weight.DemiBold)
                p.setFont(bold_f)
                p.setPen(text_c)
                p.drawText(QRectF(tip_rect.left() + 10 * s, tip_rect.top() + 5 * s, tip_w - 20 * s, line_h), Qt.AlignmentFlag.AlignVCenter, title_tip)
                bold_f.setWeight(bold_f.Weight.Normal)
                p.setFont(bold_f)
                ry = tip_rect.top() + 5 * s + line_h
                for idx_s, col_s, txt_s in rows_tip:
                    draw_series_marker(p, QPointF(tip_rect.left() + 14 * s, ry + line_h / 2.0), 3.0 * s, idx_s, col_s, tip_bg, dark=False)
                    p.setPen(text_c)
                    p.drawText(QRectF(tip_rect.left() + 24 * s, ry, tip_w - 30 * s, line_h), Qt.AlignmentFlag.AlignVCenter, txt_s)
                    ry += line_h
        p.end()

    def _legend_text(self, name: str) -> str:
        r = self.result
        label = Path(name).name
        est = self.expected_for(name)
        if self.graph_metric == MEMORY:
            if r is not None and name in r.memory_flat:
                label += "  flat (runtime's own memory)"
            elif r is not None and name in r.memory_fits:
                label += f"  measured {r.memory_fits[name].verdict}"
            if est is not None:
                label += f"  · expected {est.space.label} extra"
            return label
        fit = r.fits.get(name) if r is not None else None
        if fit is not None:
            label += f"  measured {fit.verdict}  R²={fit.best.r2:.3f}" if fit.conclusive else "  measured: inconclusive"
        if est is not None:
            label += f"  · expected {'?' if est.unknown else est.time.label}"
            mark = match_mark(est.model_name(), fit.best.model if fit and fit.conclusive else None)
            if mark:
                label += f" {mark}"
        return label


class _Dot(QWidget):
    """The colour of one curve."""

    def __init__(self, color: QColor, parent: QWidget) -> None:
        super().__init__(parent)
        self._color = color
        self.setFixedSize(10, 10)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._color)
        p.drawEllipse(self.rect())
        p.end()


class ComplexityStudioWidget(QWidget):
    """Choose what to measure, then read how it grows (a tab in the Lab, or a window without a lesson)."""

    def __init__(
        self,
        implementations: Sequence[str],
        *,
        start_study: Callable[[StudySpec, Callable, Callable], None],
        cancel_study: Callable[[], None] = lambda: None,
        color_for: Optional[Callable[[str], QColor]] = None,
        expected_for: Optional[Callable[[str], Optional[Estimate]]] = None,
        show_on_projector: Optional[Callable[[ComplexityChart], None]] = None,
        test_run: Optional[Callable[[Sequence[str], bytes, Callable[[list], None]], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._start = start_study
        self._cancel = cancel_study
        self._expected_for = expected_for or (lambda _p: None)
        self._show_on_projector = show_on_projector
        self.study_result: Optional[StudyResult] = None
        self._suggested_max_n: Optional[int] = None
        self._test_run = test_run
        self._impl_paths: list[str] = list(implementations)
        if color_for is None:
            from ui.file_colors import FileColors

            color_for = FileColors(lambda: list(self._impl_paths)).color
        self._color_for = color_for
        self._rows: dict[str, CardRow] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 10)
        lay.setSpacing(10)
        self.view_stack = QStackedWidget(self)
        lay.addWidget(self.view_stack, 1)
        self.view_stack.addWidget(self._scrolled(self._build_setup()))
        self.view_stack.addWidget(self._scrolled(self._build_results()))
        lay.addLayout(self._build_footer())
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)  # in a window, Enter belongs to the blue one
        self.set_implementations(implementations)
        self._refresh_input_preview()
        self._show_page(0)

    def _build_setup(self) -> QWidget:
        page = QWidget(self.view_stack)
        page.setObjectName("plainPage")
        columns = QHBoxLayout(page)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(10)
        self.versions = VersionCard("Versions to compare", page)
        left.addLayout(field("Versions to compare", self.versions, page))
        self.lbl_setup_note = InfoLine("", "warning", parent=page)
        self.lbl_setup_note.hide()
        left.addWidget(self.lbl_setup_note)
        left.addStretch(1)
        columns.addLayout(left, 1)

        right = QVBoxLayout()
        right.setSpacing(12)
        self.spin_from = self._number(page, 1, 10_000_000, 100, "Smallest input")
        self.spin_to = self._number(page, 2, 10_000_000, 10_000, "Biggest input")
        self.spin_count = self._number(page, 3, 30, 8, "Sizes")
        self.spin_count.setToolTip("How many input sizes are timed between the smallest and the biggest")
        self.spin_runs = self._number(page, 2, 20, 5, "Runs of each")
        self.spin_runs.setToolTip("Each size is timed this many times: the point is the middle one, the bar the middle half")
        for pair in ((self.spin_from, self.spin_to), (self.spin_count, self.spin_runs)):
            line = QHBoxLayout()
            line.setSpacing(12)
            for spin in pair:
                line.addLayout(field(spin.accessibleName(), spin, page), 1)
            right.addLayout(line)
        self.combo_input = QComboBox(page)
        for key, label in INPUT_KINDS.items():
            self.combo_input.addItem(label, key)
        self.combo_input.setAccessibleName("What the input looks like")
        self.combo_input.currentIndexChanged.connect(lambda _i: self._refresh_input_preview())
        right.addLayout(field("What the input looks like", self.combo_input, page))
        self.input_preview = QPlainTextEdit(page)
        self.input_preview.setObjectName("reportText")
        self.input_preview.setReadOnly(True)
        self.input_preview.setFont(chrome.monospace_font())
        self.input_preview.setFixedHeight(78)
        self.input_preview.setAccessibleName("The input for 10 items")
        right.addLayout(field("The input for 10 items", self.input_preview, page))
        self.btn_test = QPushButton("Try with 10 items", page)
        self.btn_test.setToolTip("Run each ticked version once with this input and show what it prints")
        self.btn_test.setVisible(self._test_run is not None)
        self.btn_test.clicked.connect(self.test_small)
        right.addWidget(self.btn_test, 0, Qt.AlignmentFlag.AlignLeft)
        self.test_output = QPlainTextEdit(page)
        self.test_output.setObjectName("reportText")
        self.test_output.setReadOnly(True)
        self.test_output.setFont(chrome.monospace_font())
        self.test_output.setAccessibleName("What each version printed")
        self.test_output.setMinimumHeight(90)
        self.test_output.hide()
        right.addWidget(self.test_output, 1)
        right.addStretch(1)
        columns.addLayout(right, 1)
        return page

    @staticmethod
    def _number(parent: QWidget, low: int, high: int, value: int, name: str) -> QSpinBox:
        spin = QSpinBox(parent)
        spin.setRange(low, high)
        spin.setValue(value)
        spin.setGroupSeparatorShown(True)
        spin.setAccessibleName(name)
        return spin

    def _build_results(self) -> QWidget:
        page = QWidget(self.view_stack)
        page.setObjectName("plainPage")
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.legend = QHBoxLayout()
        self.legend.setSpacing(6)
        top.addLayout(self.legend)
        top.addStretch(1)
        self.btn_apply_n = QPushButton("", page)
        self.btn_apply_n.setObjectName("ghostButton")
        self.btn_apply_n.setVisible(False)
        self.btn_apply_n.setToolTip("Bigger inputs show the curve better than the time a program takes to start")
        self.btn_apply_n.clicked.connect(self._apply_suggested_n)
        top.addWidget(self.btn_apply_n)
        self.btn_time = QPushButton("Time", page)
        self.btn_memory = QPushButton("Memory", page)
        group = QButtonGroup(self)
        for b, metric in ((self.btn_time, TIME), (self.btn_memory, MEMORY)):
            b.setObjectName("ghostButton")
            b.setCheckable(True)
            group.addButton(b)
            b.clicked.connect(lambda _c=False, m=metric: self._on_metric(m))
        self.btn_time.setChecked(True)
        self.btn_log = QPushButton("Log scale", page)
        self.btn_log.setObjectName("ghostButton")
        self.btn_log.setCheckable(True)
        self.btn_log.setToolTip("Both sides grow by tens: straight lines show the power of the growth")
        for b in (self.btn_time, self.btn_memory, self.btn_log):
            top.addWidget(b)
        col.addLayout(top)

        self.chart = ComplexityChart(page)
        self.chart.set_bare(True)
        self.chart.color_for = self._color_for
        self.chart.expected_for = self._expected_for
        self.chart.set_colors(chrome.current_colors())
        self.btn_log.toggled.connect(self.chart.set_log_log)
        col.addWidget(self.chart, 1)
        self.lbl_cross = InfoLine("", "", "trending-up", page)
        col.addWidget(self.lbl_cross)
        self.result_card = ScrollCard("How each version grows", page)
        col.addWidget(self.result_card)

        self.table = QTableWidget(0, 8, page)
        self.table.setObjectName("bareTable")
        self.table.setAccessibleName("All details")
        self.table.setHorizontalHeaderLabels(["Version", "Measured", "R²", "Sure", "From the code", "", "Memory", "Space"])
        self.table.horizontalHeaderItem(1).setToolTip("Measured from these runs: evidence for these sizes, not a proof")
        self.table.horizontalHeaderItem(3).setToolTip(
            "How strongly the runs support the measured curve over the other shapes (AICc weight)")
        self.table.horizontalHeaderItem(4).setToolTip("Big O read from the code without running it")
        self.table.horizontalHeaderItem(7).setToolTip("Extra space read from the code without running it")
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        hh = self.table.horizontalHeader()
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hh.setMinimumSectionSize(28)
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3, 4, 6, 7):  # as wide as their words; the file name gets the rest
            hh.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(5, 28)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.hide()
        col.addWidget(self.table)
        return page

    def _build_footer(self) -> QHBoxLayout:
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.btn_back_setup = QPushButton("Settings", self)
        self.btn_back_setup.setToolTip("Choose the versions, sizes and input")
        self.btn_back_setup.clicked.connect(lambda: self._show_page(0))
        self.btn_export = QPushButton("Export", self)
        menu = QMenu(self.btn_export)
        self.btn_csv = menu.addAction("Spreadsheet (CSV)", self._export_csv)
        self.btn_r = menu.addAction("R script", self._export_r)
        self.btn_r.setToolTip("Draws this graph in R (ggplot2 when installed, plain R otherwise)")
        menu.setToolTipsVisible(True)
        self.btn_export.setMenu(menu)
        self.btn_details = QPushButton("All details", self)
        self.btn_details.setCheckable(True)
        self.btn_details.setToolTip("Show the numbers behind each curve in a table")
        self.btn_details.toggled.connect(self.table.setVisible)
        self.btn_view_results = QPushButton("Last result", self)
        self.btn_view_results.clicked.connect(lambda: self._show_page(1))
        for b in (self.btn_back_setup, self.btn_export, self.btn_details, self.btn_view_results):
            b.setObjectName("ghostButton")
            foot.addWidget(b)
        self.progress = QProgressBar(self)
        self.progress.setTextVisible(False)
        self.progress.setMaximumWidth(180)
        self.progress.setFixedHeight(6)
        foot.addWidget(self.progress)
        foot.addStretch(1)
        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.setObjectName("ghostButton")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_run = QPushButton("Run study", self)
        self.btn_run.clicked.connect(self.run)
        self.btn_projector = QPushButton("Show on projector", self)
        self.btn_projector.setToolTip("Draw this graph full size on the projector")
        self.btn_projector.setEnabled(False)
        self.btn_projector.clicked.connect(self._project)
        for b in (self.btn_cancel, self.btn_run, self.btn_projector):
            foot.addWidget(b)
        for action in (self.btn_csv, self.btn_r):
            action.setEnabled(False)
        return foot

    def _set_running(self, on: bool) -> None:
        self.btn_run.setEnabled(not on)
        self.btn_cancel.setEnabled(on)
        self._sync_footer()

    def _sync_footer(self) -> None:
        """Cancel while a study runs, the rest when there is something to export or show."""
        running, on_results = self.btn_cancel.isEnabled(), self.view_stack.currentIndex() == 1
        there = self.study_result is not None
        self.btn_cancel.setVisible(running)
        self.progress.setVisible(running)
        self.btn_back_setup.setVisible(on_results and not running)
        for b in (self.btn_export, self.btn_details):
            b.setVisible(on_results and there and not running)
        self.btn_view_results.setVisible(there and not on_results)
        projector = on_results and self._show_on_projector is not None
        self.btn_projector.setVisible(projector)
        self.btn_run.setText("Run again" if on_results else "Run study")
        # One blue button: run first, then show the class.
        for button, main in ((self.btn_run, not projector), (self.btn_projector, True)):
            name = "primaryButton" if main else ""
            if button.objectName() != name:
                button.setObjectName(name)
                chrome.repolish((button,))

    def _scrolled(self, page: QWidget) -> QScrollArea:
        """In a window smaller than the page it scrolls; its controls are never squeezed."""
        area = QScrollArea(self.view_stack)
        area.setObjectName("bareScroll")
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidgetResizable(True)
        area.setWidget(page)
        page.setAutoFillBackground(False)
        return area

    def _show_page(self, idx: int) -> None:
        self.view_stack.setCurrentIndex(idx)
        self._sync_footer()

    def _from_code(self, path: str, *, memory: bool = False) -> str:
        est = self._expected_for(path)
        if est is None:
            return ""
        if est.unknown:
            return "The code alone does not show how it grows."
        return f"The code suggests {est.space.label} extra memory." if memory else f"The code suggests {est.time.label}"

    def set_implementations(self, implementations: Sequence[str]) -> None:
        self._impl_paths = list(implementations)
        self.versions.set_versions([(p, self._from_code(p) or "Not measured yet") for p in implementations], most=6)

    def _say(self, text: str, tone: str = "") -> None:
        """On the page the teacher is looking at."""
        self.lbl_cross.say(text, tone)
        self.lbl_cross.setVisible(bool(text))
        self.lbl_setup_note.setText(text)
        self.lbl_setup_note.setVisible(bool(text) and self.view_stack.currentIndex() == 0)

    def _apply_suggested_n(self) -> None:
        if self._suggested_max_n is None:
            return
        self.spin_to.setValue(min(self.spin_to.maximum(), self._suggested_max_n))
        self.btn_apply_n.setVisible(False)
        self._say(f"The biggest input is now {self._suggested_max_n:,}. Press Run again to measure.")

    def _refresh_input_preview(self) -> None:
        data = make_input(10, str(self.combo_input.currentData()), seed=42)
        self.input_preview.setPlainText(data.decode("utf-8", "replace"))

    def test_small(self) -> None:
        if self._test_run is None:
            return
        chosen = self.spec().implementations
        if not chosen:
            self._say("Tick at least one version.")
            return
        self.btn_test.setEnabled(False)
        self.test_output.setVisible(True)
        self.test_output.setPlainText("Running each version once with 10 items…")
        data = make_input(10, str(self.combo_input.currentData()), seed=42)
        try:
            self._test_run(chosen, data, self.show_test_result)
        except AppError as exc:
            self.btn_test.setEnabled(True)
            self.test_output.setPlainText(exc.info.safe_message)

    def show_test_result(self, rows: Sequence[tuple]) -> None:
        self.btn_test.setEnabled(True)
        parts = []
        for path, stdout, stderr, code in rows:
            how = "did not finish" if code is None else "finished" if code == 0 else f"stopped with an error (exit code {code})"
            body = [f"{Path(path).name} {how}", stdout.strip()[:400] or "It printed nothing."]
            if stderr.strip():
                body.append("Errors: " + stderr.strip()[:400])
            parts.append("\n".join(body))
        self.test_output.setPlainText("\n\n".join(parts) if parts else "None of the ticked versions can run.")

    def spec(self) -> StudySpec:
        chosen = tuple(self.versions.checked())
        ns = sizes(self.spin_from.value(), self.spin_to.value(), self.spin_count.value())
        return StudySpec(chosen, tuple(ns), str(self.combo_input.currentData()), repetitions=self.spin_runs.value())

    def run(self) -> None:
        spec = self.spec()
        if not spec.implementations:
            self._say("Tick at least one version.")
            return
        self._show_page(1)
        self._set_running(True)
        self.progress.setRange(0, len(spec.sizes))
        self.progress.setValue(0)
        self._say("Running…")
        try:
            self._start(spec, self._on_progress, self.show_result)
        except AppError as exc:  # e.g. a benchmark is already running: never leave Run disabled
            self._set_running(False)
            self.progress.setValue(0)
            self._say(exc.info.safe_message, "warning")

    def _on_progress(self, done: int, total: int, n: int) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(done)
        if n:
            self._say(f"Timing {n:,} items ({done + 1} of {total})…")

    def _on_metric(self, metric: str) -> None:
        self.chart.set_metric(metric)
        self._fill_rows()
        if self.study_result is not None and getattr(self, "_projected", False):
            self._project()  # keep the projector showing the same graph

    def result_row(self, path: str) -> CardRow:
        return self._rows[path]

    def _fill_rows(self) -> None:
        """The curves' names above the graph and what each one means below it."""
        while self.legend.count():
            old = self.legend.takeAt(0).widget()
            if old is not None:
                old.hide()
                old.deleteLater()
        self.result_card.clear()
        self._rows = {}
        r = self.study_result
        self.result_card.setVisible(r is not None and bool(r.series))
        if r is None:
            return
        for i, path in enumerate(r.series):
            line, text, kind = self._reading(path)
            row = CardRow("file-code", Path(path).name, line, self.result_card.card)
            row.lbl_title.setToolTip(path)
            row.chip = chrome.chip(row, text, kind)
            row.row.addWidget(row.chip)
            self.result_card.add_row(row)
            self._rows[path] = row
            page = self.legend.parentWidget()
            name = QLabel(Path(path).name + (f"  {text.split(',')[0]}" if text.startswith("O(") else ""), page)
            name.setObjectName("bodyText")
            if i:
                self.legend.addSpacing(8)
            self.legend.addWidget(_Dot(self.chart.series_color(i, path), page))
            self.legend.addWidget(name)
        self.result_card.fit(3 * 54 + 12)

    def _reading(self, path: str) -> tuple[str, str, str]:
        """The line, the chip's words and the chip's kind for one version."""
        r = self.study_result
        memory = self.chart.graph_metric == MEMORY
        failure = (getattr(r, "failures", None) or {}).get(path, "")
        fit = (r.memory_fits if memory else r.fits).get(path)
        values = [(n, v) for n, v in zip(r.sizes, (r.memory if memory else r.series).get(path, ())) if v]
        parts = []
        if values:
            n, v = values[-1]
            parts.append(f"{_fmt_bytes(v) if memory else _fmt_ms(v)} at {n:,} items.")
        if failure:
            return failure, "Failed", "chipError"
        if memory and path in r.memory_flat:
            return " ".join([*parts, "Only what the language itself needs."]), "Stays level", "chip"
        if fit is None:
            return " ".join(parts) or "Nothing was measured.", "Not measured", "chip"
        if not fit.conclusive:
            reason = fit.inconclusive_reason
            return " ".join([*parts, f"{reason[0].upper()}{reason[1:]}."]), "Not clear yet", "chip"
        said = self._from_code(path, memory=memory).rstrip(".")
        est = self._expected_for(path)
        if said:
            same = not memory and est is not None and not est.unknown and est.model_name() == fit.best.model
            parts.append(f"{said} too." if same else f"{said}.")
        r2 = fit.best.r2
        quality = "very good fit" if r2 >= 0.98 else "good fit" if r2 >= 0.9 else "rough fit"
        slow = fit.best.model not in ("1", "log n", "n", "n log n")
        return " ".join(parts), f"{fit.display}, {quality}", "chipWarning" if slow else "chipAccent"

    def show_result(self, result: Optional[StudyResult]) -> None:
        self._set_running(False)
        self.study_result = result
        self._show_page(1)
        self.chart.set_result(result)
        sugg_map = getattr(result, "suggested_max_n", None) or {}
        self._suggested_max_n = max(sugg_map.values()) if sugg_map else None
        self.btn_apply_n.setVisible(self._suggested_max_n is not None)
        if self._suggested_max_n is not None:
            self.btn_apply_n.setText(f"Try up to {self._suggested_max_n:,} items")
        self._fill_rows()
        if result is None:
            self._say("The study did not finish. Try again with fewer or smaller sizes.", "error")
            return
        self.btn_csv.setEnabled(bool(result.sizes))
        self.btn_r.setEnabled(bool(result.sizes))
        self.btn_projector.setEnabled(bool(result.sizes))
        self.table.setRowCount(len(result.series))
        for r, name in enumerate(result.series):
            fit = result.fits.get(name)
            est = self._expected_for(name)
            mem_fit = result.memory_fits.get(name)
            if name in result.memory_flat:
                mem = "flat"
            else:
                mem = mem_fit.verdict if mem_fit else "—"
            expected = est.model_name() if (est and not est.unknown) else None
            # Spec 2.7: a flat, indecisive or too-short fit shows "Inconclusive" and its reason,
            # never a Big-O class or a confidence % (it used to say "O(1) · R² 0.000 · Sure 75%").
            usable = fit is not None and fit.conclusive
            mark = match_mark(expected, fit.best.model if usable else None)
            runner = fit.runner_up if fit is not None else None
            if mark == "≠" and usable and not fit.decisive and runner and runner.model == expected:
                mark = "≈"
            sure = ""
            if usable:
                sure = f"{fit.support_of(fit.best.model):.0%}"
            failure = result.failures.get(name, "") if hasattr(result, "failures") else ""
            if fit is None:
                measured = "Failed" if failure else "—"
            else:
                measured = fit.display
            exp_time = "?" if (est is not None and est.unknown) else (est.time.label if est else "—")
            exp_space = "?" if (est is not None and est.unknown) else (est.space.label if est else "—")
            cells = [
                name,
                measured,
                f"{fit.best.r2:.4f}" if usable else "—",
                sure or "—",
                exp_time,
                mark,
                mem,
                exp_space,
            ]
            tips = {
                "✓": "The measured curve matches the Big O read from the code",
                "≈": "The code's Big O is one of the two curves these runs can't tell apart",
                "≠": "The measured curve differs from the code's Big O: start-up cost, small N, "
                "or the input (already sorted?) can hide the growth",
            }
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c == 5 and text in tips:
                    item.setToolTip(tips[text])
                if c == 1 and fit is not None and not fit.conclusive:
                    item.setToolTip(f"Inconclusive: {fit.inconclusive_reason}.")
                if c == 1 and fit is None and failure:
                    item.setToolTip(failure)
                if c in (4, 7) and est is not None and est.unknown:
                    item.setToolTip(est.unknown_reason or "Complex control flow: run the study to measure")
                self.table.setItem(r, c, item)
        self.table.setFixedHeight(self.table.horizontalHeader().sizeHint().height()
                                  + sum(self.table.rowHeight(r) for r in range(self.table.rowCount())) + 16)
        msgs = [f"{Path(c.faster_after).name} overtakes {Path(c.faster_before).name} at about {_round(c.n):,} items."
                for c in result.crossovers]
        msgs += [m if m.endswith((".", "!", "?")) else f"{m}." for m in result.notes]
        if result.cancelled:
            msgs.insert(0, "Cancelled. These are the sizes that were finished.")
        if not msgs and len(result.series) > 1:
            msgs = ["No version overtakes another at these sizes."]
        self._say(" ".join(msgs))

    def _project(self) -> None:
        if self._show_on_projector is not None and self.study_result is not None:
            self._projected = True
            self._show_on_projector(self.chart)

    def csv_text(self) -> str:
        return self.study_result.csv() if self.study_result else ""

    def r_script_text(self, png_path: str = "complexity.png") -> str:
        """The R script for the graph as shown (runtime or memory, linear or log-log)."""
        r = self.study_result
        if r is None:
            return ""
        memory = self.chart.graph_metric == MEMORY
        colors = {}
        if self._color_for is not None:
            colors = {name: self._color_for(name).name() for name in r.series}
        return r_script(
            r.sizes,
            r.memory if memory else r.series,
            r.memory_fits if memory else r.fits,
            spread=None if memory else r.spread,
            colors=colors,
            memory=memory,
            log_log=self.btn_log.isChecked(),
            png_path=png_path,
        )

    def _export_r(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export R script", "complexity.R", "R script (*.R)")
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".r":
            target = target.with_suffix(".R")
        png = target.with_suffix(".png").as_posix()
        try:
            atomic_write_text(target, self.r_script_text(png))
        except (AppError, OSError) as exc:
            msg = exc.info.safe_message if isinstance(exc, AppError) else str(exc)
            self._say(f"Could not save the R script: {msg}")
            return
        self._say(f"Saved {target.name}. Run it in R or RStudio; it draws the graph and saves {Path(png).name}.")

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export spreadsheet", "complexity.csv", "CSV (*.csv)")
        if path:
            try:
                atomic_write_text(Path(path), self.csv_text())
            except (AppError, OSError) as exc:
                msg = exc.info.safe_message if isinstance(exc, AppError) else str(exc)
                self._say(f"Could not save the CSV: {msg}")

    def done(self, code: int) -> None:
        # Cancelling via close stops a study that is still running.
        if self.btn_cancel.isEnabled():
            try:
                self._cancel()
            except Exception:
                _log.debug("cancel on close failed", exc_info=True)


class ComplexityStudioDialog(DialogShell):
    """The same page in its own window, for when no lesson is open."""

    def __init__(
        self,
        implementations: Sequence[str],
        *,
        start_study: Callable[[StudySpec, Callable, Callable], None],
        cancel_study: Callable[[], None] = lambda: None,
        color_for: Optional[Callable[[str], QColor]] = None,
        expected_for: Optional[Callable[[str], Optional[Estimate]]] = None,
        show_on_projector: Optional[Callable[[ComplexityChart], None]] = None,
        test_run: Optional[Callable[[Sequence[str], bytes, Callable[[list], None]], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__("Complexity Studio", "How run time grows as the input gets bigger.", parent=parent)
        self.setModal(False)
        self.studio = ComplexityStudioWidget(
            implementations,
            start_study=start_study,
            cancel_study=cancel_study,
            color_for=color_for,
            expected_for=expected_for,
            show_on_projector=show_on_projector,
            test_run=test_run,
            parent=self,
        )
        self.studio.layout().setContentsMargins(0, 0, 0, 0)
        self.body.addWidget(self.studio, 1)
        self.resize(820, 668)

    def __getattr__(self, name: str):
        return getattr(self.studio, name)

    def done(self, code: int) -> None:
        self.studio.done(code)
        super().done(code)
