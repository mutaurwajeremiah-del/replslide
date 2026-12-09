"""GDB/MI for the Execution Lens C/C++ adapter (P3-23).

``parse_record`` parses one MI output line (result, async, stream records) into a
``MiRecord`` using the MI value grammar (c-strings, tuples, lists). ``GdbTraceAdapter``
compiles the file with ``-g -O0``, drives ``gdb --interpreter=mi2`` step by step, and
records file/line/function/stack/locals into the shared trace model. It only runs when gdb
(and gcc/clang) are present; the parser is tested with recorded transcripts.
"""
from __future__ import annotations

import logging

import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import Any, List, Optional, Tuple

from domain.trace_model import Trace, TraceStep, TraceVar
from infrastructure.execution.python_tracer import lens_workdir

# ---------------------------------------------------------------- MI grammar


_log = logging.getLogger(__name__)


class MiParseError(ValueError):
    pass


@dataclass
class MiRecord:
    kind: str  # "result" (^) | "exec" (*) | "status" (+) | "notify" (=) | "console" (~) | "target" (@) | "log" (&) | "prompt" | "other"
    token: Optional[int] = None
    klass: str = ""  # done / running / error / exit / stopped / ...
    results: dict = field(default_factory=dict)
    text: str = ""  # stream payload or raw line


_ESC = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "a": "\a", "b": "\b", "f": "\f", "v": "\v", "e": "\x1b"}


class _P:
    def __init__(self, s: str) -> None:
        self.s, self.i = s, 0

    def peek(self) -> str:
        return self.s[self.i] if self.i < len(self.s) else ""

    def eat(self, ch: str) -> None:
        if self.peek() != ch:
            raise MiParseError(f"expected {ch!r} at {self.i} in {self.s[:80]!r}")
        self.i += 1

    def cstring(self) -> str:
        self.eat('"')
        out = []
        raw = bytearray()  # consecutive octal escapes are UTF-8 bytes, not Latin-1 characters

        def flush() -> None:
            if raw:
                out.append(raw.decode("utf-8", "replace"))
                raw.clear()

        while True:
            if self.i >= len(self.s):
                raise MiParseError("unterminated string")
            c = self.s[self.i]
            self.i += 1
            if c == '"':
                flush()
                return "".join(out)
            if c == "\\":
                if self.i >= len(self.s):
                    raise MiParseError("unterminated escape")
                e = self.s[self.i]
                self.i += 1
                if e in "01234567":  # octal byte escape
                    j = self.i
                    while j < len(self.s) and j < self.i + 2 and self.s[j] in "01234567":
                        j += 1
                    raw.append(int(e + self.s[self.i:j], 8) & 0xFF)
                    self.i = j
                    continue
                flush()
                out.append(_ESC.get(e, e))
            else:
                flush()
                out.append(c)

    def name(self) -> str:
        m = re.compile(r"[A-Za-z_][\w-]*").match(self.s, self.i)
        if not m:
            raise MiParseError(f"expected a name at {self.i}")
        self.i = m.end()
        return m.group(0)

    def value(self) -> Any:
        c = self.peek()
        if c == '"':
            return self.cstring()
        if c == "{":
            self.i += 1
            d: dict = {}
            if self.peek() == "}":
                self.i += 1
                return d
            while True:
                k, v = self.result()
                d[k] = v
                if self.peek() == ",":
                    self.i += 1
                    continue
                self.eat("}")
                return d
        if c == "[":
            self.i += 1
            items: list = []
            if self.peek() == "]":
                self.i += 1
                return items
            while True:
                if self.peek() in '"{[':
                    items.append(self.value())
                else:
                    _k, v = self.result()
                    items.append(v)
                if self.peek() == ",":
                    self.i += 1
                    continue
                self.eat("]")
                return items
        raise MiParseError(f"unexpected {c!r} at {self.i}")

    def result(self) -> Tuple[str, Any]:
        k = self.name()
        self.eat("=")
        return k, self.value()


_HEAD = re.compile(r"^(\d*)([\^*+=~@&])")


def parse_record(line: str) -> MiRecord:
    line = line.rstrip("\r\n")
    if line.strip() == "(gdb)":
        return MiRecord("prompt")
    m = _HEAD.match(line)
    if not m:
        return MiRecord("other", text=line)  # program output on the shared terminal
    token = int(m.group(1)) if m.group(1) else None
    sigil = m.group(2)
    p = _P(line)
    p.i = m.end()
    if sigil in "~@&":
        kind = {"~": "console", "@": "target", "&": "log"}[sigil]
        try:
            return MiRecord(kind, token, text=p.cstring())
        except MiParseError:
            return MiRecord("other", text=line)
    kind = {"^": "result", "*": "exec", "+": "status", "=": "notify"}[sigil]
    try:
        klass = p.name()
        results: dict = {}
        while p.peek() == ",":
            p.i += 1
            k, v = p.result()
            results[k] = v
        return MiRecord(kind, token, klass, results)
    except MiParseError:
        return MiRecord("other", text=line)


# ---------------------------------------------------------------- values → trace vars

_INT = re.compile(r"^-?\d+$")
_FLOAT = re.compile(r"^-?\d+\.\d*(e[+-]?\d+)?$", re.I)


def mi_value_to_visual(text: str) -> Any:
    """'{5, 2, 9, 1}' -> [5,2,9,1]; '4' -> 4; pointers/structs/strings -> None."""
    t = text.strip()
    if _INT.match(t):
        return int(t)
    if t.startswith("{") and t.endswith("}") and "=" not in t:
        parts = [x.strip() for x in t[1:-1].split(",") if x.strip()]
        vals: list = []
        for p in parts[:64]:
            if _INT.match(p):
                vals.append(int(p))
            elif _FLOAT.match(p):
                vals.append(float(p))
            else:
                return None
        return vals or None
    return None


def variables_to_trace_vars(variables: list) -> Tuple[TraceVar, ...]:
    out = []
    for v in variables[:40]:
        if isinstance(v, dict) and "name" in v:
            val = str(v.get("value", ""))
            disp = val if len(val) <= 120 else val[:119] + "…"
            out.append(TraceVar(str(v["name"]), disp, mi_value_to_visual(val)))
    return tuple(out)


# ---------------------------------------------------------------- live adapter


class GdbTraceAdapter:
    """C/C++ via GDB/MI. Needs gdb plus gcc/clang (MSVC builds are not debuggable by gdb)."""

    name = "gdb"

    def __init__(self, gdb: Optional[str] = None, compiler: Optional[str] = None, *, popen=subprocess.Popen,
                 job_factory=None, step_timeout_s: float = 10.0) -> None:
        self.gdb = (shutil.which("gdb") or "") if gdb is None else gdb
        self.compiler = (shutil.which("gcc") or shutil.which("clang") or "") if compiler is None else compiler
        self._popen = popen
        self._job_factory = job_factory
        self.step_timeout_s = step_timeout_s

    def available(self) -> Tuple[bool, str]:
        if not self.gdb:
            return False, "gdb was not found. Install MinGW-w64 gdb (or put gdb on PATH) to trace C/C++."
        if not self.compiler or os.path.basename(self.compiler).lower().startswith("cl"):
            return False, "Tracing C/C++ needs gcc or clang (MSVC programs can't be stepped by gdb)."
        return True, ""

    def _compile(self, source: str, workdir: str) -> str:
        exe = os.path.join(workdir, "lens_prog" + (".exe" if os.name == "nt" else ""))
        is_cpp = source.lower().endswith((".cpp", ".cc", ".cxx"))
        comp = self.compiler
        base = os.path.basename(comp)
        if is_cpp and base.lower().startswith("gcc"):
            comp = os.path.join(os.path.dirname(comp), "g++" + base[3:])
        elif is_cpp and base.lower().startswith("clang") and not base.lower().startswith("clang++"):
            comp = os.path.join(os.path.dirname(comp), "clang++" + base[5:])
        res = subprocess.run([comp, "-g", "-O0", source, "-o", exe], capture_output=True, text=True,
                             timeout=60, creationflags=0x08000000 if os.name == "nt" else 0)
        if res.returncode != 0:
            raise RuntimeError("The program did not compile:\n" + (res.stderr or res.stdout)[-2000:])
        return exe

    def trace(self, source: str, *, cwd: str, max_steps: int, max_bytes: int, stop) -> Trace:
        ok, why = self.available()
        if not ok:
            return Trace(error=why, language="c")
        with lens_workdir() as tmp:
            try:
                exe = self._compile(os.path.abspath(source), tmp)
            except Exception as exc:
                return Trace(error=str(exc), language="c")
            return self._drive(exe, os.path.basename(source), cwd, max_steps, max_bytes, stop)

    def _drive(self, exe: str, src_name: str, cwd: str, max_steps: int, max_bytes: int, stop) -> Trace:
        proc = self._popen([self.gdb, "--interpreter=mi2", "--nx", "--quiet", exe], stdin=subprocess.PIPE,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=cwd or None, text=True,
                           encoding="utf-8", errors="replace", bufsize=1,
                           creationflags=0x08000000 if os.name == "nt" else 0)
        job = None
        if self._job_factory is not None:
            try:
                job = self._job_factory()
                job.assign_pid(proc.pid)
            except Exception:
                job = None
        lines: "queue.Queue[Optional[str]]" = queue.Queue()

        def reader() -> None:
            for ln in proc.stdout:
                lines.put(ln)
            lines.put(None)

        threading.Thread(target=reader, daemon=True, name="pw-gdb-reader").start()
        trace = Trace(language="c")
        output: List[str] = []
        token = [0]

        def send(cmd: str) -> int:
            token[0] += 1
            proc.stdin.write(f"{token[0]}{cmd}\n")
            proc.stdin.flush()
            return token[0]

        def wait(tok: Optional[int] = None, want_stop: bool = False) -> MiRecord:
            deadline = time.monotonic() + self.step_timeout_s
            while True:
                # Poll in short slices so Stop takes effect at once, not after a full step timeout.
                if stop is not None and stop.is_set():
                    raise InterruptedError("stopped")
                try:
                    ln = lines.get(timeout=0.05)
                except queue.Empty:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("gdb did not answer in time") from None
                    continue
                if ln is None:
                    raise EOFError("gdb exited")
                rec = parse_record(ln)
                if rec.kind == "other" and ln.strip():
                    output.append(ln.rstrip("\n"))
                if rec.kind == "result" and rec.klass == "error":
                    raise RuntimeError(str(rec.results.get("msg", "gdb error")))
                if want_stop and rec.kind == "exec" and rec.klass == "stopped":
                    return rec
                if not want_stop and rec.kind == "result" and (tok is None or rec.token == tok):
                    return rec

        size = 0
        abort = False  # Stop / timeout / gdb error: kill now instead of a polite -gdb-exit
        try:
            wait(send("-gdb-set confirm off"))
            wait(send("-break-insert -f main"))
            send("-exec-run")
            stopped = wait(want_stop=True)
            while True:
                reason = str(stopped.results.get("reason", ""))
                if reason.startswith("exited") or reason == "signal-received":
                    if reason == "signal-received":
                        trace.error = f"Program received {stopped.results.get('signal-name', 'a signal')}"
                    break
                frame = stopped.results.get("frame", {}) or {}
                if os.path.basename(str(frame.get("file", ""))) != src_name:
                    send("-exec-finish")  # stepped into code we don't trace (library)
                    stopped = wait(want_stop=True)
                    continue
                frames = wait(send("-stack-list-frames")).results.get("stack", [])
                stack = tuple(str(f.get("func", "?")) for f in reversed(frames)
                              if isinstance(f, dict) and os.path.basename(str(f.get("file", ""))) == src_name)
                variables = wait(send("-stack-list-variables --all-values")).results.get("variables", [])
                step = TraceStep(len(trace.steps), src_name, int(frame.get("line", 0) or 0), str(frame.get("func", "?")),
                                 max(0, len(stack) - 1), "line", variables_to_trace_vars(variables), stack)
                trace.steps.append(step)
                size += 200 + sum(len(v.display) for v in step.locals)
                if len(trace.steps) >= max_steps:
                    trace.truncated = f"stopped after {max_steps} steps"
                    break
                if size >= max_bytes:
                    trace.truncated = f"stopped after {max_bytes // (1024 * 1024)} MB of trace"
                    break
                send("-exec-step")
                stopped = wait(want_stop=True)
        except InterruptedError:
            trace.truncated = "stopped by you"
            abort = True
        except (TimeoutError, EOFError, RuntimeError, OSError, ValueError) as exc:
            trace.error = str(exc)
            abort = True
        finally:
            if not abort:
                try:
                    proc.stdin.write("-gdb-exit\n")
                    proc.stdin.flush()
                except Exception:
                    _log.debug("cleanup step failed", exc_info=True)
                    abort = True
            exited = False
            if not abort:
                try:
                    proc.wait(timeout=3)
                    exited = True
                except Exception:
                    _log.debug("gdb did not exit in time", exc_info=True)
            if not exited:
                # Kill gdb and the program it debugs (the job object owns the whole tree).
                if job is not None:
                    try:
                        job.terminate()
                    except Exception:
                        _log.debug("job terminate failed", exc_info=True)
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except Exception:
                    _log.debug("gdb kill failed", exc_info=True)
            if job is not None:
                try:
                    job.close()
                except Exception:
                    _log.debug("cleanup step failed", exc_info=True)
        trace.output = "\n".join(output)[-100_000:]
        return trace
