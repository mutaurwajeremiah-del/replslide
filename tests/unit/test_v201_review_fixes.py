"""Regression tests for problems found while reviewing the 2.0.1 branch."""
from __future__ import annotations

import queue
import sys
import threading
import time
from pathlib import Path

from contracts.enums import InputPolicy
from application.execution_service import ProcessHandlers
from infrastructure.execution.process_runner import SubprocessProcessPort
from infrastructure.execution.run_plan import InterpreterInfo, build_python_plan


def _slow_gui_dispatch() -> tuple:
    """A dispatch that runs callbacks on one worker thread, slowly, like a busy GUI thread."""
    jobs: "queue.Queue" = queue.Queue()

    def _worker() -> None:
        while True:
            fn = jobs.get()
            if fn is None:
                return
            time.sleep(1.0)  # a long GUI stall: a reader thread must wait, not drop bytes
            fn()

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return jobs.put, lambda: jobs.put(None)


def test_output_flood_loses_no_bytes_when_the_gui_is_slow(tmp_path: Path) -> None:
    """Coalescing output must never drop bytes: the run buffer feeds diagnostics and Output."""
    script = tmp_path / "flood.py"
    script.write_text(
        "import sys\nfor i in range(40000):\n    sys.stdout.write(f'line {i:06d} ' + 'x' * 40 + '\\n')\n",
        encoding="utf-8",
    )
    interp = InterpreterInfo(path=sys.executable, version="3", source="test")
    plan = build_python_plan(interp, script, cwd=tmp_path, stdin_policy=InputPolicy.NONE)
    dispatch, stop = _slow_gui_dispatch()
    chunks: list[bytes] = []
    done = threading.Event()
    port = SubprocessProcessPort(dispatch=dispatch)
    port.start(
        plan,
        ProcessHandlers(
            on_started=lambda _pid: None,
            on_stdout=chunks.append,
            on_stderr=lambda _b: None,
            on_exit=lambda _rc, _cr: done.set(),
            on_error=lambda _err: done.set(),
        ),
    )
    assert done.wait(timeout=60.0)
    deadline = time.monotonic() + 10.0
    expected = 40000 * len("line 000000 " + "x" * 40 + "\n")
    while time.monotonic() < deadline and sum(len(c) for c in chunks) < expected:
        time.sleep(0.05)
    stop()
    data = b"".join(chunks).replace(b"\r\n", b"\n")
    assert len(data) == expected
    assert data.startswith(b"line 000000 ") and b"line 039999 " in data


def test_debounced_analysis_republishes_the_editor_summary(tmp_path: Path) -> None:
    """After typing stops, the editor's problem summary must catch up, not stay a key behind."""
    from application.workspace_controller import LIVE_ANALYSIS_DEBOUNCE_S, WorkspaceController, WorkspacePaths
    from contracts.testing import FakeClock, FakeScheduler
    from contracts.view_states import EditorViewState

    clock = FakeClock()
    scheduler = FakeScheduler(clock)
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg",
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        log_dir=tmp_path / "logs",
    )
    ctrl = WorkspaceController(clock=clock, scheduler=scheduler, paths=paths, safe_mode=True)
    ctrl.probe_environment(run_com_probe=False)
    try:
        ctrl.create_or_open_sample_project(tmp_path / "samples")
        key = ctrl.tabs.active
        assert key is not None
        seen: list[EditorViewState] = []
        ctrl.bus.subscribe(EditorViewState, seen.append)
        ctrl.update_buffer(key, ctrl.buffer_text(key) + "\nint broken(void) {\n")
        scheduler.advance(LIVE_ANALYSIS_DEBOUNCE_S + 0.05)
        assert seen, "no editor state was published"
        latest = ctrl.editor_view_state().diagnostics_summary
        assert sum(latest.values()) > 0, "the unclosed brace should be reported"
        assert dict(seen[-1].diagnostics_summary) == dict(latest)
    finally:
        ctrl.shutdown()
