from __future__ import annotations

from pathlib import Path

from contracts.enums import InputPolicy, RunEnd, RunState
from contracts.testing import FakeClock, FakeScheduler, RecordingPublisher
from infrastructure.execution.run_plan import CompilerInfo
from infrastructure.execution.toolchain import ToolchainDetector
from application.execution_service import ExecutionService, ExecutionSettings
from tests.fakes.fake_process_port import FakeProcessPort


def make_service(
    tmp_path: Path,
    *,
    timeout_s: float = 5.0,
) -> tuple[
    ExecutionService,
    FakeProcessPort,
    FakeClock,
    FakeScheduler,
    RecordingPublisher,
]:
    """Build an execution service with deterministic process and time ports."""
    clock = FakeClock()
    scheduler = FakeScheduler(clock)
    port = FakeProcessPort()
    publisher = RecordingPublisher()
    compiler = CompilerInfo("gcc", "gcc", "13.2", available=True)
    service = ExecutionService(
        port=port,
        detector=ToolchainDetector(is_windows=False),
        clock=clock,
        scheduler=scheduler,
        publisher=publisher,
        project_root=lambda: tmp_path,
        settings=lambda: ExecutionSettings(timeout_s=timeout_s, grace_s=1.0),
        interpreter=lambda: None,
        compiler=lambda: compiler,
    )
    return service, port, clock, scheduler, publisher


def make_source(tmp_path: Path) -> Path:
    """Create a minimal C source file inside the project root."""
    source = tmp_path / "main.c"
    source.write_text("int main(void) { return 0; }", encoding="utf-8")
    return source


def test_compile_only_success_finalizes_lifecycle(tmp_path: Path) -> None:
    """A successful build-only operation ends in FINISHED."""
    service, port, _, _, _ = make_service(tmp_path)
    service.build(make_source(tmp_path))

    port.last.exit(0)

    state = service.view_state()
    assert state.state == RunState.FINISHED
    assert state.summary is not None
    assert state.summary.kind == RunEnd.EXIT_CODE
    assert state.summary.exit_code == 0


def test_run_after_successful_build_starts_a_fresh_lifecycle(tmp_path: Path) -> None:
    """A completed standalone build does not block a later run of the same file."""
    service, port, _, _, publisher = make_service(tmp_path)
    source = make_source(tmp_path)

    service.build(source)
    port.last.exit(0)
    assert service.view_state().state == RunState.FINISHED

    service.run(source)
    assert service.view_state().state == RunState.COMPILING
    port.last.exit(0)

    assert len(port.plans) == 3
    port.last.emit_stdout(b"sample-output\n")
    port.last.exit(0)

    state = service.view_state()
    assert state.state == RunState.FINISHED
    assert state.summary is not None
    assert state.summary.kind == RunEnd.EXIT_CODE
    published_output = "".join(
        line.text
        for published in publisher.states
        if published.state == RunState.FINISHED
        for line in published.output_stream
    )
    assert "sample-output" in published_output


def test_stop_during_compile_finishes_as_stopped(tmp_path: Path) -> None:
    """Stopping a compiler does not get interpreted as a build result."""
    service, port, _, _, _ = make_service(tmp_path)
    service.build(make_source(tmp_path))

    service.stop()
    assert port.last.terminated is True
    port.last.exit(1)

    state = service.view_state()
    assert state.state == RunState.FINISHED
    assert state.summary is not None
    assert state.summary.kind == RunEnd.STOPPED


def test_compile_timeout_is_enforced(tmp_path: Path) -> None:
    """Compilation has the same timeout and forced-stop lifecycle as execution."""
    service, port, _, scheduler, _ = make_service(tmp_path, timeout_s=2.0)
    service.build(make_source(tmp_path))

    scheduler.advance(2.0)
    assert port.last.terminated is True
    scheduler.advance(1.0)

    state = service.view_state()
    assert port.last.killed is True
    assert state.state == RunState.FINISHED
    assert state.summary is not None
    assert state.summary.kind == RunEnd.TIMED_OUT


def test_c_run_preserves_requested_stdin_policy(tmp_path: Path) -> None:
    """The executable plan retains the caller's input policy after compilation."""
    service, port, _, _, _ = make_service(tmp_path)
    service.run(make_source(tmp_path), input_policy=InputPolicy.FILE)

    port.last.exit(0)

    assert len(port.plans) == 2
    assert port.plans[1].stdin_policy == InputPolicy.FILE


def test_output_decoders_reset_between_compile_and_run(tmp_path: Path) -> None:
    """Compiler partial output is flushed and run output uses a fresh decoder."""
    service, port, _, _, publisher = make_service(tmp_path)
    service.run(make_source(tmp_path))

    port.last.emit_stdout(b"compiler-tail")
    port.last.exit(0)
    port.last.emit_stdout(b"program-output\n")
    port.last.exit(0)

    final_states = [
        state for state in publisher.states
        if state.state == RunState.FINISHED
    ]
    assert final_states
    output = "\n".join(
        line.text
        for line in final_states[-1].output_stream
    )
    assert "compiler-tail" in output
    assert "program-output" in output
