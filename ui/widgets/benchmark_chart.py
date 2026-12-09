from __future__ import annotations

from typing import Mapping, Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from contracts.enums import Correctness
from contracts.view_states import BenchmarkRow, BenchmarkViewState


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
        caption_reserve = 22.0 + (len(self._state.warnings) * 18.0)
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
        text = QColor(self._colors.get("text", ""))
        muted = QColor(self._colors.get("text-muted", ""))
        border = QColor(self._colors.get("border", ""))
        accent = QColor(self._colors.get("accent", ""))
        error = QColor(self._colors.get("error", ""))
        surface = QColor(self._colors.get("surface", ""))
        if surface.isValid():
            painter.fillRect(self.rect(), surface)
        self._layout_rows, baseline, plot_width, row_height = self._compute_layout()
        not_timed = self._not_timed_rows()
        if not self._state.rows:
            painter.setPen(muted if muted.isValid() else text)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No results yet.")
            self._draw_caption(painter, muted)
            painter.end()
            return
        pen = QPen(border if border.isValid() else text)
        painter.setPen(pen)
        painter.drawLine(QPointF(baseline, 10.0), QPointF(baseline, max(10.0, float(self.height()) - 24.0)))
        for entry in self._layout_rows:
            row = entry["row"]
            y = float(entry["y"])
            bar_height = max(14.0, min(24.0, row_height * 0.62))
            bar_y = y + (row_height - bar_height) / 2.0
            painter.setPen(text)
            painter.drawText(QRectF(0.0, y, baseline - 8.0, row_height), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, row.implementation_id)
            bar_color = accent
            if self.color_for is not None:
                own = self.color_for(row.implementation_id)
                if own.isValid():
                    bar_color = own
            painter.fillRect(QRectF(baseline, bar_y, float(entry["bar_width"]), bar_height), bar_color)
            painter.setPen(QPen(text if text.isValid() else accent, 1.0))
            painter.drawLine(QPointF(float(entry["x_min"]), y + row_height / 2.0), QPointF(float(entry["x_max"]), y + row_height / 2.0))
            painter.drawLine(QPointF(float(entry["x_min"]), y + row_height / 2.0 - 4.0), QPointF(float(entry["x_min"]), y + row_height / 2.0 + 4.0))
            painter.drawLine(QPointF(float(entry["x_max"]), y + row_height / 2.0 - 4.0), QPointF(float(entry["x_max"]), y + row_height / 2.0 + 4.0))
            painter.setPen(text)
            label_x = max(baseline + float(entry["bar_width"]), float(entry["x_max"])) + 8.0
            painter.drawText(QPointF(label_x, y + row_height * 0.68), _format_ns(row.median_ns))
        y_text = 20.0 + len(self._layout_rows) * row_height
        painter.setPen(QPen(error if error.isValid() else muted))
        for row in not_timed:
            painter.drawText(QPointF(8.0, y_text), f"{row.implementation_id}: not timed")
            y_text += 18.0
        self._draw_caption(painter, muted, y_text)
        painter.end()

    def _draw_caption(self, painter: QPainter, muted: QColor, y_start: Optional[float] = None) -> None:
        y = y_start if y_start is not None else max(18.0, float(self.height()) - 20.0 - len(self._state.warnings) * 18.0)
        painter.setPen(muted)
        if self._state.caption:
            painter.drawText(QPointF(8.0, y), self._state.caption)
            y += 18.0
        for warning in self._state.warnings:
            painter.drawText(QPointF(8.0, y), warning)
            y += 18.0

    def mouseMoveEvent(self, event) -> None:
        position = event.position()
        for entry in self._layout_rows:
            y = float(entry["y"])
            if y <= position.y() <= y + float(entry["height"]):
                row = entry["row"]
                details = (
                    f"{row.implementation_id}: min {_format_ns(row.min_ns)}, median {_format_ns(row.median_ns)}, "
                    f"max {_format_ns(row.max_ns)}, IQR {_format_ns(row.iqr_ns)}"
                )
                self.setToolTip(details)
                QToolTip.showText(event.globalPosition().toPoint(), details, self)
                return
        self.setToolTip("")
        super().mouseMoveEvent(event)
