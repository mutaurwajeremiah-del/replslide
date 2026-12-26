from __future__ import annotations

import pytest

from contracts.enums import InputPolicy, RunEnd, RunState
from contracts.errors import InternalError
from contracts.testing import FakeClock
from contracts.view_states import RunSummary, ToolchainInfo
from infrastructure.execution.run_plan import RunPlan
from infrastructure.execution.run_state import (
    RunStateMachine,
    TimeoutWatch,
    describe_summary,
)

def make_plan(
    label: str = "run",
    timeout: float = 30.0,
) -> RunPlan:
    """Create a deterministic execution plan."""
    return RunPlan(
        executable="program",
        args=(),
        cwd=".",
        env_overrides={},
        stdin_policy=InputPolicy.NONE,
        timeout_s=timeout,
        label=label,
    )

def test_happy_path_compile_run_exit_zero() -> None:
    """Successful compilation and execution reach FINISHED."""
    clock = FakeClock()
    machine = RunStateMachine(clock)
    toolchain = ToolchainInfo(name="gcc", version="13")

    machine.begin_compile(
        "run-1",
        make_plan("compile"),
        toolchain,
    )

    assert machine.state == RunState.COMPILING
    assert machine.compile_finished(0, error_count=0) is True
    assert machine.state == RunState.COMPILING

    machine.begin_run(
        "run-1",
        make_plan("run"),
        toolchain,
    )

    assert machine.state == RunState.RUNNING

    clock.advance(2)

    summary = machine.process_exited(0)

    assert summary.kind == RunEnd.EXIT_CODE
    assert summary.message == "The program finished (exit code 0)."
    assert machine.state == RunState.FINISHED
    assert machine.elapsed_s() == 2

def test_build_failure_never_reaches_running() -> None:
    """A failed build terminates without entering RUNNING."""
    machine = RunStateMachine(FakeClock())

    machine.begin_compile(
        "run-1",
        make_plan("compile"),
        ToolchainInfo(),
    )

    assert machine.compile_finished(1, error_count=2) is False
    assert machine.state == RunState.FINISHED
    assert machine.record().end == RunEnd.BUILD_FAILED
    assert machine.summary().message == "Compilation failed. 2 errors."

    with pytest.raises(InternalError):
        machine.begin_run(
            "run-1",
            make_plan(),
            ToolchainInfo(),
        )

def test_stop_then_exit_is_stopped() -> None:
    """Graceful stop requests produce STOPPED when the process exits."""
    machine = RunStateMachine(FakeClock())

    machine.begin_run("run-1", make_plan(), ToolchainInfo())
    machine.request_stop()

    assert machine.state == RunState.STOPPING

    summary = machine.process_exited(1)

    assert summary.kind == RunEnd.STOPPED
    assert summary.message == "Stopped."

def test_stop_then_kill_is_killed() -> None:
    """Forced termination produces a KILLED summary."""
    machine = RunStateMachine(FakeClock())

    machine.begin_run("run-1", make_plan(), ToolchainInfo())
    machine.request_stop()

    summary = machine.mark_killed()

    assert machine.state == RunState.FINISHED
    assert summary.kind == RunEnd.KILLED
    assert summary.message == "Killed after 3 s."

def test_timeout_path() -> None:
    """Timeout marking survives until the process exits."""
    machine = RunStateMachine(FakeClock())

    machine.begin_run(
        "run-1",
        make_plan(timeout=10),
        ToolchainInfo(),
    )

    timeout_summary = machine.mark_timed_out()

    assert timeout_summary.kind == RunEnd.TIMED_OUT
    assert machine.state == RunState.STOPPING

    summary = machine.process_exited(-1)

    assert summary.kind == RunEnd.TIMED_OUT
    assert "Stopped after 10 s" in summary.message

def test_crashed_process_message() -> None:
    """Unexpected process crashes receive a distinct message."""
    machine = RunStateMachine(FakeClock())

    machine.begin_run("run-1", make_plan(), ToolchainInfo())

    summary = machine.process_exited(-1, crashed=True)

    assert summary.kind == RunEnd.EXIT_CODE
    assert summary.message == (
        "The program stopped unexpectedly (exit code -1)."
    )

@pytest.mark.parametrize(
    ("summary", "kwargs", "expected"),
    [
        (
            RunSummary(RunEnd.EXIT_CODE, exit_code=0),
            {},
            "The program finished (exit code 0).",
        ),
        (
            RunSummary(RunEnd.EXIT_CODE, exit_code=5),
            {},
            "The program exited with code 5.",
        ),
        (
            RunSummary(RunEnd.BUILD_FAILED),
            {"error_count": 1},
            "Compilation failed. 1 error.",
        ),
        (
            RunSummary(RunEnd.BUILD_FAILED),
            {"error_count": 3},
            "Compilation failed. 3 errors.",
        ),
        (
            RunSummary(RunEnd.TIMED_OUT),
            {"timeout_s": 12.5},
            "Stopped after 12.5 s (timeout). Change the limit in Settings > Run and build.",
        ),
        (
            RunSummary(RunEnd.STOPPED),
            {},
            "Stopped.",
        ),
        (
            RunSummary(RunEnd.KILLED),
            {"grace_s": 4.0},
            "Killed after 4 s.",
        ),
    ],
)
def test_describe_summary(
    summary: RunSummary,
    kwargs: dict,
    expected: str,
) -> None:
    """All prescribed summary messages are generated exactly."""
    assert describe_summary(summary, **kwargs) == expected

def test_illegal_transitions() -> None:
    """Illegal lifecycle transitions raise the stable internal error."""
    machine = RunStateMachine(FakeClock())

    with pytest.raises(InternalError) as error:
        machine.request_stop()

    assert error.value.info.code == "BAD_RUN_TRANSITION"

    machine.begin_run("run-1", make_plan(), ToolchainInfo())
    machine.process_exited(0)

    with pytest.raises(InternalError):
        machine.process_exited(0)

def test_reset() -> None:
    """A finished lifecycle can be reset for another run."""
    machine = RunStateMachine(FakeClock())

    machine.begin_run("run-1", make_plan(), ToolchainInfo())
    machine.process_exited(0)
    machine.reset()

    assert machine.state == RunState.IDLE
    assert machine.record() is None
    assert machine.summary() is None

def test_timeout_watch_with_fake_clock() -> None:
    """TimeoutWatch measures from start rather than construction."""
    clock = FakeClock()
    watch = TimeoutWatch(clock, 10)

    clock.advance(5)

    assert watch.expired() is False
    assert watch.remaining() == 10

    watch.start()

    clock.advance(4)

    assert watch.remaining() == 6
    assert watch.expired() is False

    clock.advance(6)

    assert watch.expired() is True
    assert watch.remaining() == 0
