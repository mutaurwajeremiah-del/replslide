"""Slice E (spec 2.7): bottom panel = Terminal / Output / Problems; tool pages are Lab tool tabs;
Clear resets the Stopped chip; waiting-for-input state; Benchmark empty state and live line;
Execution Lens view dropdown."""
from __future__ import annotations

from PySide6.QtWidgets import QApplication

from application.execution_lens import LensState, LensViewState
from contracts.enums import RunEnd, RunState, StreamTag
from contracts.view_states import (
    WAITING_FOR_INPUT_HINT,
    BenchmarkViewState,
    OutputLine,
    RunSummary,
    RunViewState,
)
from ui.panes.bottom_panel import benchmark_live_text


def _flush() -> None:
    for _ in range(4):
        QApplication.processEvents()


def _running(run_id: str, lines=("hello",)) -> RunViewState:
    return RunViewState(
        state=RunState.RUNNING,
        run_id=run_id,
        output_stream=tuple(OutputLine(i + 1, StreamTag.STDOUT, t) for i, t in enumerate(lines)),
    )


def _stopped(run_id: str) -> RunViewState:
    return RunViewState(
        state=RunState.FINISHED, run_id=run_id, summary=RunSummary(kind=RunEnd.STOPPED, message="Stopped.")
    )


def test_bottom_tabs_are_terminal_output_problems_only(teacher_win) -> None:
    bp = teacher_win.bottom_panel
    names = [bp.tab_strip.tabText(i) for i in range(bp.tab_strip.count())]
    assert names[:2] == ["Terminal", "Output"] and names[2].startswith("Problems") and len(names) == 3
    for page in (bp.bench_page, bp.visualizer, bp.lens):
        assert bp.tabs.indexOf(page) < 0
    # Stop / EOF / Clear / History moved beside the input line.
    for b in (bp.btn_term_stop, bp.btn_term_eof, bp.btn_term_clear, bp.btn_history):
        assert b.parentWidget() is bp.console
    assert bp.lbl_cmd_preview.text() == bp.READY_TEXT and "Ctrl+F5" in bp.READY_TEXT


def test_clear_resets_stopped_chip_and_keeps_history(teacher_win) -> None:
    w = teacher_win
    bp = w.bottom_panel
    history_before = list(bp._run_history_provider())
    bp.apply_run_state(_running("r1"))
    bp.apply_run_state(_stopped("r1"))
    _flush()
    assert bp.lbl_status_chip.text() == "Stopped."
    # Clear is available from the ribbon / Run menu without focusing the console first.
    en = w.controller.command_enablement(
        console_focus=False, console_has_content=bp.has_clearable_content()
    )["run.clear_console"]
    assert en.enabled
    w.execute_command("run.clear_console")
    _flush()
    assert bp.lbl_status_chip.text() == "Idle"
    assert bp.console.output.toPlainText() == ""
    assert list(bp._run_history_provider()) == history_before  # Clear never touches History
    assert not bp.has_clearable_content()
    # The next run drives the chip again.
    bp.apply_run_state(_running("r2"))
    assert bp.lbl_status_chip.text() == "Running"


def test_clear_while_running_keeps_the_live_chip(teacher_win) -> None:
    bp = teacher_win.bottom_panel
    bp.apply_run_state(_running("r3"))
    bp.clear_terminal()
    assert bp.lbl_status_chip.text() == "Running"


def test_waiting_for_input_chip_and_hint(teacher_win) -> None:
    bp = teacher_win.bottom_panel
    st = RunViewState(state=RunState.RUNNING, run_id="r4", waiting_hint=WAITING_FOR_INPUT_HINT)
    bp.apply_run_state(st)
    _flush()
    assert bp.lbl_status_chip.text() == "Waiting for input"
    assert bp.console.waiting_label.text() == WAITING_FOR_INPUT_HINT
    assert bp.console.input.isEnabled()


def test_output_opens_a_folded_panel_at_compact(teacher_win) -> None:
    w = teacher_win
    bp = w.bottom_panel
    bp.set_collapsed(True)
    asked: list[str] = []
    bp.size_preset_requested.connect(asked.append)
    w._on_run_state(_running("r5", ("out",)))
    assert not bp.is_collapsed and asked[-1] == "compact"


def test_tools_ribbon_opens_tool_tabs_in_the_lab(teacher_win) -> None:
    w = teacher_win
    wb = w.workbench
    for cmd, key in (("tools.visualizer", "visualizer"), ("tools.execution_lens", "lens")):
        w.execute_command(cmd)
        _flush()
        assert wb.active_tool == key and wb.tool_stack.isVisible()
        # 2.9.0: the Execution Lens points at lines of the code, so the code stays beside it.
        assert wb.editor_host.isVisible() == (key == "lens")
    assert wb.tool_tab_bar.count() == 2
    # A file tab click goes back to the editor; the tool tab stays open.
    wb.tab_bar.tabBarClicked.emit(0)
    _flush()
    assert wb.active_tool is None and wb.editor_host.isVisible() and wb.has_tool_tab("lens")
    wb.close_tool_tab("lens")
    wb.close_tool_tab("visualizer")
    assert not wb.tool_tab_bar.isVisible()


def test_benchmark_tab_empty_state_offers_add_implementation(teacher_win, monkeypatch) -> None:
    w = teacher_win
    bp = w.bottom_panel
    monkeypatch.setattr(w.controller, "runnable_project_files", lambda: [])
    w.execute_command("tools.benchmark")
    _flush()
    assert w.workbench.active_tool == "benchmark"
    assert bp.bench_empty.isVisible() and not bp.bench_split.isVisible()
    asked: list[str] = []
    monkeypatch.setattr(w, "execute_command", lambda cid, *a, **k: asked.append(cid))
    bp.btn_bench_add_impl.click()
    assert asked == ["file.new_file"]


def test_benchmark_live_text_and_projector_button_during_run(teacher_win) -> None:
    bp = teacher_win.bottom_panel
    st = BenchmarkViewState(
        running=True, progress=0.1, current_file="src/bubble_sort.c", input_size=10000,
        completed=2, total=20, elapsed_s=4.2, eta_s=21.0,
    )
    assert benchmark_live_text(st) == "bubble_sort.c · N = 10,000 · run 3 of 20 · 0:04 elapsed · about 0:21 left"
    bp.apply_benchmark_state(st)
    assert bp.btn_bench_projector.isEnabled()
    assert not bp.lbl_bench_live.isHidden() and bp.lbl_bench_live.text().startswith("bubble_sort.c")


def test_execution_lens_has_one_view_dropdown_and_its_own_empty_state(teacher_win) -> None:
    lens = teacher_win.bottom_panel.lens
    assert [lens.view_combo.itemText(i) for i in range(lens.view_combo.count())] == [
        "Variables", "Call Stack", "Visualization", "Output"
    ]
    lens.apply(LensViewState())
    assert not lens.empty.isHidden() and lens.views.isHidden()
    assert "Runs a Python, C or C++ file line by line" in lens.lbl_empty.text() and "@viz" not in lens.lbl_empty.text()
    for b, text in ((lens.btn_trace, "Run trace"), (lens.btn_stop, "Stop"), (lens.btn_reset, "Restart"),
                    (lens.btn_back, "Back"), (lens.btn_step, "Step"), (lens.btn_over, "Step over"),
                    (lens.btn_end, "End")):
        assert b.text() == text and b.toolTip()
    lens.set_view("Call Stack")
    assert lens.views.currentWidget() is lens.stack
    lens.apply(LensViewState(state=LensState.FAILED, message="No Python found."))
    assert lens.lbl_empty.text() == "No Python found."


def test_complexity_studio_inconclusive_failure_baseline_and_test_n10(app) -> None:
    from application.complexity_service import StudyResult
    from domain.complexity import ModelFit, FitResult
    from domain.complexity_estimate import Cost, Estimate, ONE
    from ui.dialogs.complexity_studio import ComplexityStudioDialog

    fit_flat = FitResult(
        ModelFit("1", 0.0, 1e7, 0.0, 0.05),
        (ModelFit("1", 0.0, 1e7, 0.0, 0.05),),
        (("1", 1.0),),
        flat=True,
        points=5,
    )
    res = StudyResult(
        sizes=[10, 50, 100, 500, 1000],
        series={"a.py": [1e7] * 5, "bad.py": [None] * 5},
        fits={"a.py": fit_flat},
        notes=["a.py: runtime barely grows with N (~10.0 ms start-up/input baseline dominates). Try N up to 10,000."],
        failures={"bad.py": "N = 10: exited with code 2: NameError"},
        baseline_ns={"a.py": 1e7},
        suggested_max_n={"a.py": 10_000},
    )
    called_test = []
    est_q = Estimate(ONE, ONE, ("unclear",), "Python", unknown=True, unknown_reason="dynamic eval()")
    dlg = ComplexityStudioDialog(
        ["a.py", "bad.py"],
        start_study=lambda *_a: None,
        expected_for=lambda p: est_q if p == "bad.py" else None,
        test_run=lambda paths, data, cb: (called_test.append((list(paths), data)), cb([(paths[0], "42", "", 0)])),
    )
    dlg.show()
    # 2-column splitter & generous >=80% screen size
    assert dlg.body_split.count() == 2 and dlg.right_split.count() == 2
    dlg.show_result(res)
    # Row 0: Inconclusive rule — no O(...) or %; Apply larger N visible and updates spin_to
    assert dlg.table.item(0, 1).text() == "Inconclusive"
    assert dlg.table.item(0, 2).text() == "—"
    assert dlg.table.item(0, 3).text() == "—"
    assert not dlg.btn_apply_n.isHidden()
    dlg.btn_apply_n.click()
    assert dlg.spin_to.value() == 10_000
    # Row 1: Failure reason & '?' unknown expected column
    assert dlg.table.item(1, 1).text() == "Failed"
    assert "NameError" in dlg.table.item(1, 1).toolTip()
    assert dlg.table.item(1, 4).text() == "?"
    assert "dynamic eval" in dlg.table.item(1, 4).toolTip()
    # Test with N=10
    dlg.btn_test.click()
    assert called_test and not dlg.test_output.isHidden()
    assert "42" in dlg.test_output.toPlainText()
    dlg.close()


def test_tools_complexity_studio_opens_as_lab_tab_and_unknown_hint(teacher_win) -> None:
    w = teacher_win
    w.execute_command("tools.complexity_studio")
    _flush()
    assert w.workbench.active_tool == "complexity"
    assert w.workbench.has_tool_tab("complexity")
    from domain.complexity_estimate import Estimate, ONE

    w.complexity_hints._show("mystery.py", Estimate(ONE, ONE, (), "Python", unknown=True, unknown_reason="while True loop"), stale=False)
    assert w.complexity_hints.button.text() == "?"
    assert "while True loop" in w.complexity_hints.button.toolTip()
