"""Lane B (B9) tests: Windows Job Object memory cap, instant child-tree kill, timeout, and output cap."""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from pathlib import Path

import pytest

from application.execution_service import ProcessHandlers
from contracts.enums import InputPolicy
from infrastructure.execution.job_object import (
    JOB_OBJECT_LIMIT_BREAKAWAY_OK,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    JOB_OBJECT_LIMIT_PROCESS_MEMORY,
    JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK,
    JobObject,
)
from infrastructure.execution.process_runner import SubprocessProcessPort
from infrastructure.execution.run_plan import InterpreterInfo, build_python_plan

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows Job Object sandbox tests")


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return False
    try:
        code = ctypes.c_ulong(0)
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def _run_script(tmp_path: Path, code: str, *, memory_limit_bytes=256 * 1024 * 1024, output_max_bytes=10 * 1024 * 1024, timeout_s=5.0):
    script = tmp_path / "prog.py"
    script.write_text(code, encoding="utf-8")
    port = SubprocessProcessPort()
    interp = InterpreterInfo(path=sys.executable, version="3.13", source="test", available=True)
    plan = build_python_plan(
        interp,
        script,
        cwd=tmp_path,
        timeout_s=timeout_s,
        stdin_policy=InputPolicy.NONE,
        memory_limit_bytes=memory_limit_bytes,
        output_max_bytes=output_max_bytes,
    )
    out = bytearray()
    err = bytearray()
    done = threading.Event()
    res: dict[str, object] = {}

    def on_started(pid: int) -> None:
        res["pid"] = pid

    def on_exit(code_val: int, crashed: bool) -> None:
        res["code"] = code_val
        res["crashed"] = crashed
        done.set()

    handlers = ProcessHandlers(
        on_started=on_started,
        on_stdout=out.extend,
        on_stderr=err.extend,
        on_exit=on_exit,
        on_error=lambda info: res.setdefault("error", info),
    )
    handle = port.start(plan, handlers)
    return handle, out, err, done, res


def test_job_object_sets_memory_limit_and_never_sets_breakaway_flags() -> None:
    cap = 256 * 1024 * 1024
    job = JobObject(kill_on_close=True, memory_limit_bytes=cap)
    try:
        assert (job.limit_flags & JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE) != 0
        assert (job.limit_flags & JOB_OBJECT_LIMIT_PROCESS_MEMORY) != 0
        assert (job.limit_flags & JOB_OBJECT_LIMIT_BREAKAWAY_OK) == 0
        assert (job.limit_flags & JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK) == 0

        info = job._EXTENDED_LIMIT_INFORMATION()
        ok = job._kernel32.QueryInformationJobObject(
            job._handle,
            9,
            job._ctypes.byref(info),
            job._ctypes.sizeof(info),
            None,
        )
        assert ok
        assert int(info.BasicLimitInformation.LimitFlags) & JOB_OBJECT_LIMIT_PROCESS_MEMORY
        assert int(info.ProcessMemoryLimit) == cap
    finally:
        job.close()


def test_child_spawning_process_stops_in_under_1s(tmp_path: Path) -> None:
    code = (
        "import subprocess, sys, time\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "print(f'CHILD:{p.pid}', flush=True)\n"
        "time.sleep(60)\n"
    )
    handle, out, _err, done, _res = _run_script(tmp_path, code)
    deadline = time.perf_counter() + 5.0
    child_pid = 0
    while time.perf_counter() < deadline:
        txt = out.decode("utf-8", errors="replace")
        if "CHILD:" in txt and "\n" in txt.split("CHILD:", 1)[1]:
            child_pid = int(txt.split("CHILD:", 1)[1].splitlines()[0].strip())
            break
        time.sleep(0.02)
    assert child_pid > 0
    assert _pid_alive(child_pid)

    t_kill = time.perf_counter()
    handle.close_job()
    assert done.wait(timeout=1.0), "Parent did not exit within 1s after close_job"
    kill_elapsed = time.perf_counter() - t_kill
    assert kill_elapsed <= 1.0

    # Brief poll for kernel handle cleanup on grandchild
    wait_end = time.perf_counter() + 1.0
    while _pid_alive(child_pid) and time.perf_counter() < wait_end:
        time.sleep(0.01)
    assert not _pid_alive(child_pid)


def test_infinite_loop_stops_within_1s_on_timeout(tmp_path: Path) -> None:
    handle, _out, _err, done, _res = _run_script(tmp_path, "while True:\n    pass\n")
    time.sleep(0.15)
    t_stop = time.perf_counter()
    handle.close_job()
    assert done.wait(timeout=1.0)
    assert (time.perf_counter() - t_stop) <= 1.0


def test_2gb_allocation_stopped_by_memory_limit_within_1s(tmp_path: Path) -> None:
    code = "print('READY', flush=True)\nb = bytearray(2 * 1024 * 1024 * 1024)\nprint('ALLOC_OK', len(b))\n"
    handle, out, _err, done, res = _run_script(
        tmp_path,
        code,
        memory_limit_bytes=256 * 1024 * 1024,
    )
    deadline = time.perf_counter() + 5.0
    while b"READY" not in out and time.perf_counter() < deadline:
        time.sleep(0.01)
    assert b"READY" in out
    t_alloc = time.perf_counter()
    assert done.wait(timeout=2.0)
    assert (time.perf_counter() - t_alloc) <= 1.0
    assert b"ALLOC_OK" not in out
    assert int(res["code"]) != 0


def test_normal_program_unaffected_and_output_cap_enforced(tmp_path: Path) -> None:
    handle, out, _err, done, res = _run_script(tmp_path, "print('hello_ok')\n", memory_limit_bytes=512 * 1024 * 1024)
    assert done.wait(timeout=3.0)
    assert int(res["code"]) == 0
    assert b"hello_ok" in out

    flood = "for i in range(500):\n    print('x' * 100)\n"
    handle2, out2, _err2, done2, res2 = _run_script(
        tmp_path,
        flood,
        output_max_bytes=2048,
    )
    assert done2.wait(timeout=3.0)
    assert int(res2["code"]) == 0
    assert b"output limit reached" in out2
    assert len(out2) < 4096
