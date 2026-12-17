"""Projector "Output" view: the program's output and @viz animation, drawn at projector size.

The Complexity Studio can also put its graph here ("Show on Projector"); the graph stays
until the next program run prints something, then the output takes over again.

A pixel copy of the bottom panel would stay a thin strip on a wide projector, so this view
paints the output itself: the newest Terminal lines in a large monospace font and, while the
run has @viz frames, the Visualizer's current frame above them. It reads the laptop's
Terminal and Visualizer a few times a second and only while the projector shows it.
"""
from __future__ import annotations

from typing import Mapping, Optional

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QTextDocument
from PySide6.QtWidgets import QSizePolicy, QWidget

from ui import chrome
from ui.widgets.viz_view import VisualizerView, VizCanvas

_POLL_MS = 100
_MAX_LINES = 400  # how far back to look; only what fits is drawn
_LINES_ON_SCREEN = 16  # the font is sized so about this many lines fit when the text fills the view


class _OutputTail(QWidget):
    """The newest lines of the program output, bottom-anchored like a terminal."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("projectorOutputText")
        self.setAccessibleName("Program output")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.lines: list[tuple[str, Optional[QColor]]] = []
        self._bg = QColor("black")
        self._fg = QColor("white")
        self._muted = QColor("gray")
        self.ref_height = 0  # size the font from this height (the whole view) when set
        self.lines_on_screen = _LINES_ON_SCREEN
        self.top_anchored = False  # under the code: lines start at the top, not the bottom
        self._rule = QColor("gray")

    def set_colors(self, colors: Mapping[str, str]) -> None:
        for attr, key in (("_bg", "ed-bg"), ("_fg", "text"), ("_muted", "text-muted"), ("_rule", "border")):
            c = QColor(colors.get(key, ""))
            if c.isValid():
                setattr(self, attr, c)
        self.update()

    def set_lines(self, lines: list[tuple[str, Optional[QColor]]]) -> None:
        if lines != self.lines:
            self.lines = lines
            self.setAccessibleDescription("\n".join(t for t, _c in lines[-self.lines_on_screen:]))
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), self._bg)
        font = chrome.monospace_font()
        px = max(14, int((self.ref_height or self.height()) / (self.lines_on_screen * 1.35)))
        font.setPixelSize(px)
        p.setFont(font)
        fm = QFontMetricsF(font)
        pad = px * 0.8
        if self.top_anchored:  # a rule between the code above and the output
            p.setPen(self._rule)
            p.drawLine(0, 0, self.width(), 0)
        if not self.lines:
            p.setPen(self._muted)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Run the program to show its output here")
            p.end()
            return
        line_h = fm.lineSpacing()
        y = self.height() - pad
        fits = int((self.height() - 2 * pad) // max(1.0, line_h))
        if self.top_anchored and len(self.lines) < fits:
            y = pad + len(self.lines) * line_h  # few lines: right under the code, not at the bottom
        for text, color in reversed(self.lines):
            if y - line_h < 0:
                break
            p.setPen(color if color is not None and color.isValid() else self._fg)
            shown = fm.elidedText(text.expandtabs(4), Qt.TextElideMode.ElideRight, self.width() - 2 * pad)
            p.drawText(QRectF(pad, y - line_h, self.width() - 2 * pad, line_h), Qt.AlignmentFlag.AlignLeft, shown)
            y -= line_h
        p.end()


def tail_lines(doc: QTextDocument, limit: int = _MAX_LINES) -> list[tuple[str, Optional[QColor]]]:
    """The last ``limit`` lines of a console document, each with its stream colour."""
    out: list[tuple[str, Optional[QColor]]] = []
    block = doc.lastBlock()
    while block.isValid() and len(out) < limit:
        color: Optional[QColor] = None
        it = block.begin()
        if not it.atEnd():
            brush = it.fragment().charFormat().foreground()
            if brush.style() != Qt.BrushStyle.NoBrush:
                color = QColor(brush.color())
        out.append((block.text(), color))
        block = block.previous()
    out.reverse()
    while out and not out[-1][0].strip():  # the trailing empty block of a finished line
        out.pop()
    return out


class ProjectorOutputView(QWidget):
    """A Complexity graph, or the Visualizer frame (while the run has one) above the newest
    output lines."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("projectorOutput")
        self.setAccessibleName("Program output on the projector")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.viz = VizCanvas(self)
        self.viz.setObjectName("projectorViz")
        self.viz.setAccessibleName("Visualizer on the projector")
        self.text = _OutputTail(self)
        self._doc: Optional[QTextDocument] = None
        self._visualizer: Optional[VisualizerView] = None
        self._bg = QColor("black")
        self._timer = QTimer(self)
        self._timer.setInterval(_POLL_MS)
        self._timer.timeout.connect(self.refresh)
        self.viz.hide()
        self.chart = None  # a ComplexityChart drawn here at projector size, made on first use
        self.bench_chart = None  # v2.0: a live BenchmarkChart copy (spec 2.7, "present benchmark")
        self._chart_revision = -1

    def set_sources(self, document: QTextDocument, visualizer: Optional[VisualizerView]) -> None:
        self._doc = document
        self._visualizer = visualizer
        self.refresh()

    def set_colors(self, colors: Mapping[str, str]) -> None:
        c = QColor(colors.get("ed-bg", ""))
        if c.isValid():
            self._bg = c
        if self.chart is not None:
            self.chart.set_colors(colors)
        self.viz.set_colors(colors)
        self.text.set_colors(colors)
        self.update()

    @property
    def showing_viz(self) -> bool:
        return not self.viz.isHidden()

    @property
    def showing_chart(self) -> bool:
        return (self.chart is not None and not self.chart.isHidden()) or self.showing_bench

    @property
    def showing_bench(self) -> bool:
        return self.bench_chart is not None and not self.bench_chart.isHidden()

    def show_bench_chart(self, source) -> None:
        """Mirror the Benchmark chart full size; update_bench keeps it live during the run."""
        from ui.widgets.benchmark_chart import BenchmarkChart

        if self.chart is not None:
            self.chart.hide()
        if self.bench_chart is None:
            self.bench_chart = BenchmarkChart(self)
            self.bench_chart.setObjectName("projectorBenchmarkChart")
            self.bench_chart.setMinimumSize(0, 0)
        self.bench_chart.color_for = source.color_for
        self.bench_chart.set_colors(source._colors)
        f = self.bench_chart.font()
        f.setPixelSize(max(14, int(self.height() / 36)))
        self.bench_chart.setFont(f)
        self.bench_chart.update_state(source._state)
        self._chart_revision = self._doc.revision() if self._doc is not None else -1
        self.bench_chart.show()
        self.bench_chart.raise_()
        self._place()

    def update_bench(self, state) -> None:
        if self.showing_bench:
            self.bench_chart.update_state(state)

    def show_chart(self, source) -> None:
        """Draw a copy of a Complexity Studio chart full size, until the next run's output."""
        from ui.dialogs.complexity_studio import ComplexityChart

        if self.bench_chart is not None:
            self.bench_chart.hide()
        if self.chart is None:
            self.chart = ComplexityChart(self)
            self.chart.setObjectName("projectorComplexityChart")
            self.chart.setMinimumSize(0, 0)
        self.chart.copy_settings_from(source)
        self._chart_revision = self._doc.revision() if self._doc is not None else -1
        self.chart.show()
        self.chart.raise_()
        self._place()

    def clear_chart(self) -> None:
        if self.showing_chart:
            for c in (self.chart, self.bench_chart):
                if c is not None:
                    c.hide()
            self._place()

    def refresh(self) -> None:
        if self.showing_chart and self._doc is not None and self._doc.revision() != self._chart_revision:
            self.clear_chart()  # a new run printed: its output takes the projector back
        if self._doc is not None:
            self.text.set_lines(tail_lines(self._doc))
        frame = None
        vis = self._visualizer
        if vis is not None and vis.timeline.frames:
            frame = vis.canvas.frame
        if frame is not None:
            if frame is not self.viz.frame:
                self.viz.set_frame(frame)
            if self.viz.isHidden():
                self.viz.show()
                self._place()
        elif not self.viz.isHidden():
            self.viz.set_frame(None)
            self.viz.hide()
            self._place()

    def set_under_code(self, under: bool) -> None:
        """Code + Output: a few large lines right under the code (2.0.3 live check: sized
        for 16 lines in a third of the screen they were 14 px, pinned to the bottom)."""
        self.text.lines_on_screen = 6 if under else _LINES_ON_SCREEN
        self.text.top_anchored = under
        self.text.update()

    def _place(self) -> None:
        w, h = self.width(), self.height()
        self.text.ref_height = h
        self.viz.scale = max(1.0, h / 360.0)
        if self.bench_chart is not None:
            self.bench_chart.setGeometry(0, 0, w, h)
        if self.chart is not None:
            self.chart.scale = max(1.0, h / 400.0)
            self.chart.setGeometry(0, 0, w, h)
        if self.showing_chart:  # the chart has no background of its own: nothing under it
            self.text.setGeometry(0, 0, 0, 0)
            self.viz.setGeometry(0, 0, 0, 0)
            return
        if self.viz.isHidden():
            self.text.setGeometry(0, 0, w, h)
            return
        viz_h = int(h * 0.68)
        self.viz.setGeometry(0, 0, w, viz_h)
        self.text.setGeometry(0, viz_h, w, h - viz_h)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), self._bg)
        p.end()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._place()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()
        self._place()
        self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._timer.stop()
