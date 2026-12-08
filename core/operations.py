from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

from contracts.enums import OperationState
from contracts.errors import ErrorInfo, TimeoutOrCancelError, ValidationError
from contracts.ports import Clock

_logger = logging.getLogger(__name__)

_TERMINAL_STATES: frozenset[OperationState] = frozenset(
    {
        OperationState.SUCCEEDED,
        OperationState.FAILED,
        OperationState.TIMED_OUT,
        OperationState.CANCELLED,
    }
)

_ALLOWED_TRANSITIONS: dict[OperationState, frozenset[OperationState]] = {
    OperationState.QUEUED: frozenset(
        {OperationState.RUNNING, OperationState.CANCELLED, OperationState.FAILED}
    ),
    OperationState.RUNNING: frozenset(
        {
            OperationState.SUCCEEDED,
            OperationState.FAILED,
            OperationState.TIMED_OUT,
            OperationState.CANCELLING,
        }
    ),
    OperationState.CANCELLING: frozenset(
        {OperationState.CANCELLED, OperationState.FAILED, OperationState.SUCCEEDED}
    ),
}


class CancelToken:
    """Cooperative cancellation token with one-shot callback notification."""

    def __init__(self) -> None:
        """Initialize an uncancelled token."""
        self._lock = threading.Lock()
        self._cancelled = False
        self._callbacks: list[Callable[[], None]] = []

    def cancel(self) -> None:
        """Mark the token cancelled and invoke registered callbacks once."""
        with self._lock:
            if self._cancelled:
                return
            self._cancelled = True
            callbacks = list(self._callbacks)
            self._callbacks.clear()
        for cb in callbacks:
            self._run_callback(cb)

    @property
    def cancelled(self) -> bool:
        """Return True if cancellation has been requested."""
        with self._lock:
            return self._cancelled

    def raise_if_cancelled(self) -> None:
        """Raise TimeoutOrCancelError when the token is cancelled."""
        if self.cancelled:
            raise TimeoutOrCancelError(
                "CANCELLED",
                "The operation was cancelled.",
            )

    def on_cancel(self, cb: Callable[[], None]) -> None:
        """Register a cancellation callback, invoking it immediately if already cancelled."""
        fire_now = False
        with self._lock:
            if self._cancelled:
                fire_now = True
            else:
                self._callbacks.append(cb)
        if fire_now:
            self._run_callback(cb)

    @staticmethod
    def _run_callback(cb: Callable[[], None]) -> None:
        try:
            cb()
        except Exception:
            _logger.exception("CancelToken callback raised an exception")


@dataclass
class OperationRecord:
    """Mutable lifecycle record for a tracked asynchronous or long-running operation."""

    op_id: str
    name: str
    state: OperationState
    started: float
    ended: Optional[float]
    error: Optional[ErrorInfo]
    token: CancelToken


class OperationRegistry:
    """Tracks operation state transitions, idempotent creation, and bounded history."""

    def __init__(self, clock: Clock, *, max_history: int = 200) -> None:
        """Initialize the registry with an injected clock and history cap."""
        self._clock = clock
        self._max_history = max(1, max_history)
        self._lock = threading.Lock()
        self._records: dict[str, OperationRecord] = {}

    def begin(self, op_id: str, name: str) -> Tuple[OperationRecord, bool]:
        """Register a new QUEUED operation or return the existing record idempotently."""
        with self._lock:
            existing = self._records.get(op_id)
            if existing is not None:
                return existing, False
            record = OperationRecord(
                op_id=op_id,
                name=name,
                state=OperationState.QUEUED,
                started=self._clock.monotonic(),
                ended=None,
                error=None,
                token=CancelToken(),
            )
            self._records[op_id] = record
            self._prune_locked()
            return record, True

    def get(self, op_id: str) -> Optional[OperationRecord]:
        """Return the operation record for op_id, or None if unknown."""
        with self._lock:
            return self._records.get(op_id)

    def start(self, op_id: str) -> None:
        """Transition a QUEUED operation to RUNNING."""
        self._transition(op_id, OperationState.RUNNING)

    def succeed(self, op_id: str) -> None:
        """Transition an operation to SUCCEEDED."""
        self._transition(op_id, OperationState.SUCCEEDED)

    def fail(self, op_id: str, error: ErrorInfo) -> None:
        """Transition an operation to FAILED and attach error metadata."""
        self._transition(op_id, OperationState.FAILED, error=error)

    def time_out(self, op_id: str) -> None:
        """Transition a RUNNING operation to TIMED_OUT."""
        self._transition(op_id, OperationState.TIMED_OUT)

    def request_cancel(self, op_id: str) -> bool:
        """Request cancellation for a QUEUED or RUNNING operation and cancel its token."""
        token: Optional[CancelToken] = None
        with self._lock:
            record = self._records.get(op_id)
            if record is None:
                return False
            if record.state == OperationState.QUEUED:
                record.state = OperationState.CANCELLED
                record.ended = self._clock.monotonic()
                token = record.token
                self._prune_locked()
            elif record.state == OperationState.RUNNING:
                record.state = OperationState.CANCELLING
                token = record.token
            else:
                return False
        token.cancel()
        return True

    def mark_cancelled(self, op_id: str) -> None:
        """Transition a QUEUED or CANCELLING operation to CANCELLED."""
        self._transition(op_id, OperationState.CANCELLED)

    def active(self) -> list[OperationRecord]:
        """Return all operations that are not in a terminal state."""
        with self._lock:
            return [
                rec
                for rec in self._records.values()
                if rec.state not in _TERMINAL_STATES
            ]

    def _transition(
        self,
        op_id: str,
        target: OperationState,
        *,
        error: Optional[ErrorInfo] = None,
    ) -> None:
        with self._lock:
            record = self._records.get(op_id)
            if record is None:
                raise ValidationError(
                    "BAD_TRANSITION",
                    f"Operation '{op_id}' could not be found.",
                )
            if record.state in _TERMINAL_STATES:
                if record.state == target:
                    return
                raise ValidationError(
                    "BAD_TRANSITION",
                    f"Operation '{record.name}' is already {record.state.value} and cannot move to {target.value}.",
                )
            allowed = _ALLOWED_TRANSITIONS.get(record.state, frozenset())
            if target not in allowed:
                raise ValidationError(
                    "BAD_TRANSITION",
                    f"Operation '{record.name}' cannot move from {record.state.value} to {target.value}.",
                )
            record.state = target
            if target in _TERMINAL_STATES:
                record.ended = self._clock.monotonic()
                if error is not None:
                    record.error = error
                self._prune_locked()

    def _prune_locked(self) -> None:
        if len(self._records) <= self._max_history:
            return
        # Drop oldest terminal records first while preserving all active operations.
        for op_id in list(self._records.keys()):
            if len(self._records) <= self._max_history:
                break
            if self._records[op_id].state in _TERMINAL_STATES:
                del self._records[op_id]


class InFlightGate:
    """Clock-expiring gate that prevents duplicate concurrent triggers for a key."""

    def __init__(self, clock: Clock, timeout_s: float) -> None:
        """Initialize the gate with an injected clock and expiry timeout in seconds."""
        self._clock = clock
        self._timeout_s = max(0.0, timeout_s)
        self._lock = threading.Lock()
        self._expiries: dict[str, float] = {}

    def try_enter(self, key: str) -> bool:
        """Acquire the gate for key, returning False if it is currently active."""
        with self._lock:
            now = self._clock.monotonic()
            self._purge_expired_locked(now)
            if key in self._expiries:
                return False
            self._expiries[key] = now + self._timeout_s
            return True

    def exit(self, key: str) -> None:
        """Release the gate for key."""
        with self._lock:
            self._expiries.pop(key, None)

    def is_busy(self, key: str) -> bool:
        """Return True if key is currently entered and has not expired."""
        with self._lock:
            now = self._clock.monotonic()
            self._purge_expired_locked(now)
            return key in self._expiries

    def _purge_expired_locked(self, now: float) -> None:
        expired = [k for k, exp in self._expiries.items() if now >= exp]
        for key in expired:
            del self._expiries[key]
