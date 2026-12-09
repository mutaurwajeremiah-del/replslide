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

import logging
import math
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from application.complexity_service import StudyResult, StudySpec
from contracts.errors import AppError
from core.atomicio import atomic_write_text
from domain.complexity import INPUT_KINDS, sizes
from domain.complexity_estimate import Estimate
from domain.complexity_r import r_script
from ui import chrome
from ui.chart_style import (
    SERIES_DASH_PATTERNS,
    area_fade_gradient,
    draw_series_marker,
    format_compact_n,
    gradient_pair,
    is_dark_surface,
    nice_linear_ticks,
    nice_log_ticks,
    paint_chart_card,
    token_color,
)

_log = logging.getLogger(__name__)

_SERIES_KEYS = ("accent", "warning", "success", "error", "text-muted", "text")

TIME = "time"
MEMORY = "memory"


def _fmt_ms(ns: float) -> str:
    ms = ns / 1e6
    return f"{ms:.3g} ms" if ms >= 0.01 else f"{ns / 1e3:.3g} µs"


def _fmt_bytes(b: float) -> str:
    for unit, size in (("GB", 1 << 30), ("MB", 1 << 20), ("KB", 1 << 10)):
        if b >= size:
            return f"{b / size:.3g} {unit}"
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
        self.setMinimumSize(420, 260)
        self.result: Optional[StudyResult] = None
        self.log_log = False
        self.graph_metric = TIME
        self.scale = 1.0  # text and markers grow with it (the projector draws this chart too)
        self.color_for: Optional[Callable[[str], QColor]] = None
        self.expected_for: Callable[[str], Optional[Estimate]] = lambda _p: None
        self._colors: dict[str, str] = {}

    def set_colors(self, colors: Mapping[str, str]) -> None:
        self._colors = dict(colors)
        self.update()

    def set_result(self, result: Optional[StudyResult]) -> None:
        self.result = result
        if result is not None:
            parts = [
                f"{Path(name).name}: {result.fits[name].verdict}, R² {result.fits[name].best.r2:.3f}, "
                f"{result.fits[name].support_of(result.fits[name].best.model):.0%} support"
                for name in result.series if name in result.fits
            ]
            self.setAccessibleDescription("; ".join(parts))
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
        return c if c.isValid() else self.palette().color(self.foregroundRole())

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
        axis_c = token_color(self._colors, "border-strong", muted)
        grid_c = token_color(self._colors, "chart-grid", muted)
        if not self._colors.get("chart-grid"):
            grid_c.setAlpha(45)
        legend_bg = token_color(self._colors, "chart-legend-bg", card_bg)
        legend_bg.setAlpha(228)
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

        left = max(fm.horizontalAdvance("99 ms") + 16 * s, tick_w + 22 * s)
        top_pad = line_h + 10 * s
        right_pad = 18 * s
        bottom_pad = line_h * 2.1 + 10 * s
        plot = QRectF(
            left,
            top_pad,
            max(10.0, self.width() - left - right_pad),
            max(10.0, self.height() - top_pad - bottom_pad),
        )

        # Header row: metric title on the left, legend/band key on the right.
        y_unit = "Peak memory" if self.graph_metric == MEMORY else "Runtime"
        header_font = p.font()
        header_font.setWeight(header_font.Weight.DemiBold)
        p.setFont(header_font)
        p.setPen(text_c)
        p.drawText(QRectF(14 * s, 5 * s, left + 100 * s, line_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, y_unit)
        header_font.setWeight(header_font.Weight.Normal)
        p.setFont(header_font)

        if axes is None or self.result is None:
            p.setPen(QPen(axis_c, 1.2 * s))
            p.drawLine(plot.bottomLeft(), plot.bottomRight())
            p.drawLine(plot.bottomLeft(), plot.topLeft())
            msg = "Run the study to see runtime against N"
            if self.result is not None and self.graph_metric == MEMORY:
                msg = "No memory measurements for this run"
            p.setPen(muted)
            p.drawText(plot, Qt.AlignmentFlag.AlignCenter, msg)
            p.end()
            return

        def to_px(n: float, t: float) -> QPointF:
            x = plot.left() + (fx(n) - x0) / (x1 - x0) * plot.width()
            y = plot.bottom() - (fy(t) - y0) / (y1 - y0) * plot.height()
            return QPointF(x, y)

        r = self.result
        series, fits = self._data()
        x_lo_v = 10.0 ** x0 if self.log_log else x0
        x_hi_v = 10.0 ** x1 if self.log_log else x1
        x_ticks = nice_log_ticks(x_lo_v, x_hi_v) if self.log_log else nice_linear_ticks(x_lo_v, x_hi_v, target=6)

        has_bars = self.graph_metric == TIME and any(q for sp in r.spread.values() for q in sp)
        key = ("bars: middle half of runs  ·  " if has_bars else "") + "shaded: 95% confidence band"
        p.setPen(muted)
        key_text = fm.elidedText(key, Qt.TextElideMode.ElideLeft, max(40.0, self.width() - left - 100 * s))
        p.drawText(QRectF(left + 70 * s, 5 * s, max(40.0, self.width() - left - 84 * s), line_h), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, key_text)

        # Horizontal gridlines & Y ticks.
        grid_pen = QPen(grid_c, 1.0 * s, Qt.PenStyle.DashLine)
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

        # Vertical gridlines & X ticks (skip overlapping tick labels).
        last_x_right = -1e9
        for xv in x_ticks:
            px = plot.left() + (fx(xv) - x0) / (x1 - x0) * plot.width()
            if plot.left() - 2 <= px <= plot.right() + 2:
                if px > plot.left() + 2 * s:
                    p.setPen(grid_pen)
                    p.drawLine(QPointF(px, plot.top()), QPointF(px, plot.bottom()))
                lbl = format_compact_n(xv)
                tw = fm.horizontalAdvance(lbl) + 8 * s
                if px - tw / 2.0 >= last_x_right + 4 * s:
                    p.setPen(muted)
                    p.drawText(
                        QRectF(px - tw / 2.0, plot.bottom() + 3 * s, tw, line_h),
                        Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                        lbl,
                    )
                    last_x_right = px + tw / 2.0

        # Open L-shaped axes.
        p.setPen(QPen(axis_c, 1.3 * s))
        p.drawLine(plot.bottomLeft(), plot.bottomRight())
        p.drawLine(plot.bottomLeft(), plot.topLeft())

        axis_label = "N (log scale)" if self.log_log else "N"
        p.setPen(text_c)
        p.drawText(
            QRectF(plot.left(), plot.bottom() + line_h + 2 * s, plot.width(), line_h),
            Qt.AlignmentFlag.AlignCenter,
            axis_label,
        )

        legend: list[tuple[int, QColor, QColor, str]] = []
        lo_n, hi_n = min(r.sizes), max(r.sizes)
        steps = 48

        def curve_ns():
            for k in range(steps + 1):
                yield lo_n * (hi_n / lo_n) ** (k / steps) if lo_n > 0 else lo_n + (hi_n - lo_n) * k / steps

        p.save()
        p.setClipRect(plot.adjusted(0, -2 * s, 2 * s, 0))

        # Crossover vertical guides (drawn behind bands, curves, and legend).
        crossover_xs: list[tuple[float, float]] = []
        if self.graph_metric == TIME:
            cross_pen = QPen(axis_c, 1.1 * s, Qt.PenStyle.DotLine)
            for c in r.crossovers:
                if min(r.sizes) <= c.n <= max(r.sizes):
                    cx = plot.left() + (fx(c.n) - x0) / (x1 - x0) * plot.width()
                    p.setPen(cross_pen)
                    p.drawLine(QPointF(cx, plot.top()), QPointF(cx, plot.bottom()))
                    crossover_xs.append((cx, c.n))

        # Pass 1: 95% gradient confidence bands and subtle area glow under each fitted curve.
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
                area_grad = area_fade_gradient(
                    min_cy,
                    plot.bottom(),
                    c_start,
                    dark=dark,
                    top_alpha=24 if dark else 16,
                    bottom_alpha=2,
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
                    top_alpha=60 if dark else 48,
                    bottom_alpha=18 if dark else 14,
                )
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(band_grad)
                p.drawPath(band)

        # Pass 2: error bars, gradient fitted curves, and colorblind-distinct markers.
        for i, (name, ts) in enumerate(series.items()):
            c_start, c_end = gradient_pair(self.series_color(i, name), self._colors)
            pts = [to_px(n, t) for n, t in zip(r.sizes, ts) if t]
            if self.graph_metric == TIME:
                bar_c = QColor(c_start)
                bar_c.setAlpha(205)
                bar_pen = QPen(bar_c, 1.6 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                p.setPen(bar_pen)
                cap = 4.0 * s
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
                line_grad = QLinearGradient(plot.left(), 0.0, plot.right(), 0.0)
                line_grad.setColorAt(0.0, c_start)
                line_grad.setColorAt(1.0, c_end)
                if dark:
                    glow_c = QColor(c_end)
                    glow_c.setAlpha(44)
                    p.setPen(QPen(glow_c, 4.4 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawPath(path)
                pen = QPen(QBrush(line_grad), 2.1 * s, Qt.PenStyle.CustomDashLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                pen.setDashPattern(list(SERIES_DASH_PATTERNS[i % len(SERIES_DASH_PATTERNS)]))
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)

            marker_fill = c_end if dark else c_start
            for pt in pts:
                draw_series_marker(p, pt, 4.0 * s, i, marker_fill, card_bg, dark=dark)
            legend.append((i, c_start, c_end, self._legend_text(name)))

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

        # Frosted legend card in top-left of plot (drawn above curves and crossover lines).
        if legend:
            pad_x = 10 * s
            pad_y = 6 * s
            swatch_w = 20 * s
            gap = 8 * s
            max_text_w = max(fm.horizontalAdvance(label) for _, _, _, label in legend)
            card_w = min(plot.width() - 16 * s, pad_x * 2 + swatch_w + gap + max_text_w + 4 * s)
            card_h = min(plot.height() - 16 * s, pad_y * 2 + len(legend) * line_h)
            card_rect = QRectF(plot.left() + 8 * s, plot.top() + 8 * s, max(40.0, card_w), max(line_h, card_h))
            p.setPen(QPen(legend_border, 1.0))
            p.setBrush(legend_bg)
            p.drawRoundedRect(card_rect, 8 * s, 8 * s)

            p.save()
            p.setClipRect(card_rect.adjusted(2 * s, 2 * s, -2 * s, -2 * s))
            y = card_rect.top() + pad_y
            text_avail = max(20.0, card_rect.width() - pad_x * 2 - swatch_w - gap)
            for idx, c_start, c_end, label in legend:
                sw = QRectF(card_rect.left() + pad_x, y + (line_h - 6 * s) / 2.0, swatch_w, 6 * s)
                sw_grad = QLinearGradient(sw.left(), sw.top(), sw.right(), sw.top())
                sw_grad.setColorAt(0.0, c_start)
                sw_grad.setColorAt(1.0, c_end)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(sw_grad)
                p.drawRoundedRect(sw, 3 * s, 3 * s)
                draw_series_marker(
                    p,
                    sw.center(),
                    3.2 * s,
                    idx,
                    c_end if dark else c_start,
                    legend_bg,
                    dark=False,
                )
                p.setPen(text_c)
                elided = fm.elidedText(label, Qt.TextElideMode.ElideRight, text_avail)
                p.drawText(
                    QRectF(sw.right() + gap, y, text_avail, line_h),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    elided,
                )
                y += line_h
            p.restore()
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
            label += f"  measured {fit.verdict}  R²={fit.best.r2:.3f}"
        if est is not None:
            label += f"  · expected {est.time.label}"
            mark = match_mark(est.model_name(), fit.best.model if fit else None)
            if mark:
                label += f" {mark}"
        return label


class ComplexityStudioDialog(QDialog):
    def __init__(
        self,
        implementations: Sequence[str],
        *,
        start_study: Callable[[StudySpec, Callable, Callable], None],
        cancel_study: Callable[[], None] = lambda: None,
        color_for: Optional[Callable[[str], QColor]] = None,
        expected_for: Optional[Callable[[str], Optional[Estimate]]] = None,
        show_on_projector: Optional[Callable[[ComplexityChart], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Empirical Complexity Studio")
        self.resize(980, 680)
        self._start = start_study
        self._cancel = cancel_study
        self._expected_for = expected_for or (lambda _p: None)
        self._show_on_projector = show_on_projector
        self.study_result: Optional[StudyResult] = None
        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        left = QVBoxLayout()
        left.addWidget(QLabel("Code files to compare", self))
        self.impl_list = QListWidget(self)
        self.impl_list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        for path in implementations:
            est = self._expected_for(path)
            it = QListWidgetItem(path + (f"    expected {est.time.label}" if est else ""))
            it.setData(Qt.ItemDataRole.UserRole, path)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked)
            if color_for is not None:
                it.setForeground(color_for(path))
            self.impl_list.addItem(it)
        left.addWidget(self.impl_list)
        top.addLayout(left, 1)

        form = QFormLayout()
        self.spin_from = QSpinBox(self)
        self.spin_from.setRange(1, 10_000_000)
        self.spin_from.setValue(100)
        self.spin_to = QSpinBox(self)
        self.spin_to.setRange(2, 10_000_000)
        self.spin_to.setValue(10_000)
        self.spin_count = QSpinBox(self)
        self.spin_count.setRange(3, 30)
        self.spin_count.setValue(8)
        self.spin_runs = QSpinBox(self)
        self.spin_runs.setRange(2, 20)
        self.spin_runs.setValue(5)
        self.spin_runs.setToolTip(
            "Each size is timed this many times: the point is the median, the error bar the middle half"
        )
        self.combo_input = QComboBox(self)
        for key, label in INPUT_KINDS.items():
            self.combo_input.addItem(label, key)
        form.addRow("N from", self.spin_from)
        form.addRow("N to", self.spin_to)
        form.addRow("Sizes", self.spin_count)
        form.addRow("Runs per size", self.spin_runs)
        form.addRow("Input (stdin)", self.combo_input)
        top.addLayout(form, 1)
        lay.addLayout(top)

        row = QHBoxLayout()
        self.btn_run = QPushButton("Run Study", self)
        self.btn_run.setObjectName("primaryButton")
        self.btn_run.clicked.connect(self.run)
        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel)
        self.combo_metric = QComboBox(self)
        self.combo_metric.addItem("Runtime", TIME)
        self.combo_metric.addItem("Peak memory", MEMORY)
        self.combo_metric.setAccessibleName("Graph")
        self.combo_metric.currentIndexChanged.connect(lambda _i: self._on_metric())
        self.chk_log = QCheckBox("Log-log axes", self)
        self.chk_log.toggled.connect(lambda on: self.chart.set_log_log(on))
        self.btn_projector = QPushButton("Show on Projector", self)
        self.btn_projector.setToolTip("Draw this graph full size on the projector")
        self.btn_projector.setEnabled(False)
        self.btn_projector.setVisible(show_on_projector is not None)
        self.btn_projector.clicked.connect(self._project)
        self.btn_csv = QPushButton("Export CSV…", self)
        self.btn_csv.setObjectName("ghostButton")
        self.btn_csv.setEnabled(False)
        self.btn_csv.clicked.connect(self._export_csv)
        self.btn_r = QPushButton("Export R script…", self)
        self.btn_r.setObjectName("ghostButton")
        self.btn_r.setToolTip("Save this graph as an R script (ggplot2 when installed, plain R otherwise)")
        self.btn_r.setEnabled(False)
        self.btn_r.clicked.connect(self._export_r)
        self.progress = QProgressBar(self)
        self.progress.setTextVisible(False)
        for w in (
            self.btn_run, self.btn_cancel, self.combo_metric, self.chk_log, self.btn_projector, self.btn_csv, self.btn_r,
        ):
            row.addWidget(w)
        row.addWidget(self.progress, 1)
        lay.addLayout(row)

        self.chart = ComplexityChart(self)
        self.chart.color_for = color_for
        self.chart.expected_for = self._expected_for
        self.chart.set_colors(chrome.current_colors())
        lay.addWidget(self.chart, 3)
        self.table = QTableWidget(0, 8, self)
        self.table.setHorizontalHeaderLabels(
            ["File", "Measured time", "R²", "Sure", "Expected time (code)", "", "Measured memory", "Expected extra space"]
        )
        self.table.horizontalHeaderItem(3).setToolTip(
            "How strongly the runs support the measured curve over the other shapes (AICc weight)"
        )
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._color_for = color_for
        lay.addWidget(self.table, 1)
        self.lbl_cross = QLabel("", self)
        self.lbl_cross.setWordWrap(True)
        self.lbl_cross.setObjectName("captionLabel")
        lay.addWidget(self.lbl_cross)

    def spec(self) -> StudySpec:
        chosen = tuple(
            str(self.impl_list.item(i).data(Qt.ItemDataRole.UserRole) or self.impl_list.item(i).text())
            for i in range(self.impl_list.count())
            if self.impl_list.item(i).checkState() == Qt.CheckState.Checked
        )
        ns = sizes(self.spin_from.value(), self.spin_to.value(), self.spin_count.value())
        return StudySpec(chosen, tuple(ns), str(self.combo_input.currentData()), repetitions=self.spin_runs.value())

    def run(self) -> None:
        spec = self.spec()
        if not spec.implementations:
            self.lbl_cross.setText("Tick at least one implementation.")
            return
        self.btn_run.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.progress.setRange(0, len(spec.sizes))
        self.progress.setValue(0)
        self.lbl_cross.setText("Running…")
        try:
            self._start(spec, self._on_progress, self.show_result)
        except AppError as exc:  # e.g. a benchmark is already running: never leave Run disabled
            self.btn_run.setEnabled(True)
            self.btn_cancel.setEnabled(False)
            self.progress.setValue(0)
            self.lbl_cross.setText(exc.info.safe_message)

    def _on_progress(self, done: int, total: int, n: int) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(done)
        if n:
            self.lbl_cross.setText(f"Timing N = {n:,} ({done + 1} of {total})…")

    def _on_metric(self) -> None:
        self.chart.set_metric(str(self.combo_metric.currentData()))
        if self.study_result is not None and self._show_on_projector is not None and getattr(self, "_projected", False):
            self._project()  # keep the projector showing the same graph

    def show_result(self, result: Optional[StudyResult]) -> None:
        self.btn_run.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.study_result = result
        self.chart.set_result(result)
        if result is None:
            self.lbl_cross.setText("The study failed. See the log for details.")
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
            expected = est.model_name() if est else None
            mark = match_mark(expected, fit.best.model if fit else None)
            runner = fit.runner_up if fit is not None else None
            if mark == "≠" and fit is not None and not fit.decisive and runner and runner.model == expected:
                mark = "≈"
            sure = ""
            if fit is not None:
                sure = f"{fit.support_of(fit.best.model):.0%}"
                if not fit.decisive and runner is not None:
                    sure += f" (vs {fit.support_of(runner.model):.0%})"
            cells = [
                name,
                fit.verdict if fit else "—",
                f"{fit.best.r2:.4f}" if fit else "—",
                sure or "—",
                est.time.label if est else "—",
                mark,
                mem,
                est.space.label if est else "—",
            ]
            tips = {
                "✓": "The measured curve matches the Big O read from the code",
                "≈": "The code's Big O is one of the two curves these runs can't tell apart",
                "≠": "The measured curve differs from the code's Big O: start-up cost, small N, "
                "or the input (already sorted?) can hide the growth",
            }
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c == 0 and self._color_for is not None:
                    item.setForeground(self._color_for(name))
                if c == 5 and text in tips:
                    item.setToolTip(tips[text])
                self.table.setItem(r, c, item)
        msgs = [f"{Path(c.faster_after).name} overtakes {Path(c.faster_before).name} at N ≈ {c.n:,.0f}" for c in result.crossovers]
        msgs += result.notes
        if result.cancelled:
            msgs.insert(0, "Cancelled — showing the sizes finished so far.")
        self.lbl_cross.setText("; ".join(msgs) if msgs else "No crossover in this range.")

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
            log_log=self.chk_log.isChecked(),
            png_path=png_path,
        )

    def _export_r(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export R Script", "complexity.R", "R script (*.R)")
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
            self.lbl_cross.setText(f"Could not save the R script: {msg}")
            return
        self.lbl_cross.setText(f"Saved {target.name}. Run it in R or RStudio; it draws the graph and saves {Path(png).name}.")

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Complexity CSV", "complexity.csv", "CSV (*.csv)")
        if path:
            try:
                atomic_write_text(Path(path), self.csv_text())
            except (AppError, OSError) as exc:
                msg = exc.info.safe_message if isinstance(exc, AppError) else str(exc)
                self.lbl_cross.setText(f"Could not save the CSV: {msg}")

    def done(self, code: int) -> None:
        # Closing the (non-modal) dialog stops a study that is still running.
        if self.btn_cancel.isEnabled():
            try:
                self._cancel()
            except Exception:
                _log.debug("cancel on close failed", exc_info=True)
        super().done(code)
