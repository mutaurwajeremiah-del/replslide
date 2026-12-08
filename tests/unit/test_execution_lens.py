"""P3-23 Execution Lens: trace model, Python tracer (child process), GDB/MI parser, service."""
from __future__ import annotations

import shutil
import sys
import threading
from pathlib import Path

import pytest

from application.execution_lens import ExecutionLensService, LensState
from domain.trace_model import Trace, TraceCursor, TraceStep, TraceVar, parse_trace_lines, viz_frame
from infrastructure.execution.gdb_mi import GdbTraceAdapter, mi_value_to_visual, parse_record, variables_to_trace_vars
from infrastructure.execution.python_tracer import PythonTraceAdapter

GDB_FIX = Path(__file__).resolve().parents[1] / "fixtures" / "gdb"

BUBBLE_PY = """def bubble(a):
    n = len(a)
    for i in range(n - 1):
        for j in range(n - 1 - i):
            if a[j] > a[j + 1]:
                a[j], a[j + 1] = a[j + 1], a[j]
    return a

data = [5, 2, 9, 1]
print(bubble(data))
"""


def _steps(*specs):
    return [TraceStep(i, "a.py", line, fn, depth, "line", tuple(TraceVar(n, repr(v), v) for n, v in locs))
            for i, (line, fn, depth, locs) in enumerate(specs)]


# ---------------------------------------------------------------- model

def test_cursor_step_back_over_and_run_to_line():
    t = Trace(_steps((9, "<module>", 0, []), (2, "f", 1, []), (3, "f", 1, []), (10, "<module>", 0, []), (3, "f", 1, [])))
    c = TraceCursor(t)
    assert c.step.line == 9
    assert c.step_over().line == 10  # skips the callee's lines
    assert c.back().line == 3 and c.back(5).line == 9
    assert c.run_to_line(3) and c.pos == 2
    assert c.run_to_line(3) and c.pos == 4
    assert not c.run_to_line(9) and c.pos == 4  # history does not wrap
    assert c.forward(99).line == 3 and c.at_end()
    c.reset()
    assert c.pos == 0
    assert TraceCursor(Trace()).step is None


def test_viz_frame_draws_array_pointers_and_changes():
    prev, cur = _steps((5, "bubble", 1, [("a", [5, 2, 9]), ("j", 0)]), (6, "bubble", 1, [("a", [2, 5, 9]), ("j", 0), ("n", 3), ("big", 99), ("flag", True)]))
    f = viz_frame(cur, prev)
    assert f.array == (2, 5, 9) and f.mark == (0, 1)
    assert dict(f.pointers) == {"j": 0}  # n == len is out of range, big too, bools never
    assert "line 6" in f.label
    assert viz_frame(_steps((1, "m", 0, [("s", "text")]))[0]) is None


def test_parse_trace_lines_tolerates_a_torn_tail():
    lines = ['{"k":"step","f":"a.py","l":1,"fn":"<module>","d":0,"s":["<module>"],"v":[["x","1",1]]}',
             '{"k":"exc","msg":"ZeroDivisionError: division by zero"}', '{"k":"step","f":"a.py","l']
    t = parse_trace_lines(lines)
    assert len(t.steps) == 1 and t.steps[0].locals[0].value == 1 and "ZeroDivision" in t.error


# ---------------------------------------------------------------- Python adapter (real child process)

def test_python_tracer_records_lines_locals_and_stack(tmp_path: Path):
    src = tmp_path / "bubble.py"
    src.write_text(BUBBLE_PY, encoding="utf-8")
    t = PythonTraceAdapter(sys.executable).trace(str(src), cwd=str(tmp_path), max_steps=5000, max_bytes=10 ** 7, stop=None)
    assert not t.error and not t.truncated and "[1, 2, 5, 9]" in t.output
    assert [s.line for s in t.steps[:3]] == [1, 9, 10]
    inner = [s for s in t.steps if s.func == "bubble"]
    assert inner and inner[0].depth == 1 and inner[0].stack == ("<module>", "bubble")
    swaps = [s for s in inner if s.line == 6]
    assert len(swaps) == 4
    assert any(v.name == "a" and v.value == [1, 2, 5, 9] for v in t.steps[-1].locals) or any(
        v.name == "data" and v.value == [1, 2, 5, 9] for v in t.steps[-1].locals)


def test_python_tracer_caps_steps_and_keeps_the_trace(tmp_path: Path):
    src = tmp_path / "loop.py"
    src.write_text("i = 0\nwhile True:\n    i += 1\n", encoding="utf-8")
    t = PythonTraceAdapter(sys.executable).trace(str(src), cwd=str(tmp_path), max_steps=200, max_bytes=10 ** 7, stop=None)
    assert len(t.steps) == 200 and "200 steps" in t.truncated


def test_python_tracer_stop_kills_the_child(tmp_path: Path):
    src = tmp_path / "sleepy.py"
    src.write_text("import time\nwhile True:\n    time.sleep(0.01)\n", encoding="utf-8")
    stop = threading.Event()
    # Interpreter start-up alone can take most of a second on a busy machine;
    # stop only once the child has had time to record steps.
    threading.Timer(3.0, stop.set).start()
    t = PythonTraceAdapter(sys.executable, timeout_s=30).trace(str(src), cwd=str(tmp_path), max_steps=10 ** 9,
                                                              max_bytes=10 ** 9, stop=stop)
    assert "stopped by you" in t.truncated and t.steps


def test_python_tracer_reports_the_programs_exception(tmp_path: Path):
    src = tmp_path / "boom.py"
    src.write_text("x = 1\ny = x / 0\n", encoding="utf-8")
    t = PythonTraceAdapter(sys.executable).trace(str(src), cwd=str(tmp_path), max_steps=100, max_bytes=10 ** 6, stop=None)
    assert "ZeroDivisionError" in t.error and [s.line for s in t.steps] == [1, 2]


# ---------------------------------------------------------------- GDB/MI (recorded transcript)

def test_mi_parser_on_a_recorded_gdb_session():
    recs = [parse_record(l) for l in (GDB_FIX / "bubble_mi2.txt").read_text(encoding="utf-8").splitlines()]
    kinds = {r.kind for r in recs}
    assert {"result", "exec", "notify", "console", "prompt", "other"} <= kinds
    bkpt = next(r for r in recs if r.kind == "result" and "bkpt" in r.results)
    assert bkpt.results["bkpt"]["func"] == "main" and bkpt.results["bkpt"]["thread-groups"] == ["i1"]
    stops = [r for r in recs if r.kind == "exec" and r.klass == "stopped"]
    assert stops[0].results["reason"] == "breakpoint-hit" and stops[0].results["frame"]["line"] == "3"
    assert stops[-1].results["reason"] == "exited-normally"
    frames = next(r for r in recs if r.kind == "result" and "stack" in r.results).results["stack"]
    assert frames[0]["func"] == "main" and frames[0]["level"] == "0"
    variables = [r for r in recs if r.kind == "result" and "variables" in r.results][-1].results["variables"]
    tv = {v.name: v.value for v in variables_to_trace_vars(variables)}
    assert tv == {"j": 0, "i": 0, "a": [5, 2, 9, 1], "n": 4}
    console = [r.text for r in recs if r.kind == "console"]
    assert 'Using host libthread_db library "/lib/x86_64-linux-gnu/libthread_db.so.1".\n' in console
    assert any(r.kind == "other" and r.text.strip() == "1 2 5 9" for r in recs)  # program output


@pytest.mark.parametrize("line,check", [
    ('12^done,value="a\\tb\\\\c\\"d\\101"', lambda r: r.token == 12 and r.results["value"] == 'a\tb\\c"dA'),
    ('^error,msg="No symbol \\"x\\" in current context."', lambda r: r.klass == "error" and '"x"' in r.results["msg"]),
    ('*stopped,reason="signal-received",signal-name="SIGSEGV",frame={}', lambda r: r.results["frame"] == {}),
    ('^done,list=[],tuple={},mixed=["a",{x="1"}]', lambda r: r.results["mixed"] == ["a", {"x": "1"}]),
    ('^done,broken={x="1"', lambda r: r.kind == "other"),
])
def test_mi_parser_edge_cases(line, check):
    assert check(parse_record(line))


@pytest.mark.parametrize("text,value", [("4", 4), ("-3", -3), ("{1, 2, 3}", [1, 2, 3]), ("{1.5, 2}", [1.5, 2]),
                                        ("0x7ffe1234", None), ('"hi"', None), ("{x = 1, y = 2}", None), ("{}", None)])
def test_mi_values_for_the_visualizer(text, value):
    assert mi_value_to_visual(text) == value


def test_gdb_adapter_reports_missing_tools_kindly():
    ok, why = GdbTraceAdapter(gdb="", compiler="gcc").available()
    assert not ok and "gdb" in why
    ok, why = GdbTraceAdapter(gdb="/usr/bin/gdb", compiler="C:/VS/cl.exe").available()
    assert not ok and "MSVC" in why


@pytest.mark.requires_gcc
@pytest.mark.skipif(not (shutil.which("gdb") and shutil.which("gcc")) or sys.platform == "win32",
                    reason="needs gdb + gcc (live run)")
def test_gdb_adapter_live_bubble_sort(tmp_path: Path):
    src = tmp_path / "bubble.c"
    src.write_text((GDB_FIX / "bubble.c").read_text(encoding="utf-8"), encoding="utf-8")
    t = GdbTraceAdapter().trace(str(src), cwd=str(tmp_path), max_steps=400, max_bytes=10 ** 7, stop=None)
    assert not t.error, t.error
    assert t.steps[0].func == "main" and any(s.func == "swap" and s.depth == 1 for s in t.steps)
    last_a = [v.value for s in t.steps for v in s.locals if v.name == "a"][-1]
    assert last_a == [1, 2, 5, 9]
    assert "1 2 5 9" in t.output


# ---------------------------------------------------------------- service

class _FakeAdapter:
    name = "fake"

    def __init__(self, trace):
        self._t = trace

    def available(self):
        return True, ""

    def trace(self, source, *, cwd, max_steps, max_bytes, stop):
        assert max_steps == 5000
        return self._t


def test_service_traces_in_background_then_steps_both_ways():
    pub = []
    t = Trace(_steps((1, "<module>", 0, [("a", [3, 1])]), (2, "<module>", 0, [("a", [1, 3])]), (3, "<module>", 0, [])))
    svc = ExecutionLensService(lambda key: _FakeAdapter(t) if key.endswith(".py") else None, pub.append, lambda fn: fn())
    assert svc.trace_async("/x/a.py", "a.py", "/x")
    svc.join()
    st = pub[-1]
    assert st.state is LensState.READY and st.count == 3 and st.step.line == 1 and "3 steps" in st.message
    svc.step()
    assert pub[-1].step.line == 2 and pub[-1].viz.mark == (0, 1)
    svc.step_back()
    assert pub[-1].pos == 0
    assert svc.run_to_line(3) and pub[-1].step.line == 3
    assert not svc.run_to_line(1) and "not reached" in pub[-1].message
    assert not svc.trace_async("/x/a.txt", "a.txt", "/x") and pub[-1].state is LensState.FAILED


def test_service_reports_empty_or_crashing_traces():
    pub = []

    class Crash(_FakeAdapter):
        def trace(self, *a, **k):
            raise RuntimeError("adapter bug")

    svc = ExecutionLensService(lambda key: Crash(None), pub.append, lambda fn: fn())
    svc.trace_async("a.py", "a.py", ".")
    svc.join()
    assert pub[-1].state is LensState.FAILED and "adapter bug" in pub[-1].message
    assert svc.step() is None
