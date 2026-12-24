"""@viz Visualizer strip (P2-11): animates bars, pointers and a stack from program output."""
from __future__ import annotations

from typing import Mapping, Optional

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout, QWidget

from domain.viz import VizFrame, VizTimeline
from ui import chrome
from ui.chart_style import (
    gradient_pair,
    is_dark_surface,
    paint_chart_card,
    rounded_top_bar_path,
    token_color,
    vertical_bar_gradient,
)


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
        return token_color(self._colors, key, self.palette().color(self.foregroundRole()))

    def _state_pair(self, state: str) -> tuple[QColor, QColor]:
        tok_map = {
            "swap": ("viz-swap", "viz-swap-end", "error"),
            "cmp": ("viz-cmp", "viz-cmp-end", "warning"),
            "mark": ("viz-mark", "viz-mark-end", "success"),
            "default": ("viz-default", "viz-default-end", "accent"),
        }
        start_k, end_k, fallback_k = tok_map[state]
        if start_k in self._colors:
            base = self._c(start_k)
            return gradient_pair(base, self._colors, end_key=end_k)
        return gradient_pair(self._c(fallback_k), self._colors)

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
        on_accent = token_color(self._colors, "on-accent", text_c)
        border_c = token_color(self._colors, "border", muted)
        grid_c = token_color(self._colors, "chart-grid", muted)
        if not self._colors.get("chart-grid"):
            grid_c.setAlpha(45)
        track_c = token_color(
            self._colors,
            "chart-track",
            card_bg.lighter(125) if dark else card_bg.darker(106),
        )
        track_c.setAlpha(160)
        pill_bg = token_color(self._colors, "chart-legend-bg", card_bg)
        pill_bg.setAlpha(225)

        f = self.frame
        if f is None:
            p.setPen(muted)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Print lines such as  @viz array [5,2,9,1]  to animate them here")
            p.end()
            return

        # Header row: frame label on the left, active state key on the right.
        if f.label:
            hdr_font = p.font()
            hdr_font.setWeight(hdr_font.Weight.DemiBold)
            p.setFont(hdr_font)
            p.setPen(text_c)
            p.drawText(QRectF(14 * s, 5 * s, self.width() * 0.55, line_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f.label)
            hdr_font.setWeight(hdr_font.Weight.Normal)
            p.setFont(hdr_font)

        active_states: list[tuple[str, str]] = []
        if f.swap:
            active_states.append(("swap", "Swap"))
        if f.cmp:
            active_states.append(("cmp", "Compare"))
        if f.mark:
            active_states.append(("mark", "Sorted"))
        if active_states:
            kx = self.width() - (106 * s if f.stack else 14 * s)
            for st_key, st_lbl in reversed(active_states):
                lw = fm.horizontalAdvance(st_lbl)
                sw = 11 * s
                kx -= lw + sw + 14 * s
                if kx < self.width() * 0.45 and f.label:
                    break
                c0, c1 = self._state_pair(st_key)
                sw_rect = QRectF(kx, 5 * s + (line_h - sw) / 2.0, sw, sw)
                g = QLinearGradient(sw_rect.left(), sw_rect.bottom(), sw_rect.right(), sw_rect.top())
                g.setColorAt(0.0, c0)
                g.setColorAt(1.0, c1)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(g)
                p.drawRoundedRect(sw_rect, 3 * s, 3 * s)
                if st_key == "swap":
                    hatch = QColor(on_accent)
                    hatch.setAlpha(150)
                    p.setPen(QPen(hatch, 1.2 * s))
                    p.drawLine(QPointF(sw_rect.left() + 2 * s, sw_rect.bottom() - 2 * s), QPointF(sw_rect.right() - 2 * s, sw_rect.top() + 2 * s))
                elif st_key == "cmp":
                    p.setPen(QPen(c1.lighter(130), 1.2 * s, Qt.PenStyle.DashLine))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRoundedRect(sw_rect, 3 * s, 3 * s)
                elif st_key == "mark":
                    p.setPen(QPen(c1.lighter(135), 1.6 * s))
                    p.drawLine(QPointF(sw_rect.left() + 2 * s, sw_rect.top() + 1.5 * s), QPointF(sw_rect.right() - 2 * s, sw_rect.top() + 1.5 * s))
                p.setPen(muted)
                p.drawText(QRectF(sw_rect.right() + 5 * s, 5 * s, lw + 4 * s, line_h), Qt.AlignmentFlag.AlignVCenter, st_lbl)

        stack_w = 96.0 * s if f.stack else 0.0
        top_y = max(28.0 * s, line_h + 18.0 * s)
        bot_pad = (line_h + 12.0 * s) if f.pointers else 14.0 * s
        area = QRectF(16.0 * s, top_y, max(10.0, self.width() - 32.0 * s - stack_w), max(10.0, self.height() - top_y - bot_pad))

        # Subtle horizontal guides and baseline.
        guide_pen = QPen(grid_c, 1.0 * s, Qt.PenStyle.DashLine)
        p.setPen(guide_pen)
        for frac in (0.25, 0.5, 0.75):
            gy = area.bottom() - area.height() * frac
            p.drawLine(QPointF(area.left(), gy), QPointF(area.right(), gy))
        p.setPen(QPen(border_c, 1.2 * s))
        p.drawLine(area.bottomLeft(), area.bottomRight())

        if f.array:
            n = len(f.array)
            hi = max(1.0, max(abs(float(v)) for v in f.array))
            max_slot = min(area.width() / n, max(44.0 * s, area.width() / max(n, 7)))
            total_w = max_slot * n
            origin_x = area.left() + (area.width() - total_w) / 2.0
            bar_w = max(3.0, min(max_slot * 0.72, 92.0 * s))
            cap_r = min(8.0 * s, bar_w * 0.24)

            for i, v in enumerate(f.array):
                h = max(4.0 * s, abs(float(v)) / hi * area.height())
                x = origin_x + i * max_slot + (max_slot - bar_w) / 2.0

                # Background track capsule.
                track_rect = QRectF(x, area.top(), bar_w, area.height())
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(track_c)
                p.drawPath(rounded_top_bar_path(track_rect, cap_r))

                state = "default"
                if i in f.swap:
                    state = "swap"
                elif i in f.cmp:
                    state = "cmp"
                elif i in f.mark:
                    state = "mark"
                c_start, c_end = self._state_pair(state)

                bar_rect = QRectF(x, area.bottom() - h, bar_w, h)
                rad = min(cap_r, h * 0.45)
                bar_path = rounded_top_bar_path(bar_rect, rad)

                if dark and state in ("swap", "cmp"):
                    glow = QColor(c_end)
                    glow.setAlpha(44)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(glow)
                    p.drawPath(rounded_top_bar_path(bar_rect.adjusted(-2.5 * s, -2.5 * s, 2.5 * s, 0.0), rad + 2 * s))

                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(vertical_bar_gradient(bar_rect, c_start, c_end, dark=dark))
                p.drawPath(bar_path)

                # Colorblind-redundant visual cues (hatch for swap, dashed rim for compare, top cap for sorted).
                if state == "swap":
                    p.save()
                    p.setClipPath(bar_path)
                    hatch = QColor(on_accent)
                    hatch.setAlpha(58 if dark else 64)
                    p.setPen(QPen(hatch, 1.4 * s))
                    step = max(7.0 * s, bar_w * 0.18)
                    start_d = -h
                    while start_d < bar_w + h:
                        p.drawLine(
                            QPointF(bar_rect.left() + start_d, bar_rect.bottom()),
                            QPointF(bar_rect.left() + start_d + h, bar_rect.top()),
                        )
                        start_d += step
                    p.restore()
                    p.setPen(QPen(c_end.lighter(125), 1.6 * s))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawPath(bar_path)
                elif state == "cmp":
                    rim = QPen(c_end.lighter(130), 1.6 * s, Qt.PenStyle.DashLine)
                    p.setPen(rim)
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawPath(bar_path)
                elif state == "mark":
                    p.setPen(QPen(c_end.lighter(132), 2.0 * s))
                    p.drawLine(
                        QPointF(bar_rect.left() + rad * 0.6, bar_rect.top() + 1.0 * s),
                        QPointF(bar_rect.right() - rad * 0.6, bar_rect.top() + 1.0 * s),
                    )
                elif dark:
                    rim = QColor(c_end.lighter(120))
                    rim.setAlpha(140)
                    p.setPen(QPen(rim, 1.2 * s))
                    p.drawLine(
                        QPointF(bar_rect.left() + rad * 0.6, bar_rect.top() + 0.8 * s),
                        QPointF(bar_rect.right() - rad * 0.6, bar_rect.top() + 0.8 * s),
                    )

                # Value pill / label above each bar.
                val_txt = f"{v:g}"
                if bar_w >= 26.0 * s:
                    vw = max(fm.horizontalAdvance(val_txt) + 10 * s, min(bar_w, 26 * s))
                    vh = min(line_h, 18.0 * s)
                    vrect = QRectF(x + (bar_w - vw) / 2.0, max(2.0 * s, bar_rect.top() - vh - 4.0 * s), vw, vh)
                    p.setPen(QPen(border_c, 1.0))
                    p.setBrush(pill_bg)
                    p.drawRoundedRect(vrect, vh / 2.0, vh / 2.0)
                    p.setPen(text_c)
                    p.drawText(vrect, Qt.AlignmentFlag.AlignCenter, val_txt)
                elif max_slot >= 16.0 * s:
                    p.setPen(text_c)
                    p.drawText(
                        QRectF(x - 4 * s, max(2.0 * s, bar_rect.top() - line_h), bar_w + 8 * s, line_h),
                        Qt.AlignmentFlag.AlignCenter,
                        val_txt,
                    )

            # Pointer badges below baseline.
            ptr_c0, _ptr_c1 = self._state_pair("default")
            ptr_fill = QColor(ptr_c0)
            ptr_fill.setAlpha(40 if dark else 26)
            for name, idx in f.pointers:
                if 0 <= idx < n:
                    cx = origin_x + idx * max_slot + max_slot / 2.0
                    ptxt = f"↑{name}"
                    pw = max(28.0 * s, fm.horizontalAdvance(ptxt) + 12 * s)
                    prect = QRectF(cx - pw / 2.0, area.bottom() + 4 * s, pw, line_h)
                    p.setPen(QPen(ptr_c0, 1.0))
                    p.setBrush(ptr_fill)
                    p.drawRoundedRect(prect, line_h / 2.0, line_h / 2.0)
                    p.setPen(text_c)
                    p.drawText(prect, Qt.AlignmentFlag.AlignCenter, ptxt)

        if f.stack:
            box_h = min(24.0 * s, (self.height() - 36 * s) / max(1, len(f.stack)))
            x = self.width() - stack_w + 8 * s
            w_box = stack_w - 20 * s
            p.setPen(muted)
            p.drawText(QRectF(x, 5 * s, w_box, line_h), Qt.AlignmentFlag.AlignCenter, "STACK")
            c_top0, c_top1 = self._state_pair("default")
            surf_top = token_color(self._colors, "surface-elevated", card_bg)
            surf_bot = token_color(self._colors, "surface-sunken", card_bg)
            for k, v in enumerate(f.stack):
                y = self.height() - 12 * s - (k + 1) * box_h
                srect = QRectF(x, y, w_box, box_h - 3 * s)
                is_top = k == len(f.stack) - 1
                if is_top:
                    p.setPen(QPen(c_top1, 1.2 * s))
                    p.setBrush(vertical_bar_gradient(srect, c_top0, c_top1, dark=dark))
                    p.drawRoundedRect(srect, 5 * s, 5 * s)
                    p.setPen(on_accent)
                else:
                    sg = QLinearGradient(srect.left(), srect.top(), srect.left(), srect.bottom())
                    sg.setColorAt(0.0, surf_top)
                    sg.setColorAt(1.0, surf_bot)
                    p.setPen(QPen(border_c, 1.0))
                    p.setBrush(sg)
                    p.drawRoundedRect(srect, 5 * s, 5 * s)
                    p.setPen(text_c)
                p.drawText(srect, Qt.AlignmentFlag.AlignCenter, f"{v:g}")
        p.end()


class VisualizerView(QWidget):
    """Play / Step Back / Step Forward over the frames of the current run."""

    # v2.0 (spec 2.7) empty-state actions; the window wires them.
    insert_example_requested = Signal()
    run_requested = Signal()
    EXAMPLE_LINE = '@viz array [5,2,9,1]'

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.timeline = VizTimeline()
        self.index = -1
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        bar = QHBoxLayout()
        # Labelled playback (spec 2.7): icon + word, so the buttons read without hovering.
        self.btn_back = chrome.tool_button(self, icon="chevron-left", text="Back", tip="Step back one frame")
        self.btn_play = chrome.tool_button(self, icon="play", text="Play", tip="Play / pause the frames", checkable=True)
        self.btn_fwd = chrome.tool_button(self, icon="chevron-right", text="Step", tip="Step forward one frame")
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
        self.lbl_speed = QLabel("Speed", self)
        self.lbl_speed.setObjectName("captionLabel")
        self.lbl_speed.setBuddy(self.speed)
        bar.addWidget(self.lbl_speed)
        bar.addWidget(self.speed)
        lay.addLayout(bar)
        self.canvas = VizCanvas(self)
        lay.addWidget(self.canvas, 1)

        # Empty state: what to print, plus two ways to get started.
        self.empty = QFrame(self)
        self.empty.setObjectName("emptyStateCard")
        el = QVBoxLayout(self.empty)
        el.setContentsMargins(24, 24, 24, 24)
        el.addStretch(1)
        self.lbl_empty = QLabel(
            "Shows your program's data as moving bars.\nPrint a line such as  @viz array [5,2,9,1]  and run the file.", self.empty)
        self.lbl_empty.setWordWrap(True)
        self.lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        el.addWidget(self.lbl_empty)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_insert_example = QPushButton("Insert @viz example", self.empty)
        self.btn_insert_example.setToolTip("Add one sample @viz line to the current file")
        self.btn_insert_example.clicked.connect(self.insert_example_requested.emit)
        self.btn_run_viz = QPushButton("Run with Visualizer", self.empty)
        self.btn_run_viz.setObjectName("primaryButton")
        self.btn_run_viz.clicked.connect(self.run_requested.emit)
        row.addWidget(self.btn_insert_example)
        row.addWidget(self.btn_run_viz)
        row.addStretch(1)
        el.addLayout(row)
        el.addStretch(1)
        lay.addWidget(self.empty, 1)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self.btn_back.clicked.connect(lambda: self.step(-1))
        self.btn_fwd.clicked.connect(lambda: self.step(1))
        self.btn_play.toggled.connect(self.set_playing)
        self.speed.valueChanged.connect(lambda v: self._timer.setInterval(int(v)))
        self._timer.setInterval(self.speed.value())
        self._follow = True  # jump to newest frame while a run streams, unless stepping
        self._show()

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
        self.btn_play.setText("Pause" if self._timer.isActive() else "Play")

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
        self.empty.setVisible(not frames)
        self.canvas.setVisible(bool(frames))
        self.btn_back.setEnabled(self.index > 0)
        self.btn_fwd.setEnabled(0 <= self.index < len(frames) - 1)
        errs = self.timeline.errors
        self.lbl_err.setText(f"{len(errs)} @viz line(s) ignored" if errs else "")
        self.lbl_err.setToolTip("\n".join(errs[:10]))
