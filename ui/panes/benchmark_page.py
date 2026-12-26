"""Benchmark results (drawn for v2.9.1): bars, one plain sentence, and a small table with the rest behind it."""
from __future__ import annotations

from PySide6.QtCore import QSortFilterProxyModel, Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from contracts.enums import Correctness
from contracts.view_states import BenchmarkRow, BenchmarkViewState
from ui import chrome
from ui.models.benchmark_model import MORE_COLUMNS, SORT_ROLE, BenchmarkTableModel
from ui.widgets.benchmark_chart import BenchmarkChart
from ui.widgets.info_line import InfoLine


def headline(state: BenchmarkViewState) -> str:
    """"Median of 15 runs, input size 1,000.\""""
    if not state.rows:
        return ""
    runs = {r.repetitions for r in state.rows if r.repetitions}
    sizes = {r.input_size for r in state.rows}
    text = f"Median of {next(iter(runs))} runs" if len(runs) == 1 else "Median of the timed runs"
    size = next(iter(sizes)) if len(sizes) == 1 else None
    return f"{text}, input size {size:,}." if size is not None else f"{text}."


def _times(slower: BenchmarkRow, faster: BenchmarkRow) -> str:
    ratio = slower.median_ns / max(1, faster.median_ns)
    return f"{ratio:,.0f}" if ratio >= 100 else f"{ratio:.1f}".removesuffix(".0")


def verdict(state: BenchmarkViewState) -> tuple[str, str]:
    """The result in one sentence and its tone. A wrong answer is said first: its speed means nothing."""
    if state.running:
        return "", ""
    wrong = [r.implementation_id for r in state.rows if r.correctness is Correctness.FAILED]
    if wrong:
        one = len(wrong) == 1
        return (f"{' and '.join(wrong)} did not give the same answer as the baseline, "
                f"so {'it is' if one else 'they are'} not compared.", "warning")
    timed = sorted((r for r in state.rows if r.median_ns), key=lambda r: r.median_ns)
    if len(timed) < 2:
        return "", ""
    fast, slow = timed[0], timed[-1]
    if slow.median_ns < fast.median_ns * 1.05:
        return f"{'Both' if len(timed) == 2 else 'All of them'} took about the same time on this input.", ""
    if len(timed) == 2:
        name = fast.language if fast.language and fast.language != slow.language else fast.implementation_id
        return f"{name} was about {_times(slow, fast)} times faster on this input.", "success"
    others = [f"{_times(r, fast)} times faster than {r.implementation_id}" for r in timed[1:]]
    return f"{fast.implementation_id} was fastest: about {', '.join(others[:-1])} and {others[-1]}.", "success"


class BenchmarkPage(QWidget):
    def __init__(self, live_text, parent: QWidget) -> None:
        super().__init__(parent)
        self._live_text = live_text
        self.setAccessibleName("Benchmark results")
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 10)
        root.setSpacing(10)

        # Nothing to compare: say why and offer the fix.
        self.empty = QFrame(self)
        self.empty.setObjectName("emptyStateCard")
        el = QVBoxLayout(self.empty)
        el.setContentsMargins(24, 24, 24, 24)
        el.setSpacing(12)
        self.lbl_empty = QLabel("A benchmark times two or more versions of the same program. "
                                "This project has fewer than two that can run.", self.empty)
        self.lbl_empty.setWordWrap(True)
        self.lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.btn_add_version = QPushButton("Add a version", self.empty)
        self.btn_add_version.setObjectName("primaryButton")
        el.addStretch(1)
        el.addWidget(self.lbl_empty)
        el.addWidget(self.btn_add_version, 0, Qt.AlignmentFlag.AlignHCenter)
        el.addStretch(1)
        self.empty.hide()
        root.addWidget(self.empty, 1)

        self.lbl_headline = QLabel("", self)
        self.lbl_headline.setObjectName("shellPurpose")
        root.addWidget(self.lbl_headline)

        self.results = QScrollArea(self)
        self.results.setObjectName("bareScroll")
        self.results.setWidgetResizable(True)
        self.results.setFrameShape(QFrame.Shape.NoFrame)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inside = QWidget(self.results)
        inside.setObjectName("plainPage")
        col = QVBoxLayout(inside)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(10)
        self.chart = BenchmarkChart(inside)
        self.chart.show_caption = False
        col.addWidget(self.chart)
        self.lbl_verdict = InfoLine("", "success", "trending-up", inside)
        self.lbl_verdict.hide()
        col.addWidget(self.lbl_verdict)

        self.table_card = QFrame(inside)
        self.table_card.setObjectName("cardSurface")
        tl = QVBoxLayout(self.table_card)
        tl.setContentsMargins(6, 6, 6, 6)
        self.model = BenchmarkTableModel(self)
        self.sort = QSortFilterProxyModel(self)
        self.sort.setSourceModel(self.model)
        self.sort.setSortRole(SORT_ROLE)
        self.table = QTableView(self.table_card)
        self.table.setObjectName("bareTable")
        self.table.setModel(self.sort)
        self.table.setSortingEnabled(True)
        self.table.setShowGrid(False)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setAccessibleName("Benchmark results table")
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        tl.addWidget(self.table)
        col.addWidget(self.table_card)
        self.lbl_note = QLabel("", inside)
        self.lbl_note.setObjectName("softText")
        self.lbl_note.setWordWrap(True)
        col.addWidget(self.lbl_note)
        col.addStretch(1)
        self.results.setWidget(inside)
        inside.setAutoFillBackground(False)
        root.addWidget(self.results, 1)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.btn_export_csv = QPushButton("Export CSV", self)
        self.btn_details = QPushButton("All details", self)
        self.btn_details.setCheckable(True)
        self.btn_details.setToolTip("Show the language, memory, number of runs and notes too")
        for b in (self.btn_export_csv, self.btn_details):
            b.setObjectName("ghostButton")
            foot.addWidget(b)
        self.progress = QProgressBar(self)
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.setMaximumWidth(140)
        foot.addWidget(self.progress)
        self.lbl_live = QLabel("", self)  # which file, which run, how long is left (spec 2.7)
        self.lbl_live.setObjectName("softText")
        self.lbl_live.setAccessibleName("Benchmark progress")
        foot.addWidget(self.lbl_live, 1)
        foot.addStretch(1)
        self.btn_cancel_bench = QPushButton("Cancel", self)
        self.btn_cancel_bench.setObjectName("ghostButton")
        self.btn_run_bench = QPushButton("Run benchmark", self)
        self.btn_bench_projector = QPushButton("Show on projector", self)
        self.btn_bench_projector.setToolTip("Draw these bars full size on the projector, also while it runs")
        for b in (self.btn_cancel_bench, self.btn_run_bench, self.btn_bench_projector):
            foot.addWidget(b)
        root.addLayout(foot)

        self.btn_details.toggled.connect(self._show_columns)
        self._count = 2
        self._show_columns(False)
        self.apply(BenchmarkViewState())

    def _show_columns(self, everything: bool) -> None:
        for column in MORE_COLUMNS:
            self.table.setColumnHidden(column, not everything)
        self.table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if everything else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents if everything else QHeaderView.ResizeMode.Stretch)
        head.setStretchLastSection(everything)
        self._fit_table()

    def _fit_table(self) -> None:
        """As tall as its rows: the page scrolls, not a table inside it."""
        rows = max(1, self.sort.rowCount()) * self.table.verticalHeader().defaultSectionSize()
        self.table.setFixedHeight(self.table.horizontalHeader().sizeHint().height() + rows + 18)

    def set_runnable(self, count: int) -> None:
        """Fewer than two versions and no result yet: the page explains instead."""
        self._count = count
        few = count < 2 and self.model.rowCount() == 0
        self.empty.setVisible(few)
        self.results.setVisible(not few)
        self.lbl_headline.setVisible(not few)
        self.btn_run_bench.setEnabled(count >= 2 and self.btn_cancel_bench.isHidden())
        self.btn_run_bench.setToolTip("" if count >= 2 else "Add at least two versions first")

    def apply(self, state: BenchmarkViewState) -> None:
        self.model.update_state(state)
        self.chart.update_state(state)
        there = bool(state.rows)
        self.lbl_headline.setText(headline(state) or "Choose two or more versions and time them on the same input.")
        text, tone = verdict(state)
        self.lbl_verdict.say(text, tone)
        self.lbl_verdict.setVisible(bool(text))
        self.table_card.setVisible(there)
        self.lbl_note.setText(" ".join(p for p in (state.caption, *state.warnings) if p) if there else "")
        self.lbl_note.setVisible(bool(self.lbl_note.text()))
        self._fit_table()
        for w in (self.progress, self.lbl_live, self.btn_cancel_bench):
            w.setVisible(state.running)
        self.lbl_live.setText(self._live_text(state) if state.running else "")
        if state.progress is not None:
            self.progress.setValue(round(state.progress * 100))
        for b in (self.btn_export_csv, self.btn_details):
            b.setVisible(there)
        # The one blue button is the next thing to do: run first, then show the class.
        self.btn_run_bench.setText("Run again" if there else "Run benchmark")
        self.btn_run_bench.setEnabled(not state.running and (there or self._count >= 2))
        self.btn_bench_projector.setEnabled(there or state.running)
        busy = there or state.running
        for button, main in ((self.btn_bench_projector, busy), (self.btn_run_bench, not busy)):
            name = "primaryButton" if main else ""
            if button.objectName() != name:
                button.setObjectName(name)
                chrome.repolish((button,))
        if there:
            self.empty.hide()
            self.results.show()
            self.lbl_headline.show()
