"""Execution Lens trace model (P3-23). Qt-free.

A trace is the ordered list of steps a program took: file, line, function, call depth and a
snapshot of the locals (as display strings, plus numeric lists/ints kept as values so the
Visualizer can draw arrays and index pointers). Adapters (Python tracer, GDB/MI) produce the
same model, so the cursor, Step Back and the Visualizer work the same for both.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable, List, Optional, Protocol, Sequence, Tuple

from domain.viz import VizFrame

Number = float


@dataclass(frozen=True)
class TraceVar:
    name: str
    display: str  # human-readable value (truncated)
    value: Any = None  # int | list[number] | None when not visualisable


@dataclass(frozen=True)
class TraceStep:
    index: int
    file: str
    line: int
    func: str
    depth: int
    event: str = "line"  # line | call | return | exception
    locals: Tuple[TraceVar, ...] = ()
    stack: Tuple[str, ...] = ()  # function names, outermost first


@dataclass
class Trace:
    steps: List[TraceStep] = field(default_factory=list)
    truncated: str = ""  # why recording stopped early ("" = ran to the end)
    error: str = ""  # exception text / adapter failure
    language: str = ""
    output: str = ""  # what the program printed (capped)

    def lines_hit(self) -> set:
        return {s.line for s in self.steps}


class TraceAdapter(Protocol):
    """One port for every tracer (Python sys.monitoring/settrace, C/C++ GDB/MI)."""

    name: str

    def available(self) -> Tuple[bool, str]:
        ...

    def trace(self, source: str, *, cwd: str, max_steps: int, max_bytes: int, stop) -> Trace:
        ...


# ---------------------------------------------------------------- cursor (Step / Step Back / Run to line)

class TraceCursor:
    def __init__(self, trace: Trace) -> None:
        self.trace = trace
        self.pos = 0 if trace.steps else -1

    @property
    def step(self) -> Optional[TraceStep]:
        return self.trace.steps[self.pos] if 0 <= self.pos < len(self.trace.steps) else None

    def at_end(self) -> bool:
        return self.pos >= len(self.trace.steps) - 1

    def forward(self, n: int = 1) -> Optional[TraceStep]:
        if self.trace.steps:
            self.pos = min(len(self.trace.steps) - 1, self.pos + n)
        return self.step

    def back(self, n: int = 1) -> Optional[TraceStep]:
        if self.trace.steps:
            self.pos = max(0, self.pos - n)
        return self.step

    def step_over(self) -> Optional[TraceStep]:
        """Next step at the same or a shallower call depth (skips into-callee lines)."""
        cur = self.step
        if cur is None:
            return None
        for i in range(self.pos + 1, len(self.trace.steps)):
            if self.trace.steps[i].depth <= cur.depth:
                self.pos = i
                return self.step
        self.pos = len(self.trace.steps) - 1
        return self.step

    def run_to_line(self, line: int) -> bool:
        """Forward to the next step on ``line`` (wrapping is not done: a trace is history)."""
        for i in range(self.pos + 1, len(self.trace.steps)):
            if self.trace.steps[i].line == line:
                self.pos = i
                return True
        return False

    def hit_count(self, line: int) -> int:
        """Number of times ``line`` has been executed up to and including the current step."""
        if self.pos < 0 or not self.trace.steps:
            return 0
        return sum(1 for s in self.trace.steps[: self.pos + 1] if s.line == line)

    def continue_to_breakpoint(self, breakpoints: set[int]) -> Tuple[bool, int]:
        """Advance to the next step hitting any line in ``breakpoints``.

        Returns ``(hit, hit_count_for_line)``.
        """
        if not breakpoints or not self.trace.steps:
            return False, 0
        for i in range(self.pos + 1, len(self.trace.steps)):
            ln = self.trace.steps[i].line
            if ln in breakpoints:
                self.pos = i
                return True, self.hit_count(ln)
        return False, 0

    def reset(self) -> None:
        self.pos = 0 if self.trace.steps else -1


# ---------------------------------------------------------------- Visualizer bridge (P2-11)

def viz_frame(step: Optional[TraceStep], prev: Optional[TraceStep] = None) -> Optional[VizFrame]:
    """Draw the first numeric list local as the array; int locals that index into it become
    pointers; a changed cell is marked (green), like ``@viz array set=``."""
    if step is None:
        return None
    arr_var = next((v for v in step.locals if isinstance(v.value, list) and v.value
                    and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v.value)), None)
    if arr_var is None:
        return None
    arr = tuple(arr_var.value)[:64]
    ptrs = tuple((v.name, int(v.value)) for v in step.locals
                 if isinstance(v.value, int) and not isinstance(v.value, bool) and 0 <= v.value < len(arr))[:4]
    mark: Tuple[int, ...] = ()
    if prev is not None:
        old = next((v.value for v in prev.locals if v.name == arr_var.name and isinstance(v.value, list)), None)
        if old is not None and len(old) == len(arr):
            mark = tuple(i for i, (a, b) in enumerate(zip(old, arr)) if a != b)
    return VizFrame(array=arr, mark=mark, pointers=ptrs,
                    label=f"{arr_var.name} · line {step.line} in {step.func}", source="lens")


# ---------------------------------------------------------------- serialisation (tracer → app)

def step_from_json(obj: dict, index: int) -> Optional[TraceStep]:
    try:
        locs = tuple(TraceVar(str(n), str(d), v) for n, d, v in obj.get("v", []))
        return TraceStep(index, str(obj.get("f", "")), int(obj["l"]), str(obj.get("fn", "")), int(obj.get("d", 0)),
                         str(obj.get("e", "line")), locs, tuple(str(s) for s in obj.get("s", ())))
    except (KeyError, TypeError, ValueError):
        return None


def parse_trace_lines(lines: Iterable[str], language: str = "python") -> Trace:
    """Tracer JSONL → Trace. Tolerates a torn last line (the child may be killed mid-write)."""
    t = Trace(language=language)
    for raw in lines:
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        if not isinstance(obj, dict):  # valid JSON but not a record ([], 123, "x", null)
            continue
        k = obj.get("k")
        if k == "step":
            st = step_from_json(obj, len(t.steps))
            if st is not None:
                t.steps.append(st)
        elif k == "cap":
            t.truncated = str(obj.get("why", "limit reached"))
        elif k == "exc":
            t.error = str(obj.get("msg", "exception"))
    return t


def render_value(value: Any, limit: int = 120) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def visual_value(value: Any) -> Any:
    """Keep ints and short numeric lists as data for the Visualizer; everything else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and abs(value) < 2 ** 53:
        return value
    if isinstance(value, (list, tuple)) and 0 < len(value) <= 64 and all(
            isinstance(x, (int, float)) and not isinstance(x, bool) for x in value):
        return list(value)
    return None


def locals_snapshot(names_values: Sequence[Tuple[str, Any]]) -> List[list]:
    return [[n, render_value(v), visual_value(v)] for n, v in names_values]
