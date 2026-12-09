from __future__ import annotations

from typing import Mapping, Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from contracts.enums import Correctness
from contracts.view_states import BenchmarkRow, BenchmarkViewState
from ui.chart_style import (
    gradient_pair,
    horizontal_bar_gradient,
    is_dark_surface,
    paint_chart_card,
    rounded_right_bar_path,
    token_color,
)


def _format_ns(value: Optional[int]) -> str:
    """Format a timing with the same unit thresholds as the benchmark table."""
    if value is None:
        return "—"
    if value < 1_000:
        return f"{value} ns"
    if value < 1_000_000:
        return f"{value / 1_000:.1f} µs"
    if value < 1_000_000_000:
        return f"{value / 1_000_000:.2f} ms"
    return f"{value / 1_000_000_000:.3f} s"


class BenchmarkChart(QWidget):
    """Accessible horizontal median chart with zero baseline and range whiskers."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("benchmarkChart")
        self.setAccessibleName("Benchmark results chart")
        self.setMouseTracking(True)
        self._state = BenchmarkViewState()
        self._colors: dict[str, str] = {}
        self._layout_rows: list[dict[str, object]] = []
        self._hover_index: int = -1
        self.setMinimumHeight(100)
        # Each file's own colour (shared with the Complexity Studio and projector caption).
        self.color_for = None

    def update_state(self, state: BenchmarkViewState) -> None:
        """Replace benchmark data and refresh the screen-reader description."""
        self._state = state
        timed_count = len(self._timed_rows())
        untimed_count = len(self._not_timed_rows())
        needed = 20 + timed_count * 14 + untimed_count * 18 + 22 + len(state.warnings) * 18
        self.setMinimumHeight(max(100, needed))
        self.setAccessibleDescription(self.accessible_summary())
        self.update()

    def set_colors(self, colors: Mapping[str, str]) -> None:
        """Apply token colors for bars, labels, separators, and warnings."""
        self._colors = {str(key): str(value) for key, value in colors.items()}
        self.update()

    def accessible_summary(self) -> str:
        """Describe timed implementations and count rows that were not timed."""
        timed = [row for row in self._state.rows if row.median_ns is not None and row.correctness is not Correctness.FAILED]
        not_timed = len(self._state.rows) - len(timed)
        if timed:
            entries = ", ".join(f"{row.implementation_id} {_format_ns(row.median_ns)}" for row in timed)
            summary = f"Benchmark: {entries}."
        else:
            summary = "No benchmark results yet."
        if not_timed:
            noun = "implementation" if not_timed == 1 else "implementations"
            summary += f" {not_timed} {noun} not timed."
        return summary

    def _timed_rows(self) -> list[BenchmarkRow]:
        return [row for row in self._state.rows if row.median_ns is not None and row.correctness is not Correctness.FAILED]

    def _not_timed_rows(self) -> list[BenchmarkRow]:
        return [row for row in self._state.rows if row.median_ns is None or row.correctness is Correctness.FAILED]

    def _compute_layout(self) -> tuple[list[dict[str, object]], float, float, float]:
        rows = self._timed_rows()
        not_timed = self._not_timed_rows()
        left = 140.0
        right = 100.0
        caption_reserve = 28.0 + (len(self._state.warnings) * 18.0)
        untimed_reserve = len(not_timed) * 18.0
        top = 20.0
        available_height = max(14.0 * len(rows), float(self.height()) - top - caption_reserve - untimed_reserve)
        row_height = max(14.0, available_height / max(1, len(rows)))
        plot_width = max(1.0, float(self.width()) - left - right)
        # Scale to the longest whisker, not just the longest median, so a max-time cap
        # never runs into the value label gutter on the right.
        largest = float(max((max(row.median_ns or 0, row.max_ns or 0) for row in rows), default=0))
        baseline = left
        result: list[dict[str, object]] = []
        for index, row in enumerate(rows):
            y = top + index * row_height
            width = plot_width * (float(row.median_ns or 0) / largest) if largest > 0 else 0.0
            low = plot_width * (float(row.min_ns) / largest) if largest > 0 and row.min_ns is not None else width
            high = plot_width * (float(row.max_ns) / largest) if largest > 0 and row.max_ns is not None else width
            result.append({"row": row, "id": row.implementation_id, "median_ns": row.median_ns, "baseline": baseline, "bar_width": width, "x_min": baseline + low, "x_max": baseline + high, "y": y, "height": row_height})
        return result, baseline, plot_width, row_height

    def paintEvent(self, event) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        text = token_color(self._colors, "text", self.palette().color(self.foregroundRole()))
        muted = token_color(self._colors, "text-muted", text)
        border = token_color(self._colors, "border-strong", token_color(self._colors, "border", muted))
        accent = token_color(self._colors, "accent", self.palette().color(self.palette().ColorRole.Highlight))
        error = token_color(self._colors, "error", muted)
        card_bg = paint_chart_card(
            painter,
            QRectF(self.rect()),
            self._colors,
            self.palette().color(self.backgroundRole()),
            radius=10.0,
        )
        dark = is_dark_surface(self._colors, card_bg)
        grid_c = token_color(self._colors, "chart-grid", muted)
        if not self._colors.get("chart-grid"):
            grid_c.setAlpha(45)
        track_c = token_color(
            self._colors,
            "chart-track",
            card_bg.lighter(125) if dark else card_bg.darker(106),
        )
        track_c.setAlpha(155)
        hover_c = QColor(accent)
        hover_c.setAlpha(24 if dark else 16)

        self._layout_rows, baseline, plot_width, row_height = self._compute_layout()
        not_timed = self._not_timed_rows()
        if not self._state.rows:
            painter.setPen(muted)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No results yet.")
            self._draw_caption(painter, muted)
            painter.end()
            return

        rows = self._timed_rows()
        largest = float(max((max(row.median_ns or 0, row.max_ns or 0) for row in rows), default=0))
        plot_bottom = max(24.0, 18.0 + len(self._layout_rows) * row_height)

        # Subtle vertical gridlines & compact scale labels at top.
        if largest > 0.0 and plot_width > 40.0:
            fm = QFontMetricsF(painter.font())
            grid_pen = QPen(grid_c, 1.0, Qt.PenStyle.DashLine)
            small_font = painter.font()
            small_font.setPointSizeF(max(8.0, small_font.pointSizeF() - 1.5) if small_font.pointSizeF() > 0 else 9.0)
            orig_font = painter.font()
            for frac in (0.25, 0.5, 0.75, 1.0):
                gx = baseline + plot_width * frac
                painter.setPen(grid_pen)
                painter.drawLine(QPointF(gx, 18.0), QPointF(gx, plot_bottom))
                painter.setFont(small_font)
                painter.setPen(muted)
                lbl = _format_ns(int(round(largest * frac)))
                lw = fm.horizontalAdvance(lbl) + 8.0
                painter.drawText(QRectF(gx - lw / 2.0, 2.0, lw, 15.0), Qt.AlignmentFlag.AlignCenter, lbl)
            painter.setFont(orig_font)

        # Zero baseline.
        painter.setPen(QPen(border, 1.2))
        painter.drawLine(QPointF(baseline, 16.0), QPointF(baseline, plot_bottom))

        fm = QFontMetricsF(painter.font())
        for idx, entry in enumerate(self._layout_rows):
            row = entry["row"]
            y = float(entry["y"])
            bar_height = max(12.0, min(22.0, row_height * 0.62))
            bar_y = y + (row_height - bar_height) / 2.0
            bar_w = float(entry["bar_width"])
            cy = y + row_height / 2.0

            if idx == self._hover_index:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(hover_c)
                painter.drawRoundedRect(QRectF(6.0, y + 1.0, float(self.width()) - 12.0, row_height - 2.0), 6.0, 6.0)

            bar_color = accent
            if self.color_for is not None:
                own = self.color_for(row.implementation_id)
                if own.isValid():
                    bar_color = own
            c_start, c_end = gradient_pair(bar_color, self._colors)

            # Left indicator dot + implementation name.
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(c_end if dark else c_start)
            painter.drawEllipse(QPointF(14.0, cy), 3.5, 3.5)
            painter.setPen(text)
            name_rect = QRectF(22.0, y, baseline - 30.0, row_height)
            name_txt = fm.elidedText(row.implementation_id, Qt.TextElideMode.ElideMiddle, name_rect.width())
            painter.drawText(name_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, name_txt)

            # Background track capsule.
            rad = min(6.0, bar_height * 0.4)
            track_rect = QRectF(baseline, bar_y, plot_width, bar_height)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(track_c)
            painter.drawPath(rounded_right_bar_path(track_rect, rad))

            # Gradient value bar.
            if bar_w > 0.5:
                bar_rect = QRectF(baseline, bar_y, max(2.0, bar_w), bar_height)
                bar_path = rounded_right_bar_path(bar_rect, min(rad, bar_rect.width() * 0.5))
                painter.setBrush(horizontal_bar_gradient(bar_rect, c_start, c_end, dark=dark))
                painter.drawPath(bar_path)

            # Haloed range whisker (min..max) so it remains crisp over the gradient bar.
            x_min = float(entry["x_min"])
            x_max = float(entry["x_max"])
            if x_max > x_min + 0.5:
                halo_c = QColor(card_bg)
                halo_c.setAlpha(185)
                painter.setPen(QPen(halo_c, 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(QPointF(x_min, cy), QPointF(x_max, cy))
                painter.drawLine(QPointF(x_min, cy - 4.0), QPointF(x_min, cy + 4.0))
                painter.drawLine(QPointF(x_max, cy - 4.0), QPointF(x_max, cy + 4.0))

                painter.setPen(QPen(text, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(QPointF(x_min, cy), QPointF(x_max, cy))
                painter.drawLine(QPointF(x_min, cy - 4.0), QPointF(x_min, cy + 4.0))
                painter.drawLine(QPointF(x_max, cy - 4.0), QPointF(x_max, cy + 4.0))

            painter.setPen(text)
            label_x = max(baseline + bar_w, x_max) + 8.0
            painter.drawText(
                QRectF(label_x, y, max(40.0, float(self.width()) - label_x - 8.0), row_height),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                _format_ns(row.median_ns),
            )

        y_text = 22.0 + len(self._layout_rows) * row_height
        painter.setPen(QPen(error))
        for row in not_timed:
            painter.drawText(QRectF(12.0, y_text, max(40.0, float(self.width()) - 24.0), 18.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, f"{row.implementation_id}: not timed")
            y_text += 18.0
        self._draw_caption(painter, muted, y_text)
        painter.end()

    def _draw_caption(self, painter: QPainter, muted: QColor, y_start: Optional[float] = None) -> None:
        y = y_start if y_start is not None else max(4.0, float(self.height()) - 24.0 - len(self._state.warnings) * 18.0)
        painter.setPen(muted)
        if self._state.caption:
            painter.drawText(QRectF(12.0, y, max(40.0, float(self.width()) - 24.0), 18.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._state.caption)
            y += 18.0
        for warning in self._state.warnings:
            painter.drawText(QRectF(12.0, y, max(40.0, float(self.width()) - 24.0), 18.0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, warning)
            y += 18.0

    def mouseMoveEvent(self, event) -> None:
        position = event.position()
        new_hover = -1
        for idx, entry in enumerate(self._layout_rows):
            y = float(entry["y"])
            if y <= position.y() <= y + float(entry["height"]):
                new_hover = idx
                row = entry["row"]
                details = (
                    f"{row.implementation_id}: min {_format_ns(row.min_ns)}, median {_format_ns(row.median_ns)}, "
                    f"max {_format_ns(row.max_ns)}, IQR {_format_ns(row.iqr_ns)}"
                )
                if self._hover_index != new_hover:
                    self._hover_index = new_hover
                    self.update()
                self.setToolTip(details)
                QToolTip.showText(event.globalPosition().toPoint(), details, self)
                return
        if self._hover_index != -1:
            self._hover_index = -1
            self.update()
        self.setToolTip("")
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_index != -1:
            self._hover_index = -1
            self.update()
        super().leaveEvent(event)
