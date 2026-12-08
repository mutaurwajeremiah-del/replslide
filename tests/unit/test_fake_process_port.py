from __future__ import annotations

from contracts.enums import InputPolicy
from contracts.errors import ErrorInfo
from contracts.enums import ErrorClass
from infrastructure.execution.run_plan import RunPlan
from tests.fakes.fake_process_port import FakeProcessPort
from application.execution_service import ProcessHandlers

def make_plan(name: str = "program") -> RunPlan:
    """Create a simple deterministic process plan."""
    return RunPlan(
        executable=name,
        args=(),
        cwd=".",
        env_overrides={},
        stdin_policy=InputPolicy.INTERACTIVE,
        timeout_s=10,
    )

def make_handlers(events: list) -> ProcessHandlers:
    """Create callbacks that record process events in order."""
    return ProcessHandlers(
        on_started=lambda pid: events.append(("started", pid)),
        on_stdout=lambda data: events.append(("stdout", data)),
        on_stderr=lambda data: events.append(("stderr", data)),
        on_exit=lambda code, crashed: events.append(
            ("exit", code, crashed)
        ),
        on_error=lambda info: events.append(("error", info)),
    )

def test_records_plans_and_handles() -> None:
    """Every started plan receives a corresponding handle."""
    port = FakeProcessPort()
    events: list = []

    first = port.start(make_plan("first"), make_handlers(events))
    second = port.start(make_plan("second"), make_handlers(events))

    assert len(port.plans) == 2
    assert len(port.handles) == 2
    assert port.plans[0].executable == "first"
    assert port.plans[1].executable == "second"
    assert first.pid == 1000
    assert second.pid == 1001
    assert port.last is second

def test_stdin_writes_and_close() -> None:
    """Fake handles retain input writes and closure state."""
    port = FakeProcessPort()
    handle = port.start(make_plan(), make_handlers([]))

    handle.write_stdin(b"hello\n")
    handle.write_stdin(b"42\n")
    handle.close_stdin()

    assert handle.stdin_writes == [b"hello\n", b"42\n"]
    assert handle.stdin_closed is True

def test_emit_and_exit_call_handlers_in_order() -> None:
    """Output and completion callbacks preserve event ordering."""
    port = FakeProcessPort()
    events: list = []

    handle = port.start(make_plan(), make_handlers(events))

    handle.emit_stdout(b"hello")
    handle.emit_stderr(b"warning")
    handle.exit(0)

    assert events == [
        ("started", 1000),
        ("stdout", b"hello"),
        ("stderr", b"warning"),
        ("exit", 0, False),
    ]

def test_crashed_exit() -> None:
    """Crashes are delivered with their crash flag."""
    port = FakeProcessPort()
    events: list = []

    handle = port.start(make_plan(), make_handlers(events))
    handle.exit(1, crashed=True)

    assert events[-1] == ("exit", 1, True)

def test_error_callback() -> None:
    """Process failures are forwarded without alteration."""
    port = FakeProcessPort()
    events: list = []

    handle = port.start(make_plan(), make_handlers(events))

    info = ErrorInfo(
        error_class=ErrorClass.PROCESS_EXECUTION,
        code="PROCESS_FAILED",
        safe_message="The program could not be started.",
    )

    handle.fail(info)

    assert events[-1] == ("error", info)

def test_termination_flags() -> None:
    """Termination requests are recorded without launching real processes."""
    port = FakeProcessPort()
    handle = port.start(make_plan(), make_handlers([]))

    handle.terminate()

    assert handle.terminated is True
    assert handle.killed is False

    handle.kill_tree()

    assert handle.killed is True

def test_callbacks_stop_after_exit() -> None:
    """Completed fake processes do not emit further events."""
    port = FakeProcessPort()
    events: list = []

    handle = port.start(make_plan(), make_handlers(events))
    handle.exit(0)

    event_count = len(events)

    handle.emit_stdout(b"ignored")
    handle.emit_stderr(b"ignored")
    handle.exit(1)

    assert len(events) == event_count

def test_pid_sequence() -> None:
    """Each new fake process receives an increasing process ID."""
    port = FakeProcessPort()

    first = port.start(make_plan(), make_handlers([]))
    second = port.start(make_plan(), make_handlers([]))
    third = port.start(make_plan(), make_handlers([]))

    assert [first.pid, second.pid, third.pid] == [
        1000,
        1001,
        1002,
    ]
