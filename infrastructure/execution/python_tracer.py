"""Execution Lens Python adapter (P3-23): runs the bootstrap tracer in the program's own
interpreter as a child process (never in the app), inside a kill-on-close Job Object on
Windows, with a wall-clock timeout and a Stop event."""
from __future__ import annotations

import contextlib
import logging

import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Optional, Tuple

from domain.trace_model import Trace, parse_trace_lines

_log = logging.getLogger(__name__)
BOOTSTRAP = Path(__file__).resolve().parents[2] / "resources" / "lens" / "py_trace_bootstrap.py"


@contextlib.contextmanager
def lens_workdir():
    """A temp folder for one trace that never turns a finished trace into an error.

    On Windows the traced program's .exe can stay locked for a moment after gdb or the
    child exits; TemporaryDirectory would then raise "[WinError 5] Access is denied" from
    its cleanup and replace the result. Retry briefly, then leave the folder to the OS."""
    tmp = tempfile.mkdtemp(prefix="pw-lens-")
    try:
        yield tmp
    finally:
        for _ in range(20):
            shutil.rmtree(tmp, ignore_errors=True)
            if not os.path.exists(tmp):
                break
            time.sleep(0.1)
        else:
            logging.getLogger(__name__).debug("Could not remove trace folder %s", tmp)


def run_child(argv, *, cwd: str, stop: Optional[threading.Event], timeout_s: float,
              job_factory: Optional[Callable[[], object]] = None, popen=subprocess.Popen) -> Tuple[int, str, str]:
    """Run a child with captured output; Stop or timeout kills it (Job Object on Windows)."""
    proc = popen(list(argv), cwd=cwd or None, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                 stderr=subprocess.PIPE, creationflags=0x08000000 if os.name == "nt" else 0)
    job = None
    if job_factory is not None:
        try:
            job = job_factory()
            job.assign_pid(proc.pid)
        except Exception:
            job = None
    out_chunks: list = []
    err_chunks: list = []

    def pump(stream, sink):
        for chunk in iter(lambda: stream.read(4096), b""):
            if sum(len(c) for c in sink) < 200_000:
                sink.append(chunk)

    threads = [threading.Thread(target=pump, args=(proc.stdout, out_chunks), daemon=True),
               threading.Thread(target=pump, args=(proc.stderr, err_chunks), daemon=True)]
    for t in threads:
        t.start()
    end = time.monotonic() + timeout_s
    reason = ""
    while True:
        try:
            proc.wait(timeout=0.05)
            break
        except subprocess.TimeoutExpired:
            pass
        if stop is not None and stop.is_set():
            reason = "stopped by you"
        elif time.monotonic() > end:
            reason = f"stopped after {int(timeout_s)} s"
        if reason:
            if job is not None:
                try:
                    job.terminate()
                except Exception:
                    proc.kill()
            else:
                proc.kill()
            break
    proc.wait()
    for t in threads:
        t.join(2)
    if job is not None:
        try:
            job.close()
        except Exception:
            _log.debug("cleanup step failed", exc_info=True)
    dec = lambda chunks: b"".join(chunks).decode("utf-8", "replace")  # noqa: E731
    return (proc.returncode if not reason else -1), dec(out_chunks), (dec(err_chunks) + (f"\n[{reason}]" if reason else ""))



class PythonTraceAdapter:
    name = "python"

    def __init__(self, interpreter: str, *, job_factory: Optional[Callable[[], object]] = None,
                 timeout_s: float = 60.0) -> None:
        self.interpreter = interpreter
        self._job_factory = job_factory
        self.timeout_s = timeout_s

    def available(self) -> Tuple[bool, str]:
        if not self.interpreter:
            return False, "No Python interpreter was found."
        if not BOOTSTRAP.is_file():
            return False, "The tracer script is missing from this installation."
        return True, ""

    def trace(self, source: str, *, cwd: str, max_steps: int, max_bytes: int, stop) -> Trace:
        ok, why = self.available()
        if not ok:
            return Trace(error=why, language="python")
        with lens_workdir() as tmp:
            out = os.path.join(tmp, "trace.jsonl")
            code, stdout, stderr = run_child(
                [self.interpreter, "-X", "utf8", str(BOOTSTRAP), out, str(max_steps), str(max_bytes), source],
                cwd=cwd, stop=stop, timeout_s=self.timeout_s, job_factory=self._job_factory)
            try:
                with open(out, encoding="utf-8", errors="replace") as fh:
                    trace = parse_trace_lines(fh, "python")
            except FileNotFoundError:
                trace = Trace(language="python", error="The tracer did not start.")
        trace.output = (stdout + ("\n" + stderr if stderr.strip() else ""))[-100_000:]
        if code == -1 and not trace.truncated:
            trace.truncated = stderr.strip().splitlines()[-1].strip("[]") if stderr.strip() else "stopped"
        if trace.error == "" and code not in (0, -1) and not trace.steps:
            trace.error = stderr.strip()[-500:] or f"exit code {code}"
        return trace
