from __future__ import annotations

import dataclasses

import csv
import re
from pathlib import Path
from typing import Callable, Optional, Sequence

from PySide6.QtCore import QModelIndex, QSize, QSortFilterProxyModel, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QStyledItemDelegate,
    QTabBar,
    QTabWidget,
    QTableView,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from application.checkpoint_service import RunHistoryEntry
from contracts.enums import DiagnosticCategory, RunState, StreamTag
from contracts.view_states import WAITING_FOR_INPUT_HINT
from core.units import format_bytes, format_duration
from contracts.view_states import (
    BenchmarkViewState,
    ProblemItem,
    ProblemsViewState,
    RunViewState,
)
from theme.tokens import ThemeTokens
from domain.viz import is_viz_line
from ui import chrome
from ui.models.benchmark_model import SORT_ROLE, BenchmarkTableModel
from ui.labels.workflow import (
    PROBLEM_QUICK_FILTERS,
    PROBLEM_SECTION_COUNT_FORMAT,
    PROBLEM_SECTION_ERRORS_WARNINGS,
    PROBLEM_SECTION_LABELS,
    PROBLEM_SECTION_REFERENCE_DIFFERENCES,
    PROBLEM_SECTION_TOGGLE_NAME_FORMAT,
)
from ui.models.problems_model import ProblemsFilterProxy, ProblemsSectionModel
from ui.widgets.viz_view import VisualizerView
from ui.widgets.benchmark_chart import BenchmarkChart
from ui.widgets.console_view import ConsoleView

_FILE_LINE_RE = re.compile(r"([A-Za-z0-9_./\\-]+\.(?:c|cpp|cc|cxx|h|hpp|py)):(\d+)")



def benchmark_live_text(state: BenchmarkViewState) -> str:
    """"bubble_sort.c · N = 10,000 · run 3 of 20 · 0:04 elapsed · about 0:21 left"."""
    parts = []
    if state.current_file:
        parts.append(state.current_file.replace("\\", "/").rsplit("/", 1)[-1])
    if state.input_size is not None:
        parts.append(f"N = {state.input_size:,}")
    if state.total:
        parts.append(f"run {min(state.completed + 1, state.total)} of {state.total}")
    else:
        parts.append("checking outputs")

    def mmss(sec: float) -> str:
        sec = int(round(sec))
        return f"{sec // 60}:{sec % 60:02d}"

    if state.elapsed_s is not None:
        parts.append(f"{mmss(state.elapsed_s)} elapsed")
    if state.eta_s is not None:
        parts.append(f"about {mmss(state.eta_s)} left")
    return " · ".join(parts)

def problems_total(state: ProblemsViewState) -> int:
    """The one problem count shown by both the Problems tab and the status bar."""
    if state.counts_by_category:
        return sum(state.counts_by_category.values())
    return sum(1 for it in state.items if not it.dismissed and not it.intentional)


class WrappedText(QStyledItemDelegate):
    """Rows of a tree as tall as their text needs when it wraps at the column's width."""

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        hint = super().sizeHint(option, index)
        text = index.data()
        if not isinstance(text, str) or not text:
            return hint
        width = max(60, self.parent().columnWidth(index.column()) - 16)
        need = option.fontMetrics.boundingRect(0, 0, width, 9999, Qt.TextFlag.TextWordWrap, text)
        return QSize(hint.width(), max(option.fontMetrics.height() + 8, need.height() + 8))


class BottomPanel(QWidget):
    """Collapsible bottom panel with Terminal, Output, Problems, and Benchmark Results (D5.6)."""

    collapsed_changed = Signal(bool)
    size_preset_requested = Signal(str)
    stop_run_requested = Signal()
    stdin_submitted = Signal(str)
    eof_requested = Signal()
    location_activated = Signal(str, int)
    dismiss_problem_requested = Signal(str)
    intentional_problem_requested = Signal(str)
    restore_problem_requested = Signal(str)
    open_benchmark_dialog_requested = Signal()
    # v2.0 (spec 2.7): Benchmark, Visualizer and Execution Lens are Lab tool tabs now; the
    # panel asks the window to show one ("benchmark" | "visualizer" | "lens").
    tool_page_requested = Signal(str)
    bench_projector_requested = Signal(object)
    add_implementation_requested = Signal()
    cancel_benchmark_requested = Signal()

    def __init__(
        self,
        tokens: ThemeTokens,
        *,
        run_history_provider: Callable[[], Sequence[RunHistoryEntry]] = lambda: (),
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("bottomPanel")
        self.setAccessibleName("Bottom output and diagnostics panel")
        self._tokens = tokens
        self._run_history_provider = run_history_provider
        self._collapsed = False
        self._run_active = False
        self._last_run_id = ""
        self._expanded_height = tokens.size("bottom_panel_default")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header strip (always visible, even when collapsed): tabs · run status · size presets
        self.header = QFrame(self)
        self.header.setObjectName("tabStrip")
        self.header.setFixedHeight(tokens.size("bottom_panel_collapsed"))
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(8, 0, 8, 0)
        hl.setSpacing(6)

        self.tab_strip = QTabBar(self.header)
        self.tab_strip.setObjectName("panelTabs")
        self.tab_strip.setDrawBase(False)
        self.tab_strip.setExpanding(False)
        self.tab_strip.setDocumentMode(True)
        self.tab_strip.setUsesScrollButtons(False)
        self.tab_strip.setElideMode(Qt.TextElideMode.ElideNone)
        self.tab_strip.setAccessibleName("Bottom panel tabs")
        self.tab_strip.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        hl.addWidget(self.tab_strip)

        from ui.motion import SuccessCheckBadge

        self.lbl_status_chip = chrome.chip(self.header, "Idle", "chip")
        self.lbl_status_chip.setAccessibleName("Run status")
        self.lbl_status_chip.hide()  # says something only while there is something to say
        hl.addWidget(self.lbl_status_chip)

        self.lbl_success_check = SuccessCheckBadge(self.header, size=16)
        hl.addWidget(self.lbl_success_check)

        self._last_finished_run_id = ""

        class _ShakeableLabel(QLabel):
            def __init__(self, text: str, parent: QWidget) -> None:
                super().__init__(text, parent)
                self._shake_dx = 0.0

            def set_shake_offset(self, dx: float) -> None:
                self._shake_dx = float(dx)
                self.update()

            def paintEvent(self, event) -> None:  # noqa: N802
                if abs(self._shake_dx) < 0.01:
                    super().paintEvent(event)
                    return
                from PySide6.QtGui import QPainter

                p = QPainter(self)
                p.setFont(self.font())
                p.setPen(self.palette().color(self.foregroundRole()))
                rect = self.contentsRect().translated(int(round(self._shake_dx)), 0)
                p.drawText(rect, int(self.alignment()), self.text())
                p.end()

        self.lbl_problems_badge = _ShakeableLabel("Problems: 0", self.header)
        self.lbl_problems_badge.hide()  # count is shown on the Problems tab itself
        hl.addStretch(1)

        # All · Errors · Differences: one press each, over the exact choices in the Problems tab.
        self.filter_buttons: dict[str, QToolButton] = {}
        self._filter_group = QButtonGroup(self)
        for key, text in PROBLEM_QUICK_FILTERS.items():
            b = chrome.tool_button(self.header, text=text, tip=f"Problems: {text}", checkable=True)
            b.setObjectName("panelTab")
            b.setAccessibleName(f"Problems: {text}")
            b.clicked.connect(lambda _c=False, k=key: self._quick_filter(k))
            b.hide()
            self._filter_group.addButton(b)
            self.filter_buttons[key] = b
            hl.addWidget(b)
        self.filter_buttons["all"].setChecked(True)
        self.btn_problem_options = chrome.tool_button(
            self.header, icon="sliders", tip="More choices for the problems list", checkable=True)
        self.btn_problem_options.setAccessibleName("More choices for the problems list")
        self.btn_problem_options.toggled.connect(lambda on: self.problem_chips.setVisible(on))
        self.btn_problem_options.hide()
        hl.addWidget(self.btn_problem_options)

        self.btn_size_compact = chrome.tool_button(self.header, text="Compact", tip="Compact panel height", checkable=True)
        self.btn_size_expanded = chrome.tool_button(self.header, text="Expanded", tip="Taller panel", checkable=True)
        self.btn_size_max = chrome.tool_button(self.header, text="Max", tip="Panel fills most of the window", checkable=True)
        self._size_buttons = {
            "compact": self.btn_size_compact,
            "expanded": self.btn_size_expanded,
            "max": self.btn_size_max,
        }
        for key, btn in self._size_buttons.items():
            btn.clicked.connect(lambda _c=False, k=key: self._request_size(k))
        self.btn_size_compact.setChecked(True)
        self.size_switch = chrome.segmented(self.header, tuple(self._size_buttons.values()))
        hl.addWidget(self.size_switch)

        self.btn_toggle = chrome.tool_button(self.header, icon="chevron-down", tip="Hide panel (Ctrl+J)")
        self.btn_toggle.setAccessibleName("Toggle bottom panel (Ctrl+J)")
        self.btn_toggle.clicked.connect(lambda: self.set_collapsed(not self._collapsed))
        hl.addWidget(self.btn_toggle)

        root.addWidget(self.header)

        # Tabbed Body (its own tab bar is hidden; the header strip mirrors it)
        self.tabs = QTabWidget(self)
        self.tabs.setAccessibleName("Bottom panel tabs")
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().hide()
        self.tabs.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._build_terminal_tab()
        self._build_output_tab()
        self._build_problems_tab()
        self._build_benchmark_tab()
        self._build_visualizer_tab()  # P2-11
        self._build_lens_tab()  # P3-23
        for i in range(self.tabs.count()):
            self.tab_strip.addTab(self.tabs.tabText(i))
        self.tab_strip.currentChanged.connect(self._on_strip_changed)
        self.tabs.currentChanged.connect(self._on_tabs_changed)
        self.tab_strip.tabBarClicked.connect(self._on_strip_clicked)
        root.addWidget(self.tabs, 1)
        # Let the panel shrink to a compact strip: scroll views need not reserve tall minimums.
        # The console output keeps its own minimum of one whole line (ConsoleView follows its font).
        for view in (self.build_log, self.bench_table, self.bench_chart):
            view.setMinimumHeight(28)
        self.tabs.setMinimumHeight(max(60, tokens.size("bottom_panel_min") - tokens.size("bottom_panel_collapsed")))

    def _on_strip_changed(self, idx: int) -> None:
        if 0 <= idx < self.tabs.count() and self.tabs.currentIndex() != idx:
            from ui import motion

            prev_pix = self.tabs.grab() if (self.tabs.isVisible() and motion.duration_for("t-fast") > 0) else None
            self.tabs.setCurrentIndex(idx)
            if prev_pix is not None:
                motion.crossfade_widget(self.tabs, prev_pix, token="t-fast")

    def _on_strip_clicked(self, idx: int) -> None:
        if self._collapsed and idx >= 0:
            self.set_collapsed(False)

    def _on_tabs_changed(self, idx: int) -> None:
        if self.tab_strip.currentIndex() != idx:
            self.tab_strip.blockSignals(True)
            self.tab_strip.setCurrentIndex(idx)
            self.tab_strip.blockSignals(False)
        for b in (*self.filter_buttons.values(), self.btn_problem_options):
            b.setVisible(idx == 2)

    @staticmethod
    def sections_for(key: str) -> list[str]:
        return {
            "errors": [PROBLEM_SECTION_ERRORS_WARNINGS],
            "differences": [PROBLEM_SECTION_REFERENCE_DIFFERENCES],
        }.get(key, list(PROBLEM_SECTION_LABELS))

    def _quick_filter(self, key: str) -> None:
        wanted = self.sections_for(key)
        for label, b in self._section_buttons.items():
            b.setChecked(label in wanted)

    def _set_tab_label(self, idx: int, text: str) -> None:
        self.tabs.setTabText(idx, text)
        if idx < self.tab_strip.count():
            self.tab_strip.setTabText(idx, text)

    def _request_size(self, key: str) -> None:
        for k, b in self._size_buttons.items():
            b.setChecked(k == key)
        if self._collapsed:
            self.set_collapsed(False)
        self.size_preset_requested.emit(key)

    def _build_terminal_tab(self) -> None:
        page = QWidget(self)
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)

        tbar = QFrame(page)
        tbar.setObjectName("toolbarStrip")
        tl = QHBoxLayout(tbar)
        tl.setContentsMargins(8, 3, 8, 3)
        tl.setSpacing(6)

        self.lbl_cmd_preview = QLabel(self.READY_TEXT, tbar)
        self.lbl_cmd_preview.setObjectName("mutedLabel")
        self.lbl_cmd_preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        tl.addWidget(self.lbl_cmd_preview, 1)

        # Runtime + peak memory of the last program run, beside (never over) the output.
        self.lbl_run_metrics = QLabel("", tbar)
        self.lbl_run_metrics.setObjectName("metricChip")
        self.lbl_run_metrics.setAccessibleName("Last run time and peak memory")
        self.lbl_run_metrics.setToolTip(
            "Runtime: wall-clock time of the program itself (build excluded, process start-up included).\n"
            "Peak memory: the most memory the program (and any child processes) held at once."
        )
        self.lbl_run_metrics.hide()
        tl.addWidget(self.lbl_run_metrics)

        self.btn_term_stop = QPushButton("Stop", tbar)
        self.btn_term_stop.setEnabled(False)
        self.btn_term_stop.clicked.connect(self.stop_run_requested.emit)
        tl.addWidget(self.btn_term_stop)

        self.btn_term_eof = QToolButton(tbar)
        self.btn_term_eof.setText("EOF (Ctrl+D)")
        self.btn_term_eof.setEnabled(False)
        self.btn_term_eof.clicked.connect(self.eof_requested.emit)
        tl.addWidget(self.btn_term_eof)

        self.btn_term_clear = QToolButton(tbar)
        self.btn_term_clear.setText("Clear")
        self.btn_term_clear.setToolTip("Clear the terminal (the run stays in History)")
        self.btn_term_clear.clicked.connect(self.clear_terminal)
        tl.addWidget(self.btn_term_clear)

        self.btn_history = QToolButton(tbar)
        self.btn_history.setText("History")
        chrome.decorate(self.btn_history, "history")
        self.btn_history.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._history_menu = QMenu(self.btn_history)
        self._history_menu.aboutToShow.connect(self._populate_history_menu)
        self.btn_history.setMenu(self._history_menu)
        tl.addWidget(self.btn_history)

        pl.addWidget(tbar)

        self.console = ConsoleView(page)
        self.console.input_submitted.connect(self.stdin_submitted.emit)
        self.console.eof_requested.connect(self.eof_requested.emit)
        pl.addWidget(self.console, 1)
        # Spec 2.7: Stop, EOF, Clear and History sit in the terminal's own toolbar, to the right
        # of its input line (they used to crowd the header row).
        for b in (self.btn_term_stop, self.btn_term_eof, self.btn_term_clear, self.btn_history):
            tl.removeWidget(b)
        self.console.add_input_tools((self.btn_term_stop, self.btn_term_eof, self.btn_term_clear, self.btn_history))
        self.tabs.addTab(page, "Terminal")

    def _build_output_tab(self) -> None:
        page = QWidget(self)
        pl = QVBoxLayout(page)
        pl.setContentsMargins(4, 4, 4, 4)
        self.build_log = QPlainTextEdit(page)
        self.build_log.setReadOnly(True)
        self.build_log.setAccessibleName("Compiler and build output")
        self.build_log.setPlaceholderText("Compiler messages and system notices appear here. Double-click a file:line line to jump.")
        self.build_log.mouseDoubleClickEvent = self._on_build_log_double_click  # type: ignore[method-assign]
        pl.addWidget(self.build_log, 1)
        self.tabs.addTab(page, "Output")

    def _build_problems_tab(self) -> None:
        page = QWidget(self)
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)

        fbar = QFrame(page)
        fbar.setObjectName("toolbarStrip")
        fl = QHBoxLayout(fbar)
        fl.setContentsMargins(8, 3, 8, 3)
        fl.setSpacing(4)

        self._section_buttons: dict[str, QToolButton] = {}
        for label in PROBLEM_SECTION_LABELS:
            cb = QToolButton(fbar)
            cb.setObjectName("filterChip")
            cb.setText(PROBLEM_SECTION_COUNT_FORMAT.format(label=label.replace("&", "&&"), count=0))
            cb.setCheckable(True)
            cb.setChecked(True)
            cb.setAccessibleName(PROBLEM_SECTION_TOGGLE_NAME_FORMAT.format(label=label))
            cb.toggled.connect(self._sync_problem_filters)
            self._section_buttons[label] = cb
            fl.addWidget(cb)

        fl.addStretch(1)
        self.chk_show_dismissed = QCheckBox("Show dismissed / intentional", fbar)
        self.chk_show_dismissed.toggled.connect(lambda on: self.problems_proxy.set_show_dismissed(on))
        fl.addWidget(self.chk_show_dismissed)
        self.problem_chips = fbar
        fbar.hide()
        pl.addWidget(fbar)

        self.problems_model = ProblemsSectionModel(self)
        self.problems_proxy = ProblemsFilterProxy(self)
        self.problems_proxy.setSourceModel(self.problems_model)

        self.problems_tree = QTreeView(page)
        self.problems_tree.setModel(self.problems_proxy)
        chrome.narrow_columns(self.problems_tree)
        self.problems_tree.setAccessibleName("Problems tree")
        self.problems_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.problems_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.problems_tree.header().setStretchLastSection(False)
        self.problems_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.problems_tree.setRootIsDecorated(True)
        self.problems_tree.setHeaderHidden(True)
        self.problems_tree.setUniformRowHeights(False)  # a long message takes more lines
        self.problems_tree.setWordWrap(True)
        self.problems_tree.setItemDelegateForColumn(1, WrappedText(self.problems_tree))
        self.problems_tree.header().sectionResized.connect(
            lambda i, _old, _new: self.problems_tree.scheduleDelayedItemsLayout() if i == 1 else None)
        self.problems_tree.activated.connect(self._on_problem_activated)
        self.problems_tree.selectionModel().currentChanged.connect(self._on_problem_selected)
        # The details of a message open below the list; the list keeps its heading and one row.
        self.problems_tree.setMinimumHeight(66)
        pl.addWidget(self.problems_tree, 1)
        self.lbl_no_problems = QLabel("No problems to show.", page)
        self.lbl_no_problems.setObjectName("mutedLabel")
        self.lbl_no_problems.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pl.addWidget(self.lbl_no_problems, 1)
        self.problems_proxy.rowsInserted.connect(self._sync_no_problems)
        self.problems_proxy.rowsRemoved.connect(self._sync_no_problems)
        self.problems_proxy.modelReset.connect(self._sync_no_problems)
        self._sync_no_problems()

        # Detail & Action strip
        dbar = QFrame(page)
        dbar.setObjectName("toolbarStrip")
        dl = QHBoxLayout(dbar)
        dl.setContentsMargins(8, 3, 8, 3)
        dl.setSpacing(6)
        self.lbl_problem_why = QLabel("Select an item to see details.", dbar)
        self.lbl_problem_why.setWordWrap(True)
        dl.addWidget(self.lbl_problem_why, 1)

        self.btn_open_ref_loc = QPushButton("Open Reference", dbar)
        self.btn_open_ref_loc.setEnabled(False)
        self.btn_open_ref_loc.clicked.connect(self._jump_to_selected_ref)
        dl.addWidget(self.btn_open_ref_loc)

        self.btn_mark_intentional = QPushButton("Mark Intentional", dbar)
        self.btn_mark_intentional.setEnabled(False)
        self.btn_mark_intentional.clicked.connect(self._mark_selected_intentional)
        dl.addWidget(self.btn_mark_intentional)

        self.btn_dismiss_prob = QPushButton("Dismiss", dbar)
        self.btn_dismiss_prob.setEnabled(False)
        self.btn_dismiss_prob.clicked.connect(self._dismiss_selected_problem)
        dl.addWidget(self.btn_dismiss_prob)

        pl.addWidget(dbar)
        self.problem_detail_bar = dbar
        dbar.setVisible(False)  # appears once a problem is selected
        self.tabs.addTab(page, "Problems (0)")
        self.tabs.currentChanged.connect(
            lambda i: QTimer.singleShot(0, self, self._show_first_problem) if self.tabs.widget(i) is page else None)

    def _build_benchmark_tab(self) -> None:
        page = QWidget(self)
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)

        bbar = QFrame(page)
        bbar.setObjectName("toolbarStrip")
        bl = QHBoxLayout(bbar)
        bl.setContentsMargins(8, 3, 8, 3)
        bl.setSpacing(6)

        self.btn_run_bench = QPushButton("Run Benchmark…", bbar)
        self.btn_run_bench.setObjectName("primaryButton")
        self.btn_run_bench.clicked.connect(self.open_benchmark_dialog_requested.emit)
        bl.addWidget(self.btn_run_bench)

        self.bench_progress = QProgressBar(bbar)
        self.bench_progress.setRange(0, 100)
        self.bench_progress.hide()
        bl.addWidget(self.bench_progress)

        self.btn_cancel_bench = QPushButton("Cancel", bbar)
        self.btn_cancel_bench.clicked.connect(self.cancel_benchmark_requested.emit)
        self.btn_cancel_bench.hide()
        bl.addWidget(self.btn_cancel_bench)

        # Live progress (spec 2.7): file running now, N, run k of m, elapsed and ETA.
        self.lbl_bench_live = QLabel("", bbar)
        self.lbl_bench_live.setObjectName("mutedLabel")
        self.lbl_bench_live.setAccessibleName("Benchmark progress")
        self.lbl_bench_live.hide()
        bl.addWidget(self.lbl_bench_live)

        bl.addStretch(1)
        # Stays available during a run, so the class can watch the chart fill in live.
        self.btn_bench_projector = QPushButton("Show on Projector", bbar)
        chrome.decorate(self.btn_bench_projector, "monitor")
        self.btn_bench_projector.setToolTip("Draw this chart full size on the projector, live")
        self.btn_bench_projector.clicked.connect(lambda: self.bench_projector_requested.emit(self.bench_chart))
        bl.addWidget(self.btn_bench_projector)
        self.btn_export_csv = QPushButton("Export CSV…", bbar)
        self.btn_export_csv.clicked.connect(self._export_benchmark_csv)
        bl.addWidget(self.btn_export_csv)
        pl.addWidget(bbar)

        # Empty state (fewer than two implementations): say why and offer the fix.
        self.bench_empty = QFrame(page)
        self.bench_empty.setObjectName("emptyStateCard")
        el = QVBoxLayout(self.bench_empty)
        el.setContentsMargins(24, 24, 24, 24)
        self.lbl_bench_empty = QLabel(
            "A benchmark compares two or more implementations of the same task. "
            "This project has fewer than two runnable files in src/.",
            self.bench_empty,
        )
        self.lbl_bench_empty.setWordWrap(True)
        self.lbl_bench_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        el.addStretch(1)
        el.addWidget(self.lbl_bench_empty)
        self.btn_bench_add_impl = QPushButton("Add implementation…", self.bench_empty)
        self.btn_bench_add_impl.setObjectName("primaryButton")
        self.btn_bench_add_impl.clicked.connect(self.add_implementation_requested.emit)
        el.addWidget(self.btn_bench_add_impl, 0, Qt.AlignmentFlag.AlignHCenter)
        el.addStretch(1)
        self.bench_empty.hide()
        pl.addWidget(self.bench_empty, 1)

        # Table above the chart: the full width keeps Peak memory and the legend from clipping.
        split = QSplitter(Qt.Orientation.Vertical, page)
        self.bench_split = split
        self.bench_model = BenchmarkTableModel(self)
        self.bench_sort = QSortFilterProxyModel(self)
        self.bench_sort.setSourceModel(self.bench_model)
        self.bench_sort.setSortRole(SORT_ROLE)

        self.bench_table = QTableView(split)
        self.bench_table.setModel(self.bench_sort)
        chrome.narrow_columns(self.bench_table)
        self.bench_table.setSortingEnabled(True)
        self.bench_table.setAccessibleName("Benchmark results table")
        self.bench_table.horizontalHeader().setStretchLastSection(True)
        self.bench_table.verticalHeader().hide()
        # Numeric columns size to their content so IQR / Peak memory are not clipped.
        self.bench_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        split.addWidget(self.bench_table)

        self.bench_chart = BenchmarkChart(split)
        split.addWidget(self.bench_chart)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        pl.addWidget(split, 1)

        self.lbl_bench_disclaimer = QLabel(
            "Empirical wall-clock measurements suggest scaling behaviour; they do not prove asymptotic Big-O complexity.",
            page,
        )
        self.lbl_bench_disclaimer.setContentsMargins(8, 3, 8, 4)
        self.lbl_bench_disclaimer.setWordWrap(True)
        pl.addWidget(self.lbl_bench_disclaimer)

        page.setAccessibleName("Benchmark results")
        page.hide()
        self.bench_page = page

    def _build_visualizer_tab(self) -> None:
        self.visualizer = VisualizerView(self)
        self.visualizer.setAccessibleName("Visualizer for @viz output")
        self.viz_enabled = True  # strip @viz lines from the Terminal and animate them here
        self.visualizer.hide()

    def _build_lens_tab(self) -> None:
        from ui.execution_lens import ExecutionLensPanel

        self.lens = ExecutionLensPanel(self)
        self.lens.setAccessibleName("Execution Lens: step through a recorded run")
        self.lens.hide()

    # -- Public API -------------------------------------------------------

    @property
    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_collapsed(self, collapsed: bool) -> None:
        if bool(collapsed) == self._collapsed:
            return
        if not self._collapsed:
            self._expanded_height = max(self._tokens.size("bottom_panel_min"), self.height())
        self._collapsed = bool(collapsed)
        self.tabs.setVisible(not self._collapsed)
        from ui import motion

        motion.animate_icon_swap(
            self.btn_toggle,
            "chevron-up" if self._collapsed else "chevron-down",
            role="muted",
            size=14,
        )
        self.btn_toggle.setToolTip("Show panel (Ctrl+J)" if self._collapsed else "Hide panel (Ctrl+J)")
        if self._collapsed:
            self.setFixedHeight(self._tokens.size("bottom_panel_collapsed"))
        else:
            self.setMinimumHeight(self._tokens.size("bottom_panel_min"))
            self.setMaximumHeight(16777215)
            self._make_room_for_details()
            self.resize(self.width(), self._expanded_height)
        self.collapsed_changed.emit(self._collapsed)

    READY_TEXT = "Ready. Press Ctrl+F5 to run the current file."
    TOOL_PAGES = {
        "benchmark": ("Benchmark", "bar-chart"),
        "visualizer": ("Visualizer", "activity"),
        "lens": ("Execution Lens", "scan"),
    }

    def tool_page(self, key: str) -> QWidget:
        return {"benchmark": self.bench_page, "visualizer": self.visualizer, "lens": self.lens}[key]

    def select_tab(self, name: str) -> None:
        key = name.lower()
        if key in ("benchmark", "visualizer", "lens", "execution lens"):
            self.tool_page_requested.emit("lens" if key == "execution lens" else key)
            return
        idx = {"terminal": 0, "output": 1, "problems": 2}.get(key, 0)
        if self._collapsed:
            self.set_collapsed(False)
        self.tabs.setCurrentIndex(idx)

    def has_clearable_content(self) -> bool:
        """Clear has something to do: console text, or a finished run's status chip."""
        return bool(self.console.output.document().characterCount() > 1) or self.lbl_status_chip.text() != "Idle"

    def clear_terminal(self) -> None:
        """Clear the console and, when nothing runs, put the status chip back to Idle.

        Fixes the v1 bug where "Stopped" stayed after Clear: the chip is driven by run state
        and nothing reset it. The finished run itself stays in History.
        """
        self.console.clear()
        if self._run_active:
            return
        self.lbl_status_chip.setText("Idle")
        self.lbl_status_chip.hide()
        chrome.set_chip_kind(self.lbl_status_chip, "chip")
        self.console.waiting_label.hide()
        self.lbl_cmd_preview.setText(self.READY_TEXT)
        self.lbl_run_metrics.hide()

    def apply_theme(self, colors: dict[str, str]) -> None:
        self.console.set_colors(colors)
        self.bench_chart.set_colors(colors)
        self.visualizer.set_colors(colors)

    def apply_run_state(self, state: RunViewState) -> None:
        # Each Run/Build numbers its output lines from 1 again. Reset on the run id,
        # not on COMPILING: Python runs go straight to RUNNING, and the console would
        # otherwise drop every line of run #2 as "already seen".
        if state.run_id and state.run_id != self._last_run_id:
            self._last_run_id = state.run_id
            self.console.clear()
            self.build_log.clear()
            self.visualizer.reset()
        state = self._route_viz_lines(state)
        self.console.apply_run_state(state)
        build_lines = [
            line.text
            for line in state.output_stream
            if line.stream is StreamTag.STDERR or line.stream is StreamTag.SYSTEM
        ]
        if build_lines:
            self.build_log.appendPlainText("\n".join(build_lines))

        active = state.state in (RunState.COMPILING, RunState.RUNNING, RunState.STOPPING)
        self._run_active = active
        self._update_run_metrics(state)
        self.btn_term_stop.setEnabled(active)
        self.btn_term_eof.setEnabled(state.state is RunState.RUNNING)

        if state.command_preview:
            self.lbl_cmd_preview.setText(f"$ {state.command_preview}")
        if state.summary is not None and state.summary.message:
            self.lbl_status_chip.setText(state.summary.message)
        else:
            self.lbl_status_chip.setText(state.state.value.capitalize())
        kind = "chip"
        if state.state is RunState.RUNNING:
            kind = "chipLive"
        elif state.state in (RunState.COMPILING, RunState.STOPPING):
            kind = "chipAccent"
        elif state.state is RunState.FINISHED and state.summary is not None:
            ok = state.summary.kind.value == "exit_code" and (state.summary.exit_code or 0) == 0
            kind = "chipSuccess" if ok else "chipError"
        if state.state is RunState.RUNNING and state.waiting_hint == WAITING_FOR_INPUT_HINT:
            self.lbl_status_chip.setText("Waiting for input")
            kind = "chipWarning"
            self.console.focus_input()
        chrome.set_chip_kind(self.lbl_status_chip, kind)
        self.lbl_status_chip.setVisible(self.lbl_status_chip.text() != "Idle")
        from ui import motion

        if state.state is RunState.FINISHED and state.summary is not None:
            ok = state.summary.kind.value == "exit_code" and (state.summary.exit_code or 0) == 0
            rid = state.run_id or f"{state.summary.message}:{ok}"
            if rid != self._last_finished_run_id:
                self._last_finished_run_id = rid
                if ok:
                    self.lbl_success_check.play()
                    motion.pulse_widget_once(self.lbl_status_chip)
                else:
                    self.lbl_success_check.reset()
                    motion.shake_widget_once(self.lbl_problems_badge)
        elif active or state.state is RunState.IDLE:
            self.lbl_success_check.reset()

    def _route_viz_lines(self, state: RunViewState) -> RunViewState:
        """P2-11: stdout ``@viz`` lines feed the Visualizer and (when it is on) are hidden
        from the Terminal; everything else passes through untouched."""
        if not self.viz_enabled or not state.output_stream:
            return state
        if not any(line.stream is StreamTag.STDOUT and "@viz" in line.text for line in state.output_stream):
            return state
        kept = []
        had_frames = bool(self.visualizer.timeline.frames)
        for line in state.output_stream:
            if line.stream is StreamTag.STDOUT and "@viz" in line.text and is_viz_line(line.text):
                self.visualizer.feed(line.text)
            else:
                kept.append(line)
        if not had_frames and self.visualizer.timeline.frames:
            self.tool_page_requested.emit("visualizer")  # first frame of this run: show it
        if len(kept) == len(state.output_stream):
            return state
        return dataclasses.replace(state, output_stream=tuple(kept))

    def _update_run_metrics(self, state: RunViewState) -> None:
        if state.state in (RunState.COMPILING, RunState.RUNNING):
            if state.state is RunState.COMPILING:
                self.lbl_run_metrics.hide()
            return
        elapsed = state.run_phase_elapsed_s
        if state.state is RunState.FINISHED and elapsed is not None:
            parts = [f"⏱ {format_duration(elapsed)}"]
            if state.peak_memory_bytes:
                parts.append(f"{format_bytes(state.peak_memory_bytes)} peak")
            self.lbl_run_metrics.setText("   ·   ".join(parts))
            self.lbl_run_metrics.show()

    def apply_problems_state(self, state: ProblemsViewState) -> None:
        self.problems_model.update_state(state)
        self.problems_proxy.invalidateFilter()
        self.problems_tree.expandAll()
        for r in range(self.problems_proxy.rowCount()):  # headings use the whole width
            section = self.problems_proxy.index(r, 0)
            self.problems_tree.setFirstColumnSpanned(r, QModelIndex(), True)
            for f in range(self.problems_proxy.rowCount(section)):
                self.problems_tree.setFirstColumnSpanned(f, section, True)
        self._on_problem_selected(self.problems_tree.currentIndex(), QModelIndex())  # its message may be gone
        QTimer.singleShot(0, self, self._show_first_problem)
        total = problems_total(state)
        self.lbl_problems_badge.setText(f"Problems: {total}")
        self._set_tab_label(2, f"Problems  {total}" if total else "Problems")
        for label, btn in self._section_buttons.items():
            btn.setText(
                PROBLEM_SECTION_COUNT_FORMAT.format(
                    label=label.replace("&", "&&"),  # a lone & is a shortcut mark
                    count=self.problems_model.section_counts().get(label, 0),
                )
            )

    def _show_first_problem(self) -> None:
        """The small panel has room for two or three rows: start at a message, not at headings."""
        if self.problems_tree.currentIndex().isValid():
            return  # the teacher is reading one
        for r in range(self.problems_proxy.rowCount()):
            files = self.problems_proxy.index(r, 0)
            first = self.problems_proxy.index(0, 0, self.problems_proxy.index(0, 0, files))
            if first.isValid():
                self.problems_tree.scrollTo(first, QTreeView.ScrollHint.PositionAtTop)
                return

    def set_benchmark_implementations(self, count: int) -> None:
        """Fewer than two: the page explains and offers Add implementation… instead of results."""
        few = count < 2 and self.bench_model.rowCount() == 0
        self.bench_empty.setVisible(few)
        self.bench_split.setVisible(not few)
        self.btn_run_bench.setEnabled(count >= 2 and not self.btn_cancel_bench.isVisible())
        self.btn_run_bench.setToolTip("" if count >= 2 else "Add at least two implementations first.")

    def apply_benchmark_state(self, state: BenchmarkViewState) -> None:
        self.bench_model.update_state(state)
        self.bench_chart.update_state(state)
        self.bench_progress.setVisible(state.running)
        self.btn_cancel_bench.setVisible(state.running)
        self.btn_run_bench.setEnabled(not state.running)
        self.lbl_bench_live.setVisible(state.running)
        if state.running:
            self.lbl_bench_live.setText(benchmark_live_text(state))
        if state.rows:
            self.bench_empty.hide()
            self.bench_split.show()
        if state.progress is not None:
            self.bench_progress.setValue(round(state.progress * 100))
        if state.caption:
            self.lbl_bench_disclaimer.setText(state.caption)

    # -- Internal Slots ---------------------------------------------------

    def _populate_history_menu(self) -> None:
        self._history_menu.clear()
        entries = self._run_history_provider()
        if not entries:
            act = self._history_menu.addAction("No runs recorded in this session")
            act.setEnabled(False)
            return
        for ent in entries:
            act = self._history_menu.addAction(
                f"[{ent.timestamp_utc}] {Path(ent.source_file).name or 'run'} — {ent.summary.message} ({ent.elapsed_s:.2f}s)"
            )
            act.setEnabled(False)

    def _on_build_log_double_click(self, event) -> None:
        QPlainTextEdit.mouseDoubleClickEvent(self.build_log, event)
        line_txt = self.build_log.textCursor().block().text()
        m = _FILE_LINE_RE.search(line_txt)
        if m:
            self.location_activated.emit(m.group(1), int(m.group(2)))

    def _sync_no_problems(self, *_args) -> None:
        empty = self.problems_proxy.rowCount() == 0
        self.lbl_no_problems.setVisible(empty)
        self.problems_tree.setVisible(not empty)

    def _sync_problem_filters(self) -> None:
        selected = {label for label, btn in self._section_buttons.items() if btn.isChecked()}
        self.problems_proxy.set_sections(selected)

    def _selected_problem(self) -> Optional[ProblemItem]:
        idx = self.problems_tree.currentIndex()
        if not idx.isValid():
            return None
        src_idx = self.problems_proxy.mapToSource(idx)
        return self.problems_model.item_at(src_idx)

    def _on_problem_selected(self, current: QModelIndex, _prev: QModelIndex) -> None:
        del current
        item = self._selected_problem()
        if item is None:
            self.lbl_problem_why.setText("Select an item to see details.")
            self.problem_detail_bar.setVisible(False)
            self._make_room_for_details()
            self.btn_open_ref_loc.setEnabled(False)
            self.btn_mark_intentional.setEnabled(False)
            self.btn_dismiss_prob.setEnabled(False)
            return
        self.lbl_problem_why.setText("  ·  ".join(t for t in (item.message, item.why) if t))
        self.problem_detail_bar.setVisible(True)
        self._make_room_for_details()
        self.btn_open_ref_loc.setEnabled(item.reference_location is not None)
        self.btn_mark_intentional.setEnabled(
            item.category in (DiagnosticCategory.DIFFERS_FROM_REFERENCE, DiagnosticCategory.POSSIBLY_OMITTED)
            and not item.intentional
        )
        self.btn_dismiss_prob.setEnabled(True)
        self.btn_dismiss_prob.setText("Restore" if (item.dismissed or item.intentional) else "Dismiss")

    def _make_room_for_details(self) -> None:
        """The details open below the list: a small panel grows a little, so the list stays."""
        if self._collapsed:
            return
        low, bar = self._tokens.size("bottom_panel_min"), self.problem_detail_bar
        if not bar.isHidden():
            details = max(bar.sizeHint().height(), bar.layout().totalHeightForWidth(max(200, self.width())))
            strip = self.height() - self.tabs.height()
            low = max(low, strip + self.problem_chips.sizeHint().height() + self.problems_tree.minimumHeight() + details)
        self.setMinimumHeight(low)

    def _on_problem_activated(self, proxy_index: QModelIndex) -> None:
        src_idx = self.problems_proxy.mapToSource(proxy_index)
        item = self.problems_model.item_at(src_idx)
        if item is not None and item.file:
            self.location_activated.emit(item.file, max(1, item.line))

    def _jump_to_selected_ref(self) -> None:
        item = self._selected_problem()
        if item is not None and item.reference_location is not None:
            self.location_activated.emit(
                item.reference_location.file,
                max(1, item.reference_location.line),
            )

    def _mark_selected_intentional(self) -> None:
        item = self._selected_problem()
        if item is not None:
            self.intentional_problem_requested.emit(item.id)

    def _dismiss_selected_problem(self) -> None:
        item = self._selected_problem()
        if item is None:
            return
        if item.dismissed or item.intentional:
            self.restore_problem_requested.emit(item.id)
        else:
            self.dismiss_problem_requested.emit(item.id)

    def _export_benchmark_csv(self) -> None:
        rows = self.bench_model._state.rows
        if not rows:
            return
        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Export Benchmark Results CSV",
            "benchmark_results.csv",
            "CSV Files (*.csv)",
        )
        if not dest:
            return
        with open(dest, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(
                ["implementation", "language", "toolchain", "flags", "repetitions", "median_ns", "min_ns", "max_ns", "iqr_ns", "peak_memory_bytes", "correctness", "notes"]
            )
            for r in rows:
                writer.writerow(
                    [r.implementation_id, r.language, r.toolchain, r.flags, r.repetitions, r.median_ns, r.min_ns, r.max_ns, r.iqr_ns, r.peak_memory_bytes, r.correctness.value, r.notes]
                )
