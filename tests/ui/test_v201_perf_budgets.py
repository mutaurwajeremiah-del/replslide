"""Performance budget regression tests for ReplSlide 2.0.1 (F1, F2, F6, Section C)."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import gc
import statistics
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QElapsedTimer, QEvent, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.commands import ProjectSpec
from contracts.enums import RunState


@pytest.mark.perf
def test_perf_first_output_python(tmp_path: Path, app, monkeypatch) -> None:
    monkeypatch.setattr(QDialog, "exec", lambda self, *a, **k: 0)
    monkeypatch.setattr(QMessageBox, "exec", lambda self, *a, **k: 0)
    boot = create_application(
        ["--safe"],
        paths=WorkspacePaths(tmp_path / "c", tmp_path / "d", tmp_path / "ca", tmp_path / "l"),
        run_com_probe=False,
    )
    win, ctl = boot.window, boot.controller
    try:
        win.resize(1366, 768)
        win.show()
        for _ in range(15):
            app.processEvents()
        ctl.create_project(ProjectSpec(name="PerfPy", location=str(tmp_path / "p"), language="python"))
        src = ctl.projects.root / "src"
        src.mkdir(exist_ok=True)
        (src / "hello.py").write_text("print('hello')\n", encoding="utf-8")
        ctl.invalidate_runnable_files()
        ctl.open_file("src/hello.py", activate=True)
        for _ in range(10):
            app.processEvents()
        win.bottom_panel.console.clear()
        gc.collect()
        t0 = time.perf_counter()
        ctl.run_active()
        seen = None
        while time.perf_counter() - t0 < 15.0:
            app.processEvents()
            if "hello" in win.bottom_panel.console.output.toPlainText():
                seen = time.perf_counter() - t0
                break
            time.sleep(0.002)
        assert seen is not None, "Did not see python output"
        print(f"\n[perf] hello.py first_output={seen:.3f}s")
        assert seen <= 1.0, f"hello.py first output took {seen:.3f}s (budget <= 1.0s)"
        while ctl.execution.view_state().state not in (RunState.FINISHED, RunState.IDLE):
            app.processEvents()
            time.sleep(0.01)
    finally:
        win._confirm_unsaved_before_close = lambda *a, **k: True
        win.close()
        boot.uninstall_crash_hook()


@pytest.mark.perf
@pytest.mark.requires_gcc
def test_perf_first_output_c(tmp_path: Path, app, monkeypatch) -> None:
    import shutil

    if shutil.which("gcc") is None:
        pytest.skip("gcc not on PATH")
    monkeypatch.setattr(QDialog, "exec", lambda self, *a, **k: 0)
    monkeypatch.setattr(QMessageBox, "exec", lambda self, *a, **k: 0)
    boot = create_application(
        ["--safe"],
        paths=WorkspacePaths(tmp_path / "c", tmp_path / "d", tmp_path / "ca", tmp_path / "l"),
        run_com_probe=False,
    )
    win, ctl = boot.window, boot.controller
    try:
        win.resize(1366, 768)
        win.show()
        for _ in range(15):
            app.processEvents()
        ctl.create_project(ProjectSpec(name="PerfC", location=str(tmp_path / "p"), language="c"))
        src = ctl.projects.root / "src"
        src.mkdir(exist_ok=True)
        (src / "hello.c").write_text('#include <stdio.h>\nint main(void) { printf("hello\\n"); return 0; }\n', encoding="utf-8")
        ctl.invalidate_runnable_files()
        ctl.open_file("src/hello.c", activate=True)
        for _ in range(10):
            app.processEvents()
        times: list[float] = []
        for _ in range(2):
            win.bottom_panel.console.clear()
            gc.collect()
            t0 = time.perf_counter()
            ctl.run_active()
            seen = None
            while time.perf_counter() - t0 < 30.0:
                app.processEvents()
                if "hello" in win.bottom_panel.console.output.toPlainText():
                    seen = time.perf_counter() - t0
                    break
                time.sleep(0.002)
            assert seen is not None, "Did not see C output"
            times.append(seen)
            while ctl.execution.view_state().state not in (RunState.FINISHED, RunState.IDLE):
                app.processEvents()
                time.sleep(0.01)
        print(f"\n[perf] hello.c first_output={[round(x, 3) for x in times]}")
        assert min(times) <= 3.0, f"hello.c first output took {[round(x, 3) for x in times]} (budget <= 3.0s)"
    finally:
        win._confirm_unsaved_before_close = lambda *a, **k: True
        win.close()
        boot.uninstall_crash_hook()


@pytest.mark.perf
def test_perf_f6_ribbon_tab_switch_within_budget(tmp_path: Path, app, monkeypatch) -> None:
    monkeypatch.setattr(QDialog, "exec", lambda self, *a, **k: 0)
    monkeypatch.setattr(QMessageBox, "exec", lambda self, *a, **k: 0)
    boot = create_application(
        ["--safe"],
        paths=WorkspacePaths(tmp_path / "c", tmp_path / "d", tmp_path / "ca", tmp_path / "l"),
        run_com_probe=False,
    )
    win, ctl = boot.window, boot.controller
    try:
        win.resize(1366, 768)
        win.show()
        for _ in range(15):
            app.processEvents()
        ctl.create_project(ProjectSpec(name="PerfRib", location=str(tmp_path / "p"), language="c"))
        for _ in range(15):
            app.processEvents()
        chrome = win.ribbon_chrome
        ids = list(chrome.pages.keys())
        # First round populates initial fits
        for tid in ids:
            chrome.select_tab(tid)
            app.processEvents()
        settle = time.perf_counter() + 0.25
        while time.perf_counter() < settle:
            app.processEvents()
            time.sleep(0.005)
        gc.collect()
        per_tab: dict[str, list[float]] = {tid: [] for tid in ids}
        for _ in range(3):
            for tid in ids:
                t0 = time.perf_counter()
                chrome.select_tab(tid)
                app.processEvents()
                app.processEvents()
                per_tab[tid].append((time.perf_counter() - t0) * 1000.0)
        medians = {k: round(statistics.median(v), 1) for k, v in per_tab.items()}
        worst_med = max(statistics.median(v) for v in per_tab.values())
        worst_max = max(max(v) for v in per_tab.values())
        print(f"\n[perf] ribbon_switch medians={medians} worst_med={worst_med:.1f}ms worst_max={worst_max:.1f}ms")
        assert worst_med <= 60.0, f"Ribbon tab switch median {worst_med:.1f} ms (budget <= 60 ms)"
    finally:
        win._confirm_unsaved_before_close = lambda *a, **k: True
        win.close()
        boot.uninstall_crash_hook()


@pytest.mark.perf
def test_perf_f1_typing_5000_line_file_within_budget(tmp_path: Path, app, monkeypatch) -> None:
    monkeypatch.setattr(QDialog, "exec", lambda self, *a, **k: 0)
    monkeypatch.setattr(QMessageBox, "exec", lambda self, *a, **k: 0)
    boot = create_application(
        ["--safe"],
        paths=WorkspacePaths(tmp_path / "c", tmp_path / "d", tmp_path / "ca", tmp_path / "l"),
        run_com_probe=False,
    )
    win, ctl = boot.window, boot.controller
    try:
        win.resize(1366, 768)
        win.show()
        for _ in range(15):
            app.processEvents()
        ctl.create_project(ProjectSpec(name="Type5k", location=str(tmp_path / "p"), language="c"))
        src = ctl.projects.root / "src"
        src.mkdir(exist_ok=True)
        lines = ["#include <stdio.h>", ""]
        lines.extend(f"int f{i}(int x) {{ return x * {i % 97} + {i}; }} /* line {i} */" for i in range(4990))
        lines.append("int main(void) { return f1(2); }")
        (src / "big.c").write_text("\n".join(lines) + "\n", encoding="utf-8")
        ctl.invalidate_runnable_files()
        ctl.open_file("src/big.c", activate=True)
        for _ in range(30):
            app.processEvents()
        ed = win.workbench.editor
        ed.setFocus()
        ed.moveCursor(ed.textCursor().MoveOperation.End)
        gc.collect()
        keys_ms: list[float] = []
        sample = "int extra_var = 42; "
        for i in range(80):
            t0 = time.perf_counter()
            QTest.keyClick(ed, sample[i % len(sample)])
            app.processEvents()
            keys_ms.append((time.perf_counter() - t0) * 1000.0)
            end = time.perf_counter() + 0.05
            while time.perf_counter() < end:
                app.processEvents()
                time.sleep(0.002)
        med = statistics.median(keys_ms)
        mx = max(keys_ms)
        print(f"\n[perf] typing_5000 median={med:.1f}ms max={mx:.1f}ms")
        assert med <= 40.0, f"Median typing lag {med:.1f} ms > 40 ms"
        assert mx <= 150.0, f"Max typing lag {mx:.1f} ms > 150 ms"
    finally:
        win._confirm_unsaved_before_close = lambda *a, **k: True
        win.close()
        boot.uninstall_crash_hook()


@pytest.mark.perf
def test_perf_f2_output_flood_ui_stall_within_budget(tmp_path: Path, app, monkeypatch) -> None:
    monkeypatch.setattr(QDialog, "exec", lambda self, *a, **k: 0)
    monkeypatch.setattr(QMessageBox, "exec", lambda self, *a, **k: 0)
    boot = create_application(
        ["--safe"],
        paths=WorkspacePaths(tmp_path / "c", tmp_path / "d", tmp_path / "ca", tmp_path / "l"),
        run_com_probe=False,
    )
    win, ctl = boot.window, boot.controller
    try:
        win.resize(1366, 768)
        win.show()
        for _ in range(15):
            app.processEvents()
        ctl.create_project(ProjectSpec(name="Flood", location=str(tmp_path / "p"), language="python"))
        ctl.settings.set("run.timeout_s", 4)
        src = ctl.projects.root / "src"
        src.mkdir(exist_ok=True)
        (src / "flood.py").write_text("while True:\n    print('x' * 100)\n", encoding="utf-8")
        ctl.invalidate_runnable_files()
        ctl.open_file("src/flood.py", activate=True)
        for _ in range(10):
            app.processEvents()
        gc.collect()

        et = QElapsedTimer()
        et.start()
        last = {"t": et.elapsed()}
        max_gap = {"ms": 0.0}

        def tick() -> None:
            now = et.elapsed()
            max_gap["ms"] = max(max_gap["ms"], float(now - last["t"]))
            last["t"] = now

        probe = QTimer()
        probe.timeout.connect(tick)
        probe.start(20)
        ctl.run_active()
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            app.processEvents()
            if ctl.execution.view_state().state == RunState.FINISHED:
                break
            time.sleep(0.003)
        end_drain = time.monotonic() + 1.0
        while time.monotonic() < end_drain:
            app.processEvents()
            time.sleep(0.005)
        probe.stop()
        print(f"\n[perf] flood_max_stall={max_gap['ms']:.1f}ms")
        assert max_gap["ms"] <= 300.0, f"Longest flood UI stall was {max_gap['ms']:.1f} ms (budget <= 300 ms)"
    finally:
        win._confirm_unsaved_before_close = lambda *a, **k: True
        win.close()
        boot.uninstall_crash_hook()


@pytest.mark.perf
def test_perf_f17_soak_widgets_and_memory_stay_flat(tmp_path: Path, app, monkeypatch) -> None:
    import shutil

    try:
        import psutil
    except ImportError:  # pragma: no cover
        psutil = None  # type: ignore[assignment]

    def quick_reject(self, *a, **k):
        self.show()
        end = time.perf_counter() + 0.03
        while time.perf_counter() < end:
            app.processEvents()
            time.sleep(0.002)
        self.reject()
        return int(QDialog.DialogCode.Rejected)

    monkeypatch.setattr(QDialog, "exec", quick_reject)
    monkeypatch.setattr(QMessageBox, "exec", lambda self, *a, **k: 0)
    boot = create_application(
        ["--safe"],
        paths=WorkspacePaths(tmp_path / "c", tmp_path / "d", tmp_path / "ca", tmp_path / "l"),
        run_com_probe=False,
    )
    win, ctl = boot.window, boot.controller
    try:
        win.resize(1366, 768)
        win.show()
        for _ in range(15):
            app.processEvents()
        ctl.create_project(ProjectSpec(name="SoakF17", location=str(tmp_path / "p"), language="python"))
        win._post_open_ui_sync(())
        src = ctl.projects.root / "src"
        src.mkdir(exist_ok=True)
        (src / "main.py").write_text("for i in range(25):\n    print('line', i)\n", encoding="utf-8")
        (src / "other.py").write_text("x = 1\n", encoding="utf-8")
        has_gcc = shutil.which("gcc") is not None
        if has_gcc:
            (src / "hello.c").write_text('#include <stdio.h>\nint main(void) { puts("hi"); return 0; }\n', encoding="utf-8")
        ctl.invalidate_runnable_files()

        ids = list(win.ribbon_chrome.pages.keys())

        def pump(sec: float) -> None:
            end = time.perf_counter() + sec
            while time.perf_counter() < end:
                app.processEvents()
                time.sleep(0.002)

        def run_and_wait(rel: str) -> None:
            ctl.open_file(rel, activate=True)
            pump(0.03)
            ctl.run_active()
            end = time.perf_counter() + 30.0
            while time.perf_counter() < end and ctl.execution.view_state().state is not RunState.FINISHED:
                pump(0.02)

        def one_cycle(cycle: int) -> None:
            ctl.open_file("src/main.py", activate=True)
            ed = win.workbench.editor
            ed.setFocus()
            ed.moveCursor(ed.textCursor().MoveOperation.End)
            for ch in f"# cycle {cycle}":
                QTest.keyClick(ed, ch)
                pump(0.005)
            QTest.keyClick(ed, Qt.Key.Key_Return)
            ctl.save_all()
            run_and_wait("src/main.py")
            if has_gcc and cycle % 5 == 0:
                run_and_wait("src/hello.c")
            for tid in ids:
                win.ribbon_chrome.select_tab(tid)
                pump(0.015)
            if cycle % 3 == 0:
                win._open_settings_dialog()
                pump(0.03)
                win._open_new_project_dialog()
            k2 = ctl.open_file("src/other.py", activate=True)
            pump(0.03)
            ctl.close_tab(k2)
            ctl.save_notes(f"## notes\n\ncycle {cycle}\n")

        def snapshot() -> tuple[int, int, float]:
            pump(0.1)
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            gc.collect()
            rss_mb = (psutil.Process().memory_info().rss / (1024 * 1024)) if psutil is not None else 0.0
            return len(app.allWidgets()), len(gc.get_objects()), rss_mb

        for c in range(1, 4):
            one_cycle(c)
        w0, o0, m0 = snapshot()

        et = QElapsedTimer()
        et.start()
        last = {"t": et.elapsed()}
        max_gap = {"ms": 0.0}

        def tick() -> None:
            now = et.elapsed()
            max_gap["ms"] = max(max_gap["ms"], float(now - last["t"]))
            last["t"] = now

        probe = QTimer()
        probe.timeout.connect(tick)
        probe.start(20)
        for c in range(4, 19):
            one_cycle(c)
        probe.stop()

        w1, o1, m1 = snapshot()
        print(
            f"\n[perf] f17_soak widgets={w0}->{w1} ({w1 - w0:+d}) "
            f"py_objs={o0}->{o1} ({o1 - o0:+d}) rss_mb={m0:.1f}->{m1:.1f} ({m1 - m0:+.1f}) "
            f"max_stall={max_gap['ms']:.1f}ms"
        )
        assert w1 - w0 <= 15, f"Widget count grew by {w1 - w0} over 15 soak cycles"
        assert o1 - o0 <= 600, f"Python objects grew by {o1 - o0} over 15 soak cycles"
        if psutil is not None:
            assert m1 - m0 <= 40.0, f"RSS memory grew by {m1 - m0:.1f} MB over 15 soak cycles"
        assert max_gap["ms"] <= 2000.0, f"Soak UI stall reached {max_gap['ms']:.1f} ms"
    finally:
        win._confirm_unsaved_before_close = lambda *a, **k: True
        win.close()
        boot.uninstall_crash_hook()
