"""v2.9.1 stage 7: Benchmark, its results and Complexity Studio, as drawn."""
from __future__ import annotations

import math
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QGroupBox, QLabel

from application.benchmark_service import ImplementationSpec
from application.complexity_service import run_study
from contracts.enums import Correctness
from contracts.view_states import BenchmarkRow, BenchmarkViewState
from ui.widgets.dialog_shell import DialogShell


def _pump(n: int = 4) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _words(w) -> str:
    return "\n".join(x.text() for x in w.findChildren(QLabel) if x.isVisibleTo(w))


# -- Benchmark -----------------------------------------------------------------------------------

IMPLS = [ImplementationSpec(id="c_ver", path="src/main.c", language="C"),
         ImplementationSpec(id="py_ver", path="src/sort_demo.py", language="Python"),
         ImplementationSpec(id="java_ver", path="src/Sort.java", language="Java")]


@pytest.fixture
def bench(themed):
    from ui.dialogs.system_dialogs import BenchmarkDialog

    dlg = BenchmarkDialog(IMPLS)
    dlg.setModal(False)
    dlg.show()
    _pump()
    yield dlg
    dlg.close()
    dlg.deleteLater()


def test_benchmark_lists_the_versions_with_ticks_and_one_baseline(bench) -> None:
    assert isinstance(bench, DialogShell) and bench.lbl_purpose.text() == "Time two or more versions on the same input."
    words = _words(bench)
    for text in ("Versions to compare", "main.c", "Python", "Warm-up runs", "Timed runs", "Stop after", "Input size",
                 "Input for every run (optional)"):
        assert text in words, text
    assert not bench.findChildren(QGroupBox)
    assert bench.versions.checked() == [i.path for i in IMPLS]
    assert bench.versions.baseline == "src/main.c"
    bench.versions.row("src/sort_demo.py").btn_baseline.click()
    assert bench.versions.baseline == "src/sort_demo.py"
    assert not bench.versions.row("src/sort_demo.py").chip.isHidden()
    assert bench.versions.row("src/main.c").chip.isHidden()


def test_benchmark_needs_two_versions_and_says_so(bench) -> None:
    bench.versions.box("src/main.c").setChecked(False)
    bench.versions.box("src/Sort.java").setChecked(False)
    assert not bench.btn_run.isEnabled() and "two" in bench.lbl_warn.text() and not bench.lbl_warn.isHidden()
    assert bench.versions.baseline == "src/sort_demo.py", "an unticked version cannot be the baseline"
    bench.versions.box("src/main.c").setChecked(True)
    assert bench.btn_run.isEnabled() and bench.lbl_warn.isHidden()


def test_benchmark_hands_over_what_was_chosen(bench) -> None:
    bench.versions.box("src/Sort.java").setChecked(False)
    bench.versions.row("src/sort_demo.py").btn_baseline.click()
    bench.spin_reps.setValue(5)
    bench.stdin_box.setPlainText("3 1 2")
    bench.btn_run.click()
    spec = bench.benchmark_spec
    assert spec.implementations == ("src/main.c", "src/sort_demo.py") and spec.baseline == "src/sort_demo.py"
    assert spec.repetitions == 5 and spec.input_size is None and bench.input_bytes == b"3 1 2"


# -- Benchmark results ---------------------------------------------------------------------------

def _row(name: str, language: str, median: int, **k) -> BenchmarkRow:
    return BenchmarkRow(name, language, input_size=1000, repetitions=15, median_ns=median,
                        min_ns=int(median * .95), max_ns=int(median * 1.1), **k)


C_ROW, PY_ROW = _row("main.c", "C", 420_000), _row("sort_demo.py", "Python", 6_100_000)


def test_the_result_is_said_in_a_sentence() -> None:
    from ui.panes.benchmark_page import headline, verdict

    state = BenchmarkViewState(rows=(C_ROW, PY_ROW))
    assert headline(state) == "Median of 15 runs, input size 1,000."
    assert verdict(state) == ("C was about 14.5 times faster on this input.", "success")
    two_c = BenchmarkViewState(rows=(_row("bubble.c", "C", 300), _row("quick.c", "C", 100)))
    assert verdict(two_c)[0] == "quick.c was about 3 times faster on this input."
    three = BenchmarkViewState(rows=(C_ROW, PY_ROW, _row("Sort.java", "Java", 840_000)))
    assert verdict(three)[0] == "main.c was fastest: about 2 times faster than Sort.java and 14.5 times faster than sort_demo.py."
    same = BenchmarkViewState(rows=(_row("a.c", "C", 100_000), _row("b.c", "C", 102_000)))
    assert verdict(same) == ("Both took about the same time on this input.", "")


def test_a_wrong_answer_is_said_before_any_speed() -> None:
    from ui.panes.benchmark_page import verdict

    wrong = _row("sort_demo.py", "Python", 100, correctness=Correctness.FAILED)
    text, tone = verdict(BenchmarkViewState(rows=(C_ROW, wrong)))
    assert tone == "warning" and text == "sort_demo.py did not give the same answer as the baseline, so it is not compared."
    assert verdict(BenchmarkViewState(rows=(C_ROW,)))[0] == ""
    assert verdict(BenchmarkViewState(rows=(C_ROW, PY_ROW), running=True))[0] == "", "not before the run is over"


def test_the_results_page_shows_four_columns_and_keeps_the_rest(teacher_win) -> None:
    w = teacher_win
    bp = w.bottom_panel
    w.execute_command("tools.benchmark")
    bp.apply_benchmark_state(BenchmarkViewState(rows=(C_ROW, PY_ROW)))
    _pump()
    page = bp.bench_page
    table = bp.bench_table

    def shown() -> list[str]:
        return [table.model().headerData(c, table.horizontalHeader().orientation()) for c in range(table.model().columnCount())
                if not table.isColumnHidden(c)]

    assert shown() == ["Version", "Median", "Fastest", "Slowest"]
    page.btn_details.click()
    assert {"Language", "Middle half", "Peak memory", "Runs", "Right answer", "Notes"} <= set(shown())
    assert page.lbl_verdict.text() == "C was about 14.5 times faster on this input."
    assert page.btn_run_bench.text() == "Run again" and page.btn_bench_projector.text() == "Show on projector"
    assert page.btn_bench_projector.objectName() == "primaryButton"
    bp.apply_benchmark_state(BenchmarkViewState())
    assert page.btn_run_bench.text() == "Run benchmark" and not page.btn_bench_projector.isEnabled()


# -- Complexity Studio ---------------------------------------------------------------------------

@pytest.fixture
def studio(themed):
    from domain.complexity_estimate import N, NLOGN, ONE, Cost, Estimate
    from ui.dialogs.complexity_studio import ComplexityStudioDialog

    expected = {"src/bubble.c": Estimate(Cost(poly=2), ONE, ("nested loops",)),
                "src/quick.c": Estimate(NLOGN, N, ("divide and conquer",))}

    def start(spec, on_progress, on_done):
        def round_(n, _data):
            return {"src/bubble.c": (2.0 * n * n, 4_000_000), "src/quick.c": (400.0 * n * math.log2(n), 4_000_000 + 64 * n)}

        on_done(run_study(spec, round_, on_progress=on_progress))

    projected = []
    dlg = ComplexityStudioDialog(["src/bubble.c", "src/quick.c"], start_study=start, expected_for=expected.get,
                                 show_on_projector=projected.append, test_run=lambda *a: None)
    dlg.projected = projected
    dlg.setModal(False)
    dlg.show()
    _pump()
    yield dlg
    dlg.close()
    dlg.deleteLater()


def test_complexity_setup_is_plain_words_on_cards(studio) -> None:
    assert isinstance(studio, DialogShell) and studio.lbl_purpose.text() == "How run time grows as the input gets bigger."
    words = _words(studio)
    for text in ("Versions to compare", "bubble.c", "The code suggests O(n²)", "Smallest input", "Biggest input", "Sizes", "Runs of each"):
        assert text in words, text
    assert not studio.findChildren(QGroupBox) and "stdin" not in words
    assert studio.btn_run.text() == "Run study"


def test_complexity_results_read_as_drawn(studio) -> None:
    studio.run()
    _pump()
    words = _words(studio)
    assert studio.lbl_cross.text() == "quick.c overtakes bubble.c at about 2,200 items."
    slow = studio.result_row("src/bubble.c")
    assert slow.lbl_title.text() == "bubble.c" and slow.lbl_line.text().endswith("at 10,000 items. The code suggests O(n²) too.")
    assert slow.chip.text() == "O(n²), very good fit"
    assert "bubble.c  O(n²)" in words
    assert studio.table.isHidden()
    studio.btn_details.click()
    assert not studio.table.isHidden()
    assert studio.btn_run.text() == "Run again" and studio.btn_run.objectName() != "primaryButton"
    assert studio.btn_projector.text() == "Show on projector" and studio.btn_projector.objectName() == "primaryButton"


def test_complexity_time_memory_and_log_scale(studio) -> None:
    from ui.dialogs.complexity_studio import MEMORY, TIME

    studio.run()
    studio.btn_memory.click()
    assert studio.chart.graph_metric == MEMORY and studio.result_row("src/bubble.c").chip.text() == "Stays level"
    studio.btn_time.click()
    assert studio.chart.graph_metric == TIME
    studio.btn_log.click()
    assert studio.chart.log_log
    studio.btn_back_setup.click()
    assert studio.view_stack.currentIndex() == 0
    assert not studio.btn_view_results.isHidden()
    studio.btn_view_results.click()
    studio.btn_projector.click()
    assert studio.projected == [studio.chart]
    assert [a.text() for a in studio.btn_export.menu().actions()] == ["Spreadsheet (CSV)", "R script"]


def test_an_unclear_result_never_names_a_curve(studio) -> None:
    from application.complexity_service import StudyResult
    from domain.complexity import FitResult, ModelFit

    flat = FitResult(ModelFit("1", 0.0, 1e7, 0.0, 0.05), (ModelFit("1", 0.0, 1e7, 0.0, 0.05),), (("1", 1.0),), flat=True, points=5)
    studio.show_result(StudyResult(sizes=[10, 100, 1000], series={"a.py": [1e7] * 3, "bad.py": [None] * 3}, fits={"a.py": flat},
                                   failures={"bad.py": "N = 10: exited with code 2: NameError"}, suggested_max_n={"a.py": 10_000}))
    assert studio.result_row("a.py").chip.text() == "Not clear yet"
    assert studio.result_row("bad.py").chip.text() == "Failed" and "NameError" in studio.result_row("bad.py").lbl_line.text()
    assert not studio.btn_apply_n.isHidden() and "10,000" in studio.btn_apply_n.text()


def test_the_graph_leaves_room_for_the_results_under_it(studio) -> None:
    studio.run()
    _pump(8)
    area = studio.view_stack.currentWidget()
    assert area.verticalScrollBar().maximum() == 0, (area.widget().height(), area.viewport().height(), studio.chart.height(),
                                                    studio.chart.sizeHint().height(), studio.result_card.height())
    assert studio.result_card.height() >= 2 * 52, "both results can be read"
    assert not studio.btn_test.isDefault() and not studio.btn_time.autoDefault(), "one blue button"
