"""@viz Visualizer strip (P2-11): animates bars, pointers and a stack from program output."""
from __future__ import annotations

from typing import Mapping, Optional

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QVBoxLayout, QWidget

from domain.viz import VizFrame, VizTimeline
from ui import chrome


class VizCanvas(QWidget):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("benchmarkChart")
        self.setAccessibleName("Visualizer")
        self.setMinimumHeight(120)
        self.frame: Optional[VizFrame] = None
        self._colors: dict[str, str] = {}
        self.scale = 1.0  # text and spacing grow with it (the projector's Output view)

    def set_colors(self, colors: Mapping[str, str]) -> None:
        self._colors = dict(colors)
        self.update()

    def set_frame(self, frame: Optional[VizFrame]) -> None:
        self.frame = frame
        if frame is not None:
            desc = f"Array {list(frame.array)}" if frame.array else ""
            if frame.stack:
                desc += f"; stack {list(frame.stack)}"
            self.setAccessibleDescription(desc)
        self.update()

    def _c(self, key: str) -> QColor:
        c = QColor(self._colors.get(key, ""))
        return c if c.isValid() else self.palette().color(self.foregroundRole())

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        s = max(1.0, float(self.scale))
        if s > 1.0:
            font = p.font()
            font.setPixelSize(int(12 * s))
            p.setFont(font)
        f = self.frame
        muted = self._c("text-muted")
        if f is None:
            p.setPen(muted)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Print lines such as  @viz array [5,2,9,1]  to animate them here")
            p.end()
            return
        stack_w = 90 * s if f.stack else 0
        area = QRectF(12 * s, 22 * s, max(10, self.width() - 24 * s - stack_w), max(10, self.height() - 56 * s))
        if f.label:
            p.setPen(self._c("text"))
            p.drawText(QRectF(12 * s, 2 * s, self.width() - 24 * s, 18 * s), Qt.AlignmentFlag.AlignLeft, f.label)
        if f.array:
            n = len(f.array)
            hi = max(1.0, max(abs(float(v)) for v in f.array))
            slot = area.width() / n
            bar_w = max(2.0, slot * 0.72)
            for i, v in enumerate(f.array):
                h = max(2.0, abs(float(v)) / hi * area.height())
                x = area.left() + i * slot + (slot - bar_w) / 2
                key = "accent"
                if i in f.swap:
                    key = "error"
                elif i in f.cmp:
                    key = "warning"
                elif i in f.mark:
                    key = "success"
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(self._c(key))
                p.drawRoundedRect(QRectF(x, area.bottom() - h, bar_w, h), 3, 3)
                if slot >= 18 * s:
                    p.setPen(self._c("text"))
                    p.drawText(
                        QRectF(x - 4 * s, area.bottom() - h - 16 * s, bar_w + 8 * s, 14 * s),
                        Qt.AlignmentFlag.AlignCenter,
                        f"{v:g}",
                    )
            p.setPen(self._c("text"))
            for name, idx in f.pointers:
                if 0 <= idx < n:
                    cx = area.left() + idx * slot + slot / 2
                    p.drawText(QRectF(cx - 30 * s, area.bottom() + 4 * s, 60 * s, 16 * s), Qt.AlignmentFlag.AlignCenter, f"↑{name}")
        if f.stack:
            p.setPen(QPen(muted, 1))
            box_h = min(22.0 * s, (self.height() - 30 * s) / max(1, len(f.stack)))
            x = self.width() - stack_w + 8 * s
            for k, v in enumerate(f.stack):
                y = self.height() - 12 * s - (k + 1) * box_h
                p.setBrush(self._c("surface-sunken") if k < len(f.stack) - 1 else self._c("accent"))
                p.drawRect(QRectF(x, y, stack_w - 20 * s, box_h - 2))
                p.setPen(self._c("text"))
                p.drawText(QRectF(x, y, stack_w - 20 * s, box_h - 2), Qt.AlignmentFlag.AlignCenter, f"{v:g}")
                p.setPen(QPen(muted, 1))
            p.drawText(QRectF(x, 2 * s, stack_w - 20 * s, 16 * s), Qt.AlignmentFlag.AlignCenter, "stack")
        p.end()


class VisualizerView(QWidget):
    """Play / Step Back / Step Forward over the frames of the current run."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.timeline = VizTimeline()
        self.index = -1
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        bar = QHBoxLayout()
        self.btn_back = chrome.tool_button(self, icon="chevron-left", tip="Step back")
        self.btn_play = chrome.tool_button(self, icon="play", tip="Play / pause", checkable=True)
        self.btn_fwd = chrome.tool_button(self, icon="chevron-right", tip="Step forward")
        self.lbl_pos = QLabel("No frames", self)
        self.lbl_pos.setObjectName("captionLabel")
        self.speed = QSlider(Qt.Orientation.Horizontal, self)
        self.speed.setRange(50, 1500)
        self.speed.setValue(400)
        self.speed.setInvertedAppearance(True)
        self.speed.setToolTip("Speed")
        self.speed.setAccessibleName("Animation speed")
        self.speed.setMaximumWidth(140)
        self.lbl_err = QLabel("", self)
        self.lbl_err.setObjectName("captionLabel")
        for w in (self.btn_back, self.btn_play, self.btn_fwd, self.lbl_pos):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(self.lbl_err)
        bar.addWidget(self.speed)
        lay.addLayout(bar)
        self.canvas = VizCanvas(self)
        lay.addWidget(self.canvas, 1)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self.btn_back.clicked.connect(lambda: self.step(-1))
        self.btn_fwd.clicked.connect(lambda: self.step(1))
        self.btn_play.toggled.connect(self.set_playing)
        self.speed.valueChanged.connect(lambda v: self._timer.setInterval(int(v)))
        self._timer.setInterval(self.speed.value())
        self._follow = True  # jump to newest frame while a run streams, unless stepping

    def set_colors(self, colors: Mapping[str, str]) -> None:
        self.canvas.set_colors(colors)

    def reset(self) -> None:
        self.timeline.clear()
        self.index = -1
        self._follow = True
        self.set_playing(False)
        self._show()

    def feed(self, line: str) -> None:
        if self.timeline.feed(line) is not None and self._follow and not self._timer.isActive():
            self.index = len(self.timeline.frames) - 1
        self._show()

    def step(self, delta: int) -> None:
        frames = self.timeline.frames
        if not frames:
            return
        self._follow = False
        self.index = max(0, min(len(frames) - 1, self.index + delta))
        self._show()

    def set_playing(self, on: bool) -> None:
        if on and self.timeline.frames:
            self._follow = False
            if self.index >= len(self.timeline.frames) - 1:
                self.index = 0
            self._timer.start()
        else:
            self._timer.stop()
        if self.btn_play.isChecked() != (on and bool(self.timeline.frames)):
            self.btn_play.blockSignals(True)
            self.btn_play.setChecked(on and bool(self.timeline.frames))
            self.btn_play.blockSignals(False)
        chrome.decorate(self.btn_play, "pause" if self._timer.isActive() else "play")

    def _tick(self) -> None:
        if self.index >= len(self.timeline.frames) - 1:
            self.set_playing(False)
            return
        self.index += 1
        self._show()

    def _show(self) -> None:
        frames = self.timeline.frames
        frame = frames[self.index] if 0 <= self.index < len(frames) else None
        self.canvas.set_frame(frame)
        self.lbl_pos.setText(f"Frame {self.index + 1} of {len(frames)}" if frames else "No frames")
        self.btn_back.setEnabled(self.index > 0)
        self.btn_fwd.setEnabled(0 <= self.index < len(frames) - 1)
        errs = self.timeline.errors
        self.lbl_err.setText(f"{len(errs)} @viz line(s) ignored" if errs else "")
        self.lbl_err.setToolTip("\n".join(errs[:10]))
