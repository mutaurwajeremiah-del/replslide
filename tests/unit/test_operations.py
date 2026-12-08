from __future__ import annotations

import pytest

from contracts.enums import ErrorClass, OperationState
from contracts.errors import ErrorInfo, TimeoutOrCancelError, ValidationError
from contracts.testing import FakeClock
from core.operations import CancelToken, InFlightGate, OperationRegistry


def test_duplicate_begin_is_idempotent() -> None:
    """begin() returns the existing record and is_new=False for duplicate op_ids."""
    clock = FakeClock()
    reg = OperationRegistry(clock)

    first, is_new_1 = reg.begin("op-1", "compile")
    clock.advance(5.0)
    second, is_new_2 = reg.begin("op-1", "compile-again")

    assert is_new_1 is True
    assert is_new_2 is False
    assert first is second
    assert second.name == "compile"
    assert second.started == 1000.0


def test_happy_path_and_illegal_transitions() -> None:
    """Allowed transitions succeed, repeating terminal is a no-op, illegal raises BAD_TRANSITION."""
    clock = FakeClock()
    reg = OperationRegistry(clock)

    rec, _ = reg.begin("op-1", "export")
    assert rec.state == OperationState.QUEUED

    with pytest.raises(ValidationError) as exc_info:
        reg.succeed("op-1")
    assert exc_info.value.info.code == "BAD_TRANSITION"

    reg.start("op-1")
    assert rec.state == OperationState.RUNNING

    clock.advance(3.0)
    reg.succeed("op-1")
    assert rec.state == OperationState.SUCCEEDED
    assert rec.ended == 1003.0

    # Repeating the same terminal call is a no-op.
    clock.advance(2.0)
    reg.succeed("op-1")
    assert rec.ended == 1003.0

    # Moving from one terminal state to another is rejected.
    err = ErrorInfo(ErrorClass.INTERNAL, "X", "boom")
    with pytest.raises(ValidationError) as exc_term:
        reg.fail("op-1", err)
    assert exc_term.value.info.code == "BAD_TRANSITION"


def test_cancel_flow_and_token_callbacks() -> None:
    """request_cancel transitions states, fires callbacks, and late callbacks fire immediately."""
    clock = FakeClock()
    reg = OperationRegistry(clock)
    fired: list[str] = []

    rec_q, _ = reg.begin("op-q", "queued-job")
    rec_q.token.on_cancel(lambda: fired.append("queued"))
    assert reg.request_cancel("op-q") is True
    assert rec_q.state == OperationState.CANCELLED
    assert rec_q.token.cancelled is True
    assert reg.request_cancel("op-q") is False

    rec_r, _ = reg.begin("op-r", "running-job")
    reg.start("op-r")
    rec_r.token.on_cancel(lambda: fired.append("before"))
    assert reg.request_cancel("op-r") is True
    assert rec_r.state == OperationState.CANCELLING
    assert rec_r.token.cancelled is True

    # Callback registered after cancellation fires immediately.
    rec_r.token.on_cancel(lambda: fired.append("after"))
    assert fired == ["queued", "before", "after"]

    with pytest.raises(TimeoutOrCancelError) as exc_cancel:
        rec_r.token.raise_if_cancelled()
    assert exc_cancel.value.info.code == "CANCELLED"

    reg.mark_cancelled("op-r")
    assert rec_r.state == OperationState.CANCELLED

    # Direct CancelToken idempotency check.
    tok = CancelToken()
    calls = 0

    def inc() -> None:
        nonlocal calls
        calls += 1

    tok.on_cancel(inc)
    tok.cancel()
    tok.cancel()
    assert calls == 1


def test_pruning_drops_oldest_terminal_and_keeps_active() -> None:
    """History pruning drops oldest terminal records while never dropping active ones."""
    clock = FakeClock()
    reg = OperationRegistry(clock, max_history=3)

    reg.begin("done-1", "a")
    reg.start("done-1")
    reg.succeed("done-1")

    reg.begin("active-1", "b")
    reg.start("active-1")

    reg.begin("done-2", "c")
    reg.start("done-2")
    reg.succeed("done-2")

    reg.begin("active-2", "d")
    reg.start("active-2")

    assert reg.get("done-1") is None
    assert reg.get("done-2") is not None
    assert {r.op_id for r in reg.active()} == {"active-1", "active-2"}


def test_in_flight_gate_expiry_with_fake_clock() -> None:
    """InFlightGate blocks re-entry until exited or expired by the injected clock."""
    clock = FakeClock()
    gate = InFlightGate(clock, timeout_s=5.0)

    assert gate.is_busy("save") is False
    assert gate.try_enter("save") is True
    assert gate.is_busy("save") is True
    assert gate.try_enter("save") is False

    clock.advance(4.9)
    assert gate.is_busy("save") is True
    assert gate.try_enter("save") is False

    clock.advance(0.1)
    assert gate.is_busy("save") is False
    assert gate.try_enter("save") is True

    gate.exit("save")
    assert gate.is_busy("save") is False
