"""Execution Lens service (P3-23): trace a program in a child process, then step through the
recorded trace (Step, Step Over, Step Back, Run to Line) in sync with the editor. Qt-free.

Tracing happens once, on a background thread, with caps on steps and trace size and a Stop
that kills the child (Job Object on Windows). Stepping afterwards is instant and can go
backwards because it walks the recording.
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable, Optional

from core.atomicio import atomic_write_text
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
    hit_count: int = 0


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
        self._trace_message = ""  # "12 steps recorded", shown again at the first step
        self._stop: Optional[threading.Event] = None
        self._thread: Optional[threading.Thread] = None
        self._gen = 0  # bumped by every trace/clear: a late result from an older run is dropped
        self._breakpoints: dict[str, set[int]] = {}
        self._last_hit_count = 0

    # ------------------------------------------------------------------ view
    def view_state(self) -> LensViewState:
        c = self._cursor
        trace = c.trace if c else Trace()
        step = c.step if c else None
        prev = trace.steps[c.pos - 1] if c and c.pos > 0 else None
        return LensViewState(
            self._state,
            self._file,
            self._adapter_name,
            c.pos if c else -1,
            len(trace.steps),
            step,
            viz_frame(step, prev),
            self._message,
            trace.truncated,
            trace.output,
            self._last_hit_count,
        )

    # ------------------------------------------------------------------ breakpoints (R3-6)
    def toggle_breakpoint(self, file_key: str, line: int) -> bool:
        """Toggle a 1-based breakpoint on ``file_key``; returns True if now set."""
        key = str(file_key)
        ln = int(line)
        if ln < 1:
            return False
        bps = self._breakpoints.setdefault(key, set())
        if ln in bps:
            bps.remove(ln)
            if not bps:
                self._breakpoints.pop(key, None)
            return False
        bps.add(ln)
        return True

    def can_trace(self, file_key: str) -> bool:
        return self._adapter_for(str(file_key)) is not None

    @property
    def has_breakpoints(self) -> bool:
        return bool(self._breakpoints)

    def clear_breakpoints(self) -> None:
        self._breakpoints = {}

    def set_breakpoints(self, file_key: str, lines: set[int]) -> None:
        clean = {int(x) for x in lines if int(x) >= 1}
        if clean:
            self._breakpoints[str(file_key)] = clean
        else:
            self._breakpoints.pop(str(file_key), None)

    def breakpoints_for(self, file_key: str) -> set[int]:
        return set(self._breakpoints.get(str(file_key), set()))

    def save_breakpoints(self, project_root: Path) -> Path:
        dest = Path(project_root) / ".pw" / "breakpoints.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        payload = {k: sorted(v) for k, v in self._breakpoints.items() if v}
        atomic_write_text(dest, json.dumps(payload, indent=2, ensure_ascii=False))
        return dest

    def load_breakpoints(self, project_root: Path) -> None:
        self.clear_breakpoints()  # never carry one project's breakpoints into the next
        src = Path(project_root) / ".pw" / "breakpoints.json"
        if not src.is_file():
            return
        try:
            data = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return
        if isinstance(data, dict):
            self._breakpoints = {
                str(k): {int(x) for x in v if isinstance(x, int) and not isinstance(x, bool) and x >= 1}
                for k, v in data.items()
                if isinstance(v, list)
            }

    def continue_to_breakpoint(self) -> bool:
        if self._cursor is None or self._state is not LensState.READY:
            return False
        bps = self._breakpoints.get(self._file, set())
        hit, count = self._cursor.continue_to_breakpoint(bps)
        self._last_hit_count = count if hit else 0
        if hit and self._cursor.step is not None:
            self._message = f"Breakpoint at line {self._cursor.step.line} (hit {count})"
        elif not bps:
            self._message = "No breakpoints in this file. Click beside a line number (or press F9) to add one."
        else:
            self._message = "No more breakpoints after this step."
        self._announce()
        return hit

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
            self._state, self._message = (
                LensState.FAILED,
                "Execution Lens traces Python, C, and C++ files (Java/JavaScript stepping is planned later).",
            )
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
                    self._message = self._trace_message = " · ".join(parts)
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
        # A breakpoint note is about the step it stopped at, not the one we moved to.
        self._last_hit_count = 0
        self._message = self._trace_message if self._cursor.pos == 0 else ""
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
        self._last_hit_count = 0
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
