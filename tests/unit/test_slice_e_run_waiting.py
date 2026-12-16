"""Slice E (spec 2.7): a quiet program that reads stdin shows "Waiting for input", and a timeout
while it waits says so; Clear's enablement no longer needs console focus."""
from __future__ import annotations

from pathlib import Path

from contracts.enums import RunEnd, RunState
from contracts.view_states import WAITING_FOR_INPUT_HINT
from domain.stdin_usage import reads_stdin
from infrastructure.execution.output_pipeline import IdleHint
from infrastructure.execution.run_state import describe_summary
from contracts.view_states import RunSummary
from contracts.testing import FakeClock
from tests.unit.test_execution_service import make_service


def test_reads_stdin_detects_real_calls_and_ignores_comments_and_strings() -> None:
    assert reads_stdin('int main(){int n; scanf("%d", &n);}', "c")
    assert reads_stdin("#include <iostream>\nint main(){int n; std::cin >> n;}", "cpp")
    assert reads_stdin("int main(){ char b[9]; fgets(b, 9, stdin); }", ".c")
    assert reads_stdin("n = int(input())", "py")
    assert reads_stdin("import sys\ndata = sys.stdin.read()", "py")
    assert not reads_stdin('int main(){ /* scanf("%d") */ printf("scanf"); }', "c")
    assert not reads_stdin("// cin >> x\nint main(){return 0;}", "cpp")
    assert not reads_stdin('# input()\nprint("type input() here")', "py")
    assert not reads_stdin("print(sorted([3, 1, 2]))", "py")


def test_idle_hint_says_waiting_only_for_stdin_programs() -> None:
    clock = FakeClock()
    hint = IdleHint(clock, threshold_s=2.0)
    hint.note_started()
    clock.advance(3.0)
    assert hint.hint(True) == IdleHint.MESSAGE and not hint.waiting_for_input(True)
    hint.reads_stdin = True
    assert hint.hint(True) == WAITING_FOR_INPUT_HINT and hint.waiting_for_input(True)
    hint.note_output()
    assert hint.hint(True) is None


def test_timeout_message_names_the_wait() -> None:
    msg = describe_summary(RunSummary(kind=RunEnd.TIMED_OUT), timeout_s=30, waiting_for_input=True)
    assert "waiting for input" in msg and "30 s" in msg
    assert "waiting" not in describe_summary(RunSummary(kind=RunEnd.TIMED_OUT), timeout_s=30)


def test_quiet_stdin_program_publishes_waiting_hint_and_timeout_says_so(tmp_path: Path) -> None:
    service, port, _clock, scheduler, publisher = make_service(tmp_path, timeout_s=10.0)
    src = tmp_path / "main.c"
    src.write_text('#include <stdio.h>\nint main(void){int n; scanf("%d", &n); printf("%d", n);}', encoding="utf-8")
    service.run(src)
    port.last.exit(0)  # compile ok; the program starts and sits on scanf
    assert service.view_state().state == RunState.RUNNING
    scheduler.advance(3.0)  # past the 2 s quiet threshold: the 1 s re-publish carries the hint
    assert any(s.waiting_hint == WAITING_FOR_INPUT_HINT for s in publisher.states)
    scheduler.advance(8.0)  # the timeout fires while it still waits
    scheduler.advance(2.0)  # grace, then killed
    state = service.view_state()
    assert state.state == RunState.FINISHED
    assert state.summary is not None and state.summary.kind == RunEnd.TIMED_OUT
    assert "waiting for input" in state.summary.message


def test_quiet_program_without_stdin_keeps_the_neutral_hint(tmp_path: Path) -> None:
    service, port, _clock, scheduler, publisher = make_service(tmp_path, timeout_s=10.0)
    src = tmp_path / "main.c"
    src.write_text("int main(void){ for(;;){} }", encoding="utf-8")
    service.run(src)
    port.last.exit(0)
    scheduler.advance(3.0)
    hints = {s.waiting_hint for s in publisher.states if s.waiting_hint}
    assert hints == {IdleHint.MESSAGE}


def test_benchmark_cancel_terminates_running_process_quickly(tmp_path: Path) -> None:
    import sys
    import threading
    import time

    from application.benchmark_service import ImplementationSpec
    from infrastructure.execution.process_runner import ProcessImplementationRunner
    from infrastructure.execution.run_plan import InterpreterInfo

    script = tmp_path / "sleeper.py"
    script.write_text("import time\ntime.sleep(15)\n", encoding="utf-8")
    flag = {"cancel": False}
    runner = ProcessImplementationRunner(
        project_root=lambda: tmp_path,
        interpreter=lambda: InterpreterInfo(path=sys.executable, version="3.x", source="test"),
        compiler=lambda: None,
        cancel=lambda: flag["cancel"],
    )
    prep = runner.prepare(ImplementationSpec(id="s1", path="sleeper.py", language="python"))
    timer = threading.Timer(0.15, lambda: flag.__setitem__("cancel", True))
    timer.start()
    t0 = time.monotonic()
    try:
        out = runner.run_once(prep, b"", timeout_s=10.0)
    finally:
        timer.cancel()
    elapsed = time.monotonic() - t0
    assert out.exit_status == -1
    assert out.timed_out is False
    assert elapsed < 3.0


def test_study_records_baseline_and_suggests_larger_n_when_swamped() -> None:
    from application.complexity_service import StudySpec, run_study

    spec = StudySpec(("a.py",), (10, 50, 100, 500, 1000))
    res = run_study(spec, lambda _n, _data: {"a.py": 15_000_000})  # ~15 ms flat start-up
    assert "a.py" in res.baseline_ns and res.baseline_ns["a.py"] > 0
    assert res.suggested_max_n.get("a.py", 0) >= 10_000
    assert any("baseline" in n and "10,000" in n for n in res.notes)
