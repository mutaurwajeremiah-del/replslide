"""Execution Lens service (P3-23): trace a program in a child process, then step through the
recorded trace (Step, Step Over, Step Back, Run to Line) in sync with the editor. Qt-free.

Tracing happens once, on a background thread, with caps on steps and trace size and a Stop
that kills the child (Job Object on Windows). Stepping afterwards is instant and can go
backwards because it walks the recording.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional

from domain.trace_model import Trace, TraceCursor, TraceStep, viz_frame
from domain.viz import VizFrame

_log = logging.getLogger(__name__)


class LensState(str, Enum):
    IDLE = "idle"
    TRACING = "tracing"
    READY = "ready"
    FAILED = "failed"


@dataclass(frozen=True)
class LensViewState:
    state: LensState = LensState.IDLE
    file: str = ""
    adapter: str = ""
    pos: int = -1
    count: int = 0
    step: Optional[TraceStep] = None
    viz: Optional[VizFrame] = None
    message: str = ""
    truncated: str = ""
    output: str = ""


class ExecutionLensService:
    def __init__(
        self,
        adapter_for: Callable[[str], object],
        publish: Callable[[object], None],
        gui_dispatch: Callable[[Callable[[], None]], None],
        caps: Callable[[], tuple] = lambda: (5000, 20 * 1024 * 1024),
    ) -> None:
        self._adapter_for = adapter_for
        self._publish = publish
        self._dispatch = gui_dispatch
        self._caps = caps
        self._state = LensState.IDLE
        self._cursor: Optional[TraceCursor] = None
        self._file = ""
        self._adapter_name = ""
        self._message = ""
        self._stop: Optional[threading.Event] = None
        self._thread: Optional[threading.Thread] = None
        self._gen = 0  # bumped by every trace/clear: a late result from an older run is dropped

    # ------------------------------------------------------------------ view
    def view_state(self) -> LensViewState:
        c = self._cursor
        trace = c.trace if c else Trace()
        step = c.step if c else None
        prev = trace.steps[c.pos - 1] if c and c.pos > 0 else None
        return LensViewState(self._state, self._file, self._adapter_name, c.pos if c else -1, len(trace.steps), step,
                             viz_frame(step, prev), self._message, trace.truncated, trace.output)

    def _announce(self) -> None:
        self._publish(self.view_state())

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # ------------------------------------------------------------------ tracing
    def trace_async(self, source: str, key: str, cwd: str) -> bool:
        if self.busy:
            return False
        adapter = self._adapter_for(key)
        if adapter is None:
            self._state, self._message = LensState.FAILED, "Execution Lens traces Python, C and C++ files."
            self._announce()
            return False
        ok, why = adapter.available()
        if not ok:
            self._state, self._message = LensState.FAILED, why
            self._announce()
            return False
        max_steps, max_bytes = self._caps()
        self._file, self._adapter_name = key, adapter.name
        self._state, self._message, self._cursor = LensState.TRACING, "Tracing…", None
        stop = self._stop = threading.Event()
        self._gen += 1
        gen = self._gen
        self._announce()

        def work() -> None:
            try:
                trace = adapter.trace(source, cwd=cwd, max_steps=max_steps, max_bytes=max_bytes, stop=stop)
            except Exception as exc:  # adapter bug: report, never crash the app
                _log.warning("execution lens trace failed", exc_info=True)
                trace = Trace(error=str(exc))

            def done() -> None:
                if gen != self._gen:
                    return  # cleared, or a newer trace started, while this one was running
                self._cursor = TraceCursor(trace)
                if trace.steps:
                    self._state = LensState.READY
                    parts = [f"{len(trace.steps)} steps recorded"]
                    if trace.truncated:
                        parts.append(trace.truncated)
                    if trace.error:
                        parts.append(f"ended with {trace.error}")
                    self._message = " · ".join(parts)
                else:
                    self._state = LensState.FAILED
                    self._message = trace.error or trace.truncated or "Nothing was recorded."
                self._announce()

            self._dispatch(done)

        self._thread = threading.Thread(target=work, name="pw-execution-lens", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        if self._stop is not None:
            self._stop.set()

    def join(self, timeout: float = 60.0) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def clear(self) -> None:
        self.stop()
        self._gen += 1
        self._cursor, self._state, self._message, self._file = None, LensState.IDLE, "", ""
        self._announce()

    # ------------------------------------------------------------------ stepping (over the recording)
    def _move(self, fn) -> Optional[TraceStep]:
        if self._cursor is None or self._state is not LensState.READY:
            return None
        result = fn(self._cursor)
        self._announce()
        return self._cursor.step if result is not False else None

    def step(self) -> Optional[TraceStep]:
        return self._move(lambda c: c.forward())

    def step_back(self) -> Optional[TraceStep]:
        return self._move(lambda c: c.back())

    def step_over(self) -> Optional[TraceStep]:
        return self._move(lambda c: c.step_over())

    def run_to_line(self, line: int) -> bool:
        if self._cursor is None or self._state is not LensState.READY:
            return False
        ok = self._cursor.run_to_line(line)
        self._message = "" if ok else f"Line {line} is not reached again after this step."
        self._announce()
        return ok

    def reset(self) -> Optional[TraceStep]:
        return self._move(lambda c: c.reset())

    def seek(self, pos: int) -> Optional[TraceStep]:
        def go(c: TraceCursor):
            if 0 <= pos < len(c.trace.steps):
                c.pos = pos
            return True

        return self._move(go)
