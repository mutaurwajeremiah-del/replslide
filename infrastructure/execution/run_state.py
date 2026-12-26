from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from contracts.enums import RunEnd, RunState
from contracts.errors import InternalError
from contracts.ports import Clock
from contracts.view_states import RunSummary, ToolchainInfo
from infrastructure.execution.run_plan import RunPlan

@dataclass
class RunRecord:
    """Mutable record of one build or execution lifecycle."""

    run_id: str
    label: str
    executable: str
    argv: Tuple[str, ...]
    cwd: str
    started_monotonic: float
    ended_monotonic: Optional[float]
    exit_code: Optional[int]
    end: Optional[RunEnd]
    timed_out: bool
    cancelled: bool
    toolchain: Optional[ToolchainInfo]
    build_ok: Optional[bool]
    timeout_s: float

class TimeoutWatch:
    """Measure a process timeout from its actual launch."""

    def __init__(self, clock: Clock, timeout_s: float) -> None:
        if timeout_s <= 0:
            raise ValueError("Timeout must be greater than zero.")

        self._clock = clock
        self._timeout = timeout_s
        self._started: Optional[float] = None

    def start(self) -> None:
        """Start the timeout clock."""
        self._started = self._clock.monotonic()

    def expired(self) -> bool:
        """Return whether the timeout has elapsed."""
        return (
            self._started is not None
            and self.remaining() <= 0
        )

    def remaining(self) -> float:
        """Return the remaining timeout duration."""
        if self._started is None:
            return self._timeout

        return max(
            0.0,
            self._timeout
            - (self._clock.monotonic() - self._started),
        )

class RunStateMachine:
    """Enforce legal execution lifecycle transitions."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._state = RunState.IDLE
        self._record: Optional[RunRecord] = None
        self._summary: Optional[RunSummary] = None

    @property
    def state(self) -> RunState:
        """Return the current lifecycle state."""
        return self._state

    def _transition(
        self,
        allowed: tuple[RunState, ...],
        target: RunState,
    ) -> None:
        """Perform a checked state transition."""
        if self._state not in allowed:
            raise InternalError(
                "BAD_RUN_TRANSITION",
                f"The execution state cannot transition from "
                f"{self._state.value} to {target.value}.",
                recovery_action="restart",
            )

        self._state = target

    def _new_record(
        self,
        run_id: str,
        plan: RunPlan,
        toolchain: ToolchainInfo,
    ) -> RunRecord:
        """Create a record using the current monotonic time."""
        return RunRecord(
            run_id=run_id,
            label=plan.label,
            executable=plan.executable,
            argv=tuple(plan.argv),
            cwd=plan.cwd,
            started_monotonic=self._clock.monotonic(),
            ended_monotonic=None,
            exit_code=None,
            end=None,
            timed_out=False,
            cancelled=False,
            toolchain=toolchain,
            build_ok=None,
            timeout_s=plan.timeout_s,
        )

    def begin_compile(
        self,
        run_id: str,
        plan: RunPlan,
        toolchain: ToolchainInfo,
    ) -> None:
        """Begin a compilation lifecycle."""
        self._transition(
            (RunState.IDLE,),
            RunState.COMPILING,
        )
        self._record = self._new_record(run_id, plan, toolchain)
        self._summary = None

    def compile_finished(
        self,
        exit_code: int,
        *,
        error_count: int,
        headline: str = "",
    ) -> bool:
        """Record compilation completion and determine whether execution may proceed.

        headline is the first error in plain words; it is added to the summary so the
        teacher sees what went wrong without opening the build log.
        """
        if self._state != RunState.COMPILING or self._record is None:
            raise InternalError(
                "BAD_RUN_TRANSITION",
                "The compilation result cannot be applied in the current state.",
                recovery_action="restart",
            )

        if exit_code == 0 and error_count == 0:
            self._record.build_ok = True
            self._record.exit_code = exit_code
            return True

        self._record.build_ok = False
        self._record.exit_code = exit_code
        self._record.end = RunEnd.BUILD_FAILED
        self._record.ended_monotonic = self._clock.monotonic()

        message = describe_summary(
            RunSummary(
                kind=RunEnd.BUILD_FAILED,
                exit_code=exit_code,
            ),
            error_count=error_count,
        )
        if error_count == 0:
            message = "Compilation failed."  # "0 errors" read as if nothing was wrong
        if headline:
            message = f"{message[:-1]}: {headline}"
        # (headline is only used on this failure path; a clean compile returned above)
        self._summary = RunSummary(
            kind=RunEnd.BUILD_FAILED,
            exit_code=exit_code,
            message=message,
        )

        self._state = RunState.FINISHED
        return False

    def finish_build(self) -> RunSummary:
        """Finalize a successful compile-only lifecycle."""
        if self._state != RunState.COMPILING or self._record is None:
            raise InternalError(
                "BAD_RUN_TRANSITION",
                "The build cannot be finalized in the current state.",
                recovery_action="restart",
            )

        self._transition((RunState.COMPILING,), RunState.FINISHED)
        self._record.build_ok = True
        self._record.end = RunEnd.EXIT_CODE
        self._record.exit_code = 0
        self._record.ended_monotonic = self._clock.monotonic()
        self._summary = RunSummary(
            kind=RunEnd.EXIT_CODE,
            exit_code=0,
            message="Compilation finished successfully.",
        )
        return self._summary

    def begin_run(
        self,
        run_id: str,
        plan: RunPlan,
        toolchain: ToolchainInfo,
    ) -> None:
        """Begin program execution after compilation or directly."""
        self._transition(
            (RunState.IDLE, RunState.COMPILING),
            RunState.RUNNING,
        )

        if (
            self._record is not None
            and self._state == RunState.RUNNING
            and self._record.build_ok is True
            and self._record.run_id == run_id
        ):
            self._record.executable = plan.executable
            self._record.argv = tuple(plan.argv)
            self._record.cwd = plan.cwd
            self._record.label = plan.label
            self._record.timeout_s = plan.timeout_s
            self._record.exit_code = None
            self._record.end = None
            self._record.timed_out = False
            self._record.cancelled = False
            self._record.ended_monotonic = None
            self._record.toolchain = toolchain
        else:
            self._record = self._new_record(run_id, plan, toolchain)

        self._summary = None

    def request_stop(self) -> None:
        """Mark an active process as stopping."""
        self._transition(
            (RunState.COMPILING, RunState.RUNNING),
            RunState.STOPPING,
        )

        if self._record is not None:
            self._record.cancelled = True

    def process_exited(
        self,
        exit_code: int,
        *,
        crashed: bool = False,
        stderr: str = "",
    ) -> RunSummary:
        """Record process exit and produce its final summary."""
        self._transition(
            (RunState.RUNNING, RunState.STOPPING),
            RunState.FINISHED,
        )

        if self._record is None:
            raise InternalError(
                "BAD_RUN_TRANSITION",
                "The execution record is unavailable.",
                recovery_action="restart",
            )

        if self._record.timed_out:
            kind = RunEnd.TIMED_OUT
        elif self._state == RunState.FINISHED and self._record.cancelled:
            kind = RunEnd.STOPPED
        else:
            kind = RunEnd.EXIT_CODE

        self._record.exit_code = exit_code
        self._record.end = kind
        self._record.ended_monotonic = self._clock.monotonic()

        crash_msg = describe_crash_code(exit_code, stderr=stderr)
        if kind == RunEnd.EXIT_CODE and crash_msg is not None:
            message = crash_msg
        elif crashed and kind == RunEnd.EXIT_CODE:
            message = (
                f"The program stopped unexpectedly "
                f"(exit code {exit_code})."
            )
        else:
            message = describe_summary(
                RunSummary(kind=kind, exit_code=exit_code),
                timeout_s=self._record.timeout_s,
                stderr=stderr,
            )

        self._summary = RunSummary(
            kind=kind,
            exit_code=exit_code,
            message=message,
        )
        return self._summary

    def mark_timed_out(self, *, waiting_for_input: bool = False) -> RunSummary:
        """Mark an active execution as timed out."""
        if self._state not in (RunState.COMPILING, RunState.RUNNING) or self._record is None:
            raise InternalError(
                "BAD_RUN_TRANSITION",
                "The process cannot be marked as timed out.",
                recovery_action="restart",
            )

        self._record.timed_out = True
        self._state = RunState.STOPPING

        self._summary = RunSummary(
            kind=RunEnd.TIMED_OUT,
            message=describe_summary(
                RunSummary(kind=RunEnd.TIMED_OUT),
                timeout_s=self._record.timeout_s,
                waiting_for_input=waiting_for_input,
            ),
        )
        return self._summary

    def mark_killed(self) -> RunSummary:
        """Record forced termination after the graceful-stop period."""
        self._transition(
            (RunState.STOPPING,),
            RunState.FINISHED,
        )

        if self._record is None:
            raise InternalError(
                "BAD_RUN_TRANSITION",
                "The execution record is unavailable.",
                recovery_action="restart",
            )

        self._record.end = RunEnd.KILLED
        self._record.ended_monotonic = self._clock.monotonic()

        self._summary = RunSummary(
            kind=RunEnd.KILLED,
            message=describe_summary(
                RunSummary(kind=RunEnd.KILLED),
            ),
        )
        return self._summary

    def record(self) -> Optional[RunRecord]:
        """Return the current execution record."""
        return self._record

    def summary(self) -> Optional[RunSummary]:
        """Return the current execution summary."""
        return self._summary

    def elapsed_s(self) -> float:
        """Return elapsed time for the current execution record."""
        if self._record is None:
            return 0.0

        end = (
            self._record.ended_monotonic
            if self._record.ended_monotonic is not None
            else self._clock.monotonic()
        )

        return max(0.0, end - self._record.started_monotonic)

    def reset(self) -> None:
        """Reset a finished lifecycle to idle."""
        self._transition(
            (RunState.FINISHED, RunState.IDLE),
            RunState.IDLE,
        )
        self._record = None
        self._summary = None

def describe_crash_code(exit_code: int, *, stderr: str = "") -> Optional[str]:
    """Return a plain-English explanation for common Windows/C++ crash exit codes."""
    code32 = exit_code & 0xFFFFFFFF
    if code32 == 0xC0000005:
        return (
            "The program crashed with a memory access violation "
            f"(a bad pointer or segmentation fault; exit code {exit_code})."
        )
    if code32 == 0xC00000FD:
        return (
            "The program crashed with a stack overflow "
            f"(probably endless recursion; exit code {exit_code})."
        )
    if code32 == 0xC0000094:
        return f"The program crashed with an integer divide by zero (exit code {exit_code})."
    if code32 == 0xC0000409:
        return f"The program aborted unexpectedly (exit code {exit_code})."
    if exit_code == 3 and "terminate called" in stderr:
        return (
            "The program aborted due to an uncaught C++ exception "
            f"(exit code {exit_code})."
        )
    return None


def describe_summary(
    summary: RunSummary,
    *,
    timeout_s: Optional[float] = None,
    error_count: int = 0,
    grace_s: float = 3.0,
    waiting_for_input: bool = False,
    stderr: str = "",
) -> str:
    """Return the application's prescribed plain-language execution summary."""
    if summary.kind == RunEnd.EXIT_CODE:
        if summary.exit_code == 0:
            return "The program finished (exit code 0)."
        crash_msg = describe_crash_code(summary.exit_code or 0, stderr=stderr)
        if crash_msg is not None:
            return crash_msg
        return f"The program exited with code {summary.exit_code}."

    if summary.kind == RunEnd.BUILD_FAILED:
        noun = "error" if error_count == 1 else "errors"
        return f"Compilation failed. {error_count} {noun}."

    if summary.kind == RunEnd.TIMED_OUT:
        duration = timeout_s if timeout_s is not None else 0.0
        if waiting_for_input:
            return (
                f"Stopped after {duration:g} s (timeout) while the program was waiting for input. "
                "Type into the input line and press Enter (or EOF, Ctrl+D) next time."
            )
        return (
            f"Stopped after {duration:g} s (timeout). "
            "Change the limit in Settings > Run and build."
        )

    if summary.kind == RunEnd.STOPPED:
        return "Stopped."

    if summary.kind == RunEnd.KILLED:
        return f"Killed after {grace_s:g} s."

    return summary.message
