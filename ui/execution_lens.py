"""Execution Lens panel (P3-23; v2.0 a Lab tool tab) with Trace / Stop, Step Back, Step, Step Over,
Run to Cursor Line, the call stack, the locals and the P2-11 Visualizer canvas (arrays and
index pointers drawn from the locals, no @viz prints needed). The editor follows the step.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from application.execution_lens import LensState, LensViewState
from ui import chrome
from ui.widgets.viz_view import VizCanvas


class ExecutionLensPanel(QWidget):
    """v2.0 (spec 2.7): a Lab tool tab with one view dropdown (Variables, Call Stack,
    Visualization, Output) and a labelled stepper, replacing the three unexplained columns."""

    trace_requested = Signal()
    stop_requested = Signal()
    step_requested = Signal()
    step_back_requested = Signal()
    step_over_requested = Signal()
    run_to_cursor_requested = Signal()
    continue_requested = Signal()
    reset_requested = Signal()
    end_requested = Signal()

    VIEWS = ("Variables", "Call Stack", "Visualization", "Output")
    EMPTY_TEXT = "Runs a Python, C or C++ file line by line and shows every variable as it changes."

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 4)
        bar = QHBoxLayout()
        bar.setSpacing(2)

        def btn(icon: str, text: str, tip: str, sig) -> object:
            b = chrome.tool_button(self, icon=icon, text=text, tip=tip)
            b.setAccessibleName(tip.split(" (")[0])
            b.clicked.connect(sig.emit)
            bar.addWidget(b)
            return b

        self.btn_trace = btn("play", "Run trace", "Run trace: record the active file step by step", self.trace_requested)
        self.btn_stop = btn("square", "Stop", "Stop tracing", self.stop_requested)
        self.btn_reset = btn("rotate-ccw", "Restart", "Restart: back to the first step", self.reset_requested)
        self.btn_back = btn("chevron-left", "Back", "Back one step", self.step_back_requested)
        self.btn_step = btn("chevron-right", "Step", "Step to the next line", self.step_requested)
        self.btn_over = btn("chevrons-right", "Step over", "Step over (stay in this function)", self.step_over_requested)
        self.btn_end = btn("skip-forward", "End", "Jump to the last step", self.end_requested)
        self.btn_continue = btn("play-circle", "Continue", "Continue to next breakpoint", self.continue_requested)
        self.btn_cursor = btn("corner-down-right", "To cursor", "Run to the editor's cursor line", self.run_to_cursor_requested)
        bar.addStretch(1)
        root.addLayout(bar)
        bar = QHBoxLayout()  # a second row: the page is narrow beside the code
        bar.setSpacing(8)
        self.view_combo = QComboBox(self)
        self.view_combo.setAccessibleName("Execution Lens view")
        self.view_combo.setToolTip("What to show at this step")
        self.view_combo.addItems(self.VIEWS)
        self.view_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        bar.addWidget(self.view_combo)
        self.lbl_pos = QLabel("", self)
        self.lbl_pos.setObjectName("captionLabel")
        bar.addWidget(self.lbl_pos, 1)
        root.addLayout(bar)

        self.views = QStackedWidget(self)
        self.locals = QTreeWidget(self.views)
        self.locals.setHeaderLabels(["Name", "Value"])
        chrome.narrow_columns(self.locals)
        self.locals.setRootIsDecorated(False)
        self.locals.setAccessibleName("Local variables")
        self.stack = QListWidget(self.views)
        self.stack.setAccessibleName("Call stack")
        self.canvas = VizCanvas(self.views)
        self.canvas.setAccessibleName("Arrays and pointers at this step")
        self.output = QPlainTextEdit(self.views)
        self.output.setReadOnly(True)
        self.output.setAccessibleName("Program output up to this step")
        self.output.setFont(chrome.monospace_font())
        for w in (self.locals, self.stack, self.canvas, self.output):
            self.views.addWidget(w)
        # Switching views only changes what is shown; the trace position stays put.
        self.view_combo.currentIndexChanged.connect(self.views.setCurrentIndex)

        # Trace-specific empty state (it used to show the Visualizer's @viz hint).
        self.empty = QFrame(self)
        self.empty.setObjectName("emptyStateCard")
        el = QVBoxLayout(self.empty)
        el.setContentsMargins(24, 24, 24, 24)
        el.addStretch(1)
        self.lbl_empty = QLabel(self.EMPTY_TEXT, self.empty)
        self.lbl_empty.setWordWrap(True)
        self.lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        el.addWidget(self.lbl_empty)
        self.btn_empty_trace = QPushButton("Trace current file", self.empty)
        self.btn_empty_trace.setObjectName("primaryButton")
        self.btn_empty_trace.setToolTip("Execution Lens: trace the file in the editor (run.trace)")
        self.btn_empty_trace.clicked.connect(self.trace_requested.emit)
        el.addWidget(self.btn_empty_trace, 0, Qt.AlignmentFlag.AlignHCenter)
        el.addStretch(1)
        root.addWidget(self.empty, 1)
        root.addWidget(self.views, 1)
        self.apply(LensViewState())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_buttons()

    def _fit_buttons(self) -> None:
        """Words beside the icons when they all fit; else the icons alone (the words are on hover)."""
        buttons = (self.btn_trace, self.btn_stop, self.btn_reset, self.btn_back, self.btn_step,
                   self.btn_over, self.btn_end, self.btn_continue, self.btn_cursor)
        words = sum(b.fontMetrics().horizontalAdvance(b.text()) + 50 for b in buttons)
        style = (Qt.ToolButtonStyle.ToolButtonTextBesideIcon if self.width() >= words
                 else Qt.ToolButtonStyle.ToolButtonIconOnly)
        for b in buttons:
            if b.toolButtonStyle() != style:
                b.setToolButtonStyle(style)

    def set_colors(self, colors) -> None:
        self.canvas.set_colors(colors)

    def set_view(self, name: str) -> None:
        if name in self.VIEWS:
            self.view_combo.setCurrentIndex(self.VIEWS.index(name))

    @property
    def current_view(self) -> str:
        return self.VIEWS[self.view_combo.currentIndex()]

    def apply(self, st: LensViewState) -> None:
        ready = st.state is LensState.READY
        tracing = st.state is LensState.TRACING
        self.btn_trace.setEnabled(not tracing)
        self.btn_stop.setEnabled(tracing)
        for b in (self.btn_reset, self.btn_back, self.btn_step, self.btn_over, self.btn_end, self.btn_continue, self.btn_cursor):
            b.setEnabled(ready)
        if ready:
            self.btn_back.setEnabled(st.pos > 0)
            self.btn_step.setEnabled(st.pos < st.count - 1)
            self.btn_end.setEnabled(st.pos < st.count - 1)
            self.btn_reset.setEnabled(st.pos > 0)
        step = st.step
        if ready and step is not None:
            text = f"Step {st.pos + 1} / {st.count} · line {step.line} in {step.func}()"
            if st.message:
                text += f" · {st.message}"
            elif st.hit_count:
                text += f" · hit {st.hit_count}"
        else:
            text = st.message if st.state is not LensState.IDLE else ""
        self.lbl_pos.setText(text)
        self.lbl_pos.setToolTip(st.truncated or st.message)
        has_trace = ready and step is not None
        self.empty.setVisible(not has_trace)
        self.views.setVisible(has_trace)
        self.view_combo.setEnabled(has_trace)
        if not has_trace:
            self.lbl_empty.setText(
                "Recording the trace…" if tracing else (st.message if st.state is LensState.FAILED and st.message else self.EMPTY_TEXT)
            )
            self.btn_empty_trace.setVisible(not tracing)
        self.stack.clear()
        self.locals.clear()
        if step is not None:
            for name in reversed(step.stack or (step.func,)):
                self.stack.addItem(f"{name}()")
            for v in step.locals:
                QTreeWidgetItem(self.locals, [v.name, v.display])
            self.locals.resizeColumnToContents(0)
        self.canvas.set_frame(st.viz)
        self.output.setPlainText(st.output or "")


class MainWindowLens:
    """Thin glue: panel ↔ controller, editor follows the step (P3-23)."""

    def __init__(self, window) -> None:
        self.w = window
        c = window.controller
        p = window.bottom_panel.lens
        p.trace_requested.connect(self.trace)
        p.stop_requested.connect(c.lens.stop)
        p.end_requested.connect(lambda: c.lens.seek(max(0, c.lens.view_state().count - 1)))
        p.step_requested.connect(c.lens.step)
        p.step_back_requested.connect(c.lens.step_back)
        p.step_over_requested.connect(c.lens.step_over)
        p.reset_requested.connect(c.lens.reset)
        p.continue_requested.connect(c.lens.continue_to_breakpoint)
        self.gutter = window.workbench.editor.line_area
        self._gutter_shows: object = None
        self.gutter.breakpoint_toggled.connect(self._on_breakpoint_toggled)
        self.gutter.breakpoints_moved.connect(self._on_breakpoints_moved)
        p.run_to_cursor_requested.connect(self.run_to_cursor)
        p.set_colors(chrome.current_colors())
        c.bus.subscribe(LensViewState, self.apply)

    def trace(self) -> bool:
        self.w.bottom_panel.tool_page_requested.emit("lens")  # v2.0: a Lab tool tab
        return self.w.controller.trace_active_file()

    # -- breakpoints (R3-6): the gutter shows the active file's, the lens service keeps them all
    def on_editor_state(self, state) -> None:
        """Another file, or reloaded text, is in the editor: show that file's breakpoints."""
        showing = (state.active_path, state.buffer_epoch)
        if showing != self._gutter_shows:
            self._gutter_shows = showing
            self.gutter.set_breakpoints(self.w.controller.lens.breakpoints_for(state.active_path or ""))

    def _on_breakpoint_toggled(self, line: int) -> None:
        c = self.w.controller
        key = c.tabs.active
        if not key or not c.lens.can_trace(key):
            self.gutter.set_breakpoints(set())
            self.w.toast.show_toast("Breakpoints work in Python, C and C++ files, the ones Execution Lens can step through.")
            return
        c.set_breakpoints(key, self.gutter.breakpoints)

    def _on_breakpoints_moved(self) -> None:
        c = self.w.controller
        if c.tabs.active:
            c.lens.set_breakpoints(c.tabs.active, self.gutter.breakpoints)  # written on the next toggle or on close

    def toggle_breakpoint_at_cursor(self) -> None:
        self.gutter.toggle_breakpoint(self.w.workbench.editor.textCursor().blockNumber() + 1)

    def run_to_cursor(self) -> bool:
        line = self.w.workbench.editor.textCursor().blockNumber() + 1
        return self.w.controller.lens.run_to_line(line)

    def apply(self, st: LensViewState) -> None:
        self.w.bottom_panel.lens.apply(st)
        c = self.w.controller
        if st.step is not None and st.state is LensState.READY and c.tabs.active == st.file:
            self.w.workbench.editor.goto_line(st.step.line)
