from __future__ import annotations

from typing import List, Optional

from contracts.errors import ErrorInfo
from infrastructure.execution.run_plan import RunPlan
from application.execution_service import ProcessHandlers, ProcessHandle

class FakeHandle:
    """Deterministic in-memory implementation of a process handle."""

    def __init__(
        self,
        pid: Optional[int],
        handlers: ProcessHandlers,
    ) -> None:
        self.pid = pid
        self.stdin_writes: list[bytes] = []
        self.stdin_closed = False
        self.terminated = False
        self.killed = False
        self._handlers = handlers
        self._exited = False

    def write_stdin(self, data: bytes) -> None:
        """Record bytes written to standard input."""
        if self._exited or self.stdin_closed:
            raise RuntimeError("Standard input is closed.")
        self.stdin_writes.append(data)

    def close_stdin(self) -> None:
        """Mark standard input as closed."""
        self.stdin_closed = True

    def terminate(self) -> None:
        """Record a graceful termination request."""
        if not self._exited:
            self.terminated = True

    def kill_tree(self) -> None:
        """Record a forced process-tree termination request."""
        if not self._exited:
            self.killed = True

    def emit_stdout(self, data: bytes) -> None:
        """Deliver a standard-output chunk to the registered callback."""
        if not self._exited:
            self._handlers.on_stdout(data)

    def emit_stderr(self, data: bytes) -> None:
        """Deliver a standard-error chunk to the registered callback."""
        if not self._exited:
            self._handlers.on_stderr(data)

    def exit(
        self,
        code: int,
        *,
        crashed: bool = False,
    ) -> None:
        """Simulate process completion."""
        if self._exited:
            return

        self._exited = True
        self._handlers.on_exit(code, crashed)

    def fail(self, info: ErrorInfo) -> None:
        """Simulate an expected process-port failure."""
        if self._exited:
            return

        self._exited = True
        self._handlers.on_error(info)

class FakeProcessPort:
    """Scripted process port for deterministic tests and UI demonstrations."""

    def __init__(self) -> None:
        self.plans: List[RunPlan] = []
        self.handles: List[FakeHandle] = []
        self._next_pid = 1000

    @property
    def last(self) -> FakeHandle:
        """Return the most recently created fake process handle."""
        if not self.handles:
            raise RuntimeError("No process has been started.")
        return self.handles[-1]

    def start(
        self,
        plan: RunPlan,
        handlers: ProcessHandlers,
    ) -> FakeHandle:
        """Record a plan and synchronously announce process startup."""
        self.plans.append(plan)

        handle = FakeHandle(
            self._next_pid,
            handlers,
        )
        self._next_pid += 1

        self.handles.append(handle)
        handlers.on_started(handle.pid or 0)

        return handle
