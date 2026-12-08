"""Execution Lens panel (P3-23): bottom-panel tab with Trace / Stop, Step Back, Step, Step Over,
Run to Cursor Line, the call stack, the locals and the P2-11 Visualizer canvas (arrays and
index pointers drawn from the locals, no @viz prints needed). The editor follows the step.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from application.execution_lens import LensState, LensViewState
from ui import chrome
from ui.widgets.viz_view import VizCanvas


class ExecutionLensPanel(QWidget):
    trace_requested = Signal()
    stop_requested = Signal()
    step_requested = Signal()
    step_back_requested = Signal()
    step_over_requested = Signal()
    run_to_cursor_requested = Signal()
    reset_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 4)
        bar = QHBoxLayout()
        bar.setSpacing(2)

        def btn(icon: str, tip: str, sig) -> object:
            b = chrome.tool_button(self, icon=icon, tip=tip)
            b.setAccessibleName(tip.split(" (")[0])
            b.clicked.connect(sig.emit)
            bar.addWidget(b)
            return b

        self.btn_trace = btn("play", "Trace the active file", self.trace_requested)
        self.btn_stop = btn("square", "Stop tracing", self.stop_requested)
        self.btn_reset = btn("rotate-ccw", "Back to the first step", self.reset_requested)
        self.btn_back = btn("chevron-left", "Step Back", self.step_back_requested)
        self.btn_step = btn("chevron-right", "Step", self.step_requested)
        self.btn_over = btn("chevrons-right", "Step Over (stay in this function)", self.step_over_requested)
        self.btn_cursor = btn("corner-down-right", "Run to the editor's cursor line", self.run_to_cursor_requested)
        self.lbl_pos = QLabel("Trace a Python, C or C++ file to step through it.", self)
        self.lbl_pos.setObjectName("captionLabel")
        bar.addWidget(self.lbl_pos, 1)
        root.addLayout(bar)

        split = QSplitter(Qt.Orientation.Horizontal, self)
        self.stack = QListWidget(split)
        self.stack.setAccessibleName("Call stack")
        self.locals = QTreeWidget(split)
        self.locals.setHeaderLabels(["Name", "Value"])
        self.locals.setRootIsDecorated(False)
        self.locals.setAccessibleName("Local variables")
        self.canvas = VizCanvas(split)
        self.canvas.setAccessibleName("Arrays and pointers at this step")
        split.addWidget(self.stack)
        split.addWidget(self.locals)
        split.addWidget(self.canvas)
        split.setSizes([140, 260, 420])
        root.addWidget(split, 1)
        self.apply(LensViewState())

    def set_colors(self, colors) -> None:
        self.canvas.set_colors(colors)

    def apply(self, st: LensViewState) -> None:
        ready = st.state is LensState.READY
        tracing = st.state is LensState.TRACING
        self.btn_trace.setEnabled(not tracing)
        self.btn_stop.setEnabled(tracing)
        for b in (self.btn_reset, self.btn_back, self.btn_step, self.btn_over, self.btn_cursor):
            b.setEnabled(ready)
        if ready:
            self.btn_back.setEnabled(st.pos > 0)
            self.btn_step.setEnabled(st.pos < st.count - 1)
        step = st.step
        if ready and step is not None:
            text = f"Step {st.pos + 1} / {st.count} · line {step.line} in {step.func}()"
            if st.message and st.pos == 0:
                text += f" · {st.message}"
            elif st.message.startswith("Line "):
                text += f" · {st.message}"
        else:
            text = st.message or "Trace a Python, C or C++ file to step through it."
        self.lbl_pos.setText(text)
        self.lbl_pos.setToolTip(st.truncated or st.message)
        self.stack.clear()
        self.locals.clear()
        if step is not None:
            for name in reversed(step.stack or (step.func,)):
                self.stack.addItem(f"{name}()")
            for v in step.locals:
                QTreeWidgetItem(self.locals, [v.name, v.display])
            self.locals.resizeColumnToContents(0)
        self.canvas.set_frame(st.viz)


class MainWindowLens:
    """Thin glue: panel ↔ controller, editor follows the step (P3-23)."""

    def __init__(self, window) -> None:
        self.w = window
        c = window.controller
        p = window.bottom_panel.lens
        p.trace_requested.connect(self.trace)
        p.stop_requested.connect(c.lens.stop)
        p.step_requested.connect(c.lens.step)
        p.step_back_requested.connect(c.lens.step_back)
        p.step_over_requested.connect(c.lens.step_over)
        p.reset_requested.connect(c.lens.reset)
        p.run_to_cursor_requested.connect(self.run_to_cursor)
        p.set_colors(chrome.current_colors())
        c.bus.subscribe(LensViewState, self.apply)

    def trace(self) -> bool:
        bp = self.w.bottom_panel
        bp.show_tab(bp.tabs.indexOf(bp.lens)) if hasattr(bp, "show_tab") else bp.tabs.setCurrentWidget(bp.lens)
        if bp.is_collapsed:
            bp.set_collapsed(False)
        return self.w.controller.trace_active_file()

    def run_to_cursor(self) -> bool:
        line = self.w.workbench.editor.textCursor().blockNumber() + 1
        return self.w.controller.lens.run_to_line(line)

    def apply(self, st: LensViewState) -> None:
        self.w.bottom_panel.lens.apply(st)
        c = self.w.controller
        if st.step is not None and st.state is LensState.READY and c.tabs.active == st.file:
            self.w.workbench.editor.goto_line(st.step.line)
