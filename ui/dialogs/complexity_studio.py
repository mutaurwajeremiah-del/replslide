"""Empirical Complexity Studio (P2-10): runtime vs N on linear and log-log axes, with
best-fit curves, R², crossover points and CSV export. Logic: application/complexity_service.py."""
from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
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
from ui import chrome

_log = logging.getLogger(__name__)

_SERIES_KEYS = ("accent", "warning", "success", "error", "text-muted", "text")


def _fmt_ms(ns: float) -> str:
    ms = ns / 1e6
    return f"{ms:.3g} ms" if ms >= 0.01 else f"{ns / 1e3:.3g} µs"


class ComplexityChart(QWidget):
    """Runtime vs N: measured points + dashed best-fit curve per implementation."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("benchmarkChart")
        self.setAccessibleName("Runtime against input size chart")
        self.setMinimumSize(420, 260)
        self.result: Optional[StudyResult] = None
        self.log_log = False
        self._colors: dict[str, str] = {}

    def set_colors(self, colors: Mapping[str, str]) -> None:
        self._colors = dict(colors)
        self.update()

    def set_result(self, result: Optional[StudyResult]) -> None:
        self.result = result
        if result is not None:
            parts = [
                f"{Path(name).name}: {result.fits[name].label}, R² {result.fits[name].best.r2:.3f}"
                for name in result.series if name in result.fits
            ]
            self.setAccessibleDescription("; ".join(parts))
        self.update()

    def set_log_log(self, on: bool) -> None:
        self.log_log = bool(on)
        self.update()

    def series_color(self, i: int) -> QColor:
        c = QColor(self._colors.get(_SERIES_KEYS[i % len(_SERIES_KEYS)], ""))
        return c if c.isValid() else self.palette().color(self.foregroundRole())

    def _axes(self):
        r = self.result
        ns = [n for n in (r.sizes if r else []) if n > 0]
        ts = [t for s in (r.series.values() if r else []) for t in s if t]
        if not ns or not ts:
            return None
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

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        muted = QColor(self._colors.get("text-muted", "")) if self._colors.get("text-muted") else self.palette().color(self.foregroundRole())
        plot = QRectF(56, 12, max(10, self.width() - 72), max(10, self.height() - 48))
        p.setPen(QPen(muted, 1))
        p.drawLine(plot.bottomLeft(), plot.bottomRight())
        p.drawLine(plot.bottomLeft(), plot.topLeft())
        axes = self._axes()
        if axes is None or self.result is None:
            p.drawText(plot, Qt.AlignmentFlag.AlignCenter, "Run the study to see runtime against N")
            p.end()
            return
        fx, fy, x0, x1, y0, y1 = axes

        def to_px(n: float, t: float) -> QPointF:
            x = plot.left() + (fx(n) - x0) / (x1 - x0) * plot.width()
            y = plot.bottom() - (fy(t) - y0) / (y1 - y0) * plot.height()
            return QPointF(x, y)

        r = self.result
        p.drawText(QRectF(plot.left(), plot.bottom() + 4, plot.width(), 18), Qt.AlignmentFlag.AlignCenter,
                   "N (log scale)" if self.log_log else "N")
        p.drawText(QRectF(0, plot.top(), 54, 16), Qt.AlignmentFlag.AlignRight, _fmt_ms(10 ** y1 if self.log_log else y1))
        for i, (name, ts) in enumerate(r.series.items()):
            color = self.series_color(i)
            pts = [to_px(n, t) for n, t in zip(r.sizes, ts) if t]
            p.setPen(QPen(color, 2))
            p.setBrush(color)
            for pt in pts:
                p.drawRect(QRectF(pt.x() - 3.0, pt.y() - 3.0, 6.0, 6.0))
            fit = r.fits.get(name)
            if fit is not None:
                pen = QPen(color, 1.5)
                pen.setStyle(Qt.PenStyle.DashLine)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                path = QPainterPath()
                lo, hi = min(r.sizes), max(r.sizes)
                steps = 48
                first = True
                for k in range(steps + 1):
                    n = lo * (hi / lo) ** (k / steps) if lo > 0 else lo + (hi - lo) * k / steps
                    t = fit.best.predict(n)
                    if t <= 0 and self.log_log:
                        continue
                    pt = to_px(n, max(t, 1e-9))
                    if first:
                        path.moveTo(pt)
                        first = False
                    else:
                        path.lineTo(pt)
                p.drawPath(path)
            p.setPen(QPen(color, 1))
            label = f"{Path(name).name}" + (f"  {fit.label}  R²={fit.best.r2:.3f}" if fit else "")
            p.drawText(QPointF(plot.left() + 8, plot.top() + 14 + 16 * i), label)
        p.setPen(QPen(muted, 1, Qt.PenStyle.DotLine))
        for c in r.crossovers:
            if min(r.sizes) <= c.n <= max(r.sizes):
                x = to_px(c.n, max(1e-9, min(t for s in r.series.values() for t in s if t))).x()
                p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        p.end()


class ComplexityStudioDialog(QDialog):
    def __init__(
        self,
        implementations: Sequence[str],
        *,
        start_study: Callable[[StudySpec, Callable, Callable], None],
        cancel_study: Callable[[], None] = lambda: None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Empirical Complexity Studio")
        self.resize(820, 640)
        self._start = start_study
        self._cancel = cancel_study
        self.study_result: Optional[StudyResult] = None
        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        left = QVBoxLayout()
        left.addWidget(QLabel("Implementations", self))
        self.impl_list = QListWidget(self)
        self.impl_list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        for path in implementations:
            it = QListWidgetItem(path)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked)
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
        self.combo_input = QComboBox(self)
        for key, label in INPUT_KINDS.items():
            self.combo_input.addItem(label, key)
        form.addRow("N from", self.spin_from)
        form.addRow("N to", self.spin_to)
        form.addRow("Sizes", self.spin_count)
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
        self.chk_log = QCheckBox("Log-log axes", self)
        self.chk_log.toggled.connect(lambda on: self.chart.set_log_log(on))
        self.btn_csv = QPushButton("Export CSV…", self)
        self.btn_csv.setObjectName("ghostButton")
        self.btn_csv.setEnabled(False)
        self.btn_csv.clicked.connect(self._export_csv)
        self.progress = QProgressBar(self)
        self.progress.setTextVisible(False)
        for w in (self.btn_run, self.btn_cancel, self.chk_log, self.btn_csv):
            row.addWidget(w)
        row.addWidget(self.progress, 1)
        lay.addLayout(row)

        self.chart = ComplexityChart(self)
        self.chart.set_colors(chrome.current_colors())
        lay.addWidget(self.chart, 3)
        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["Implementation", "Best fit", "R²"])
        self.table.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.table, 1)
        self.lbl_cross = QLabel("", self)
        self.lbl_cross.setWordWrap(True)
        self.lbl_cross.setObjectName("captionLabel")
        lay.addWidget(self.lbl_cross)

    def spec(self) -> StudySpec:
        chosen = tuple(
            self.impl_list.item(i).text() for i in range(self.impl_list.count())
            if self.impl_list.item(i).checkState() == Qt.CheckState.Checked
        )
        ns = sizes(self.spin_from.value(), self.spin_to.value(), self.spin_count.value())
        return StudySpec(chosen, tuple(ns), str(self.combo_input.currentData()))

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

    def show_result(self, result: Optional[StudyResult]) -> None:
        self.btn_run.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.study_result = result
        self.chart.set_result(result)
        if result is None:
            self.lbl_cross.setText("The study failed. See the log for details.")
            return
        self.btn_csv.setEnabled(bool(result.sizes))
        self.table.setRowCount(len(result.series))
        for r, name in enumerate(result.series):
            fit = result.fits.get(name)
            self.table.setItem(r, 0, QTableWidgetItem(name))
            self.table.setItem(r, 1, QTableWidgetItem(fit.label if fit else "—"))
            self.table.setItem(r, 2, QTableWidgetItem(f"{fit.best.r2:.4f}" if fit else "—"))
        msgs = [f"{Path(c.faster_after).name} overtakes {Path(c.faster_before).name} at N ≈ {c.n:,.0f}" for c in result.crossovers]
        msgs += result.notes
        if result.cancelled:
            msgs.insert(0, "Cancelled — showing the sizes finished so far.")
        self.lbl_cross.setText("; ".join(msgs) if msgs else "No crossover in this range.")

    def csv_text(self) -> str:
        return self.study_result.csv() if self.study_result else ""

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
