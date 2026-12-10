"""Bad cases a teacher can hit, each ending in plain words and a usable app.

Found in the v1.1.1 hardening sweep (2026-12-10): each of these used to fail silently, show a raw
tool message, freeze the window, or lose work.
"""
from __future__ import annotations

import json
import os
import stat
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from application.workspace_controller import WorkspacePaths
from contracts.enums import StreamTag
from contracts.errors import ValidationError
from contracts.view_states import OutputLine, RunViewState
from domain.complexity_estimate import estimate_file
from infrastructure.execution.diagnostics_parsers import summarise_build_failure
from ui.widgets.console_view import ConsoleView


@pytest.fixture()
def win(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from bootstrap import create_application

    seen: list[str] = []

    def note(kind, ret):
        def f(*a, **_k):
            strs = [x for x in a if isinstance(x, str)]
            seen.append(f"{kind}: {' | '.join(strs[:2])}")
            return ret
        return staticmethod(f)

    monkeypatch.setattr(QDialog, "exec", lambda self, *a, **k: 0)
    monkeypatch.setattr(QMessageBox, "exec", lambda self, *a, **k: 0)
    for name in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, name, note(name, QMessageBox.StandardButton.Ok))
    monkeypatch.setattr(QMessageBox, "question", note("question", QMessageBox.StandardButton.SaveAll))
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "settings.json").write_text(
        json.dumps({"values": {"presentation.backend_order": "outline_only"}, "version": 1}), encoding="utf-8"
    )
    paths = WorkspacePaths(config_dir=cfg, data_dir=tmp_path / "data", cache_dir=tmp_path / "cache",
                           log_dir=tmp_path / "logs")
    boot = create_application([], paths=paths)
    w = boot.window
    real_toast = w.toast.show_toast
    monkeypatch.setattr(w.toast, "show_toast", lambda m, *a, **k: (seen.append(f"toast: {m}"), real_toast(m, *a, **k))[1])
    w.show()
    QApplication.processEvents()
    w.home_view.btn_sample.click()
    QApplication.processEvents()
    w._seen = seen
    try:
        yield w
    finally:
        root = w.controller.projects.root
        if root is not None:
            for p in root.rglob("*"):
                if p.is_file():
                    os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
        w.controller.presentation.end_show()
        w.close()
        boot.uninstall_crash_hook()


def test_saving_a_read_only_file_says_why_and_keeps_the_edits(win) -> None:
    root = win.controller.projects.root
    target = root / "src" / "main.c"
    os.chmod(target, stat.S_IREAD)
    win.controller.update_buffer("src/main.c", win.controller.buffer_text("src/main.c") + "\n// edit\n")
    win._seen.clear()
    win.execute_command("file.save")
    assert any(s.startswith("warning: Couldn't Save") and "read-only" in s for s in win._seen), win._seen
    assert win.controller.tabs.is_dirty("src/main.c")
    assert "// edit" in win.controller.buffer_text("src/main.c")


def test_close_with_save_all_does_not_close_when_the_save_fails(win) -> None:
    """Choosing Save All, then failing to save, used to close anyway and throw the edits away."""
    root = win.controller.projects.root
    os.chmod(root / "src" / "main.c", stat.S_IREAD)
    win.controller.update_buffer("src/main.c", win.controller.buffer_text("src/main.c") + "\n// keep me\n")
    assert win._confirm_unsaved_before_close() is False
    assert any("Couldn't Save" in s for s in win._seen), win._seen


def test_a_binary_file_is_refused_in_plain_words(win) -> None:
    root = win.controller.projects.root
    (root / "src" / "photo.c").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + bytes(range(256)) * 8)
    with pytest.raises(ValidationError, match="isn't a text file"):
        win.controller.open_file("src/photo.c")


def test_a_file_saved_in_windows_1252_keeps_its_accents(win) -> None:
    """errors='replace' turned é into U+FFFD, and the next save made the damage permanent."""
    root = win.controller.projects.root
    (root / "src" / "notes.py").write_bytes("# café, señor, naïve\nprint('olé')\n".encode("cp1252"))
    key = win.controller.open_file("src/notes.py")
    text = win.controller.buffer_text(key)
    assert "café" in text and "olé" in text and "\ufffd" not in text


def test_a_damaged_project_file_opens_from_its_backup_and_says_so(win) -> None:
    root = win.controller.projects.root
    win.execute_command("file.close_project")
    QApplication.processEvents()
    assert (root / "project.pw.json.bak").is_file()
    (root / "project.pw.json").write_text("{ this is not json", encoding="utf-8")
    win._seen.clear()
    win._open_project_folder(root)
    QApplication.processEvents()
    assert win.controller.projects.root is not None
    assert any("was damaged" in s and "backup" in s for s in win._seen), win._seen


def test_a_fake_image_is_refused(win, tmp_path: Path) -> None:
    fake = tmp_path / "diagram.png"
    fake.write_bytes(os.urandom(3000).replace(b"\x00", b"\x01"))
    with pytest.raises(ValidationError, match="isn't a picture"):
        win.controller.import_image(fake)
    real = tmp_path / "real.png"
    real.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    assert win.controller.import_image(real).is_file()


def test_a_huge_source_file_opens_without_freezing(win) -> None:
    root = win.controller.projects.root
    big = root / "src" / "big.py"
    big.write_text(("x = [" + ",".join(str(i) for i in range(200)) + "]\n") * 3000, encoding="utf-8")  # ~2 MB
    t0 = time.perf_counter()
    win.controller.open_file("src/big.py")
    QApplication.processEvents()
    assert (time.perf_counter() - t0) < 5.0  # was minutes: a full parse on the UI thread


def test_complexity_estimate_skips_huge_sources_quickly() -> None:
    src = ("x = [" + ",".join(str(i) for i in range(200)) + "]\n") * 2000
    t0 = time.perf_counter()
    assert estimate_file("big.py", src) is None
    assert time.perf_counter() - t0 < 0.1


def test_an_empty_c_file_explains_the_missing_main() -> None:
    log = ("C:/mingw/bin/ld.exe: C:/mingw/lib/libmingw32.a(lib64_libmingw32_a-crtexewin.o):crtexewin.c:"
           "(.text+0x130): undefined reference to `WinMain'\ncollect2.exe: error: ld returned 1 exit status")
    headline, diags = summarise_build_failure(log, "gcc")
    assert headline.startswith("No main() function")
    assert len(diags) == 1


def test_build_failure_summary_names_the_first_error() -> None:
    from contracts.enums import InputPolicy
    from contracts.testing import FakeClock
    from contracts.view_states import ToolchainInfo
    from infrastructure.execution.run_plan import RunPlan
    from infrastructure.execution.run_state import RunStateMachine

    plan = RunPlan(executable="gcc", args=(), cwd=".", env_overrides={}, stdin_policy=InputPolicy.NONE,
                   timeout_s=30.0, label="compile")
    machine = RunStateMachine(FakeClock())
    machine.begin_compile("run-1", plan, ToolchainInfo())
    assert machine.compile_finished(1, error_count=1, headline="main.c:4: expected ';' before 'return'") is False
    assert machine.summary().message == "Compilation failed. 1 error: main.c:4: expected ';' before 'return'"

    machine = RunStateMachine(FakeClock())
    machine.begin_compile("run-2", plan, ToolchainInfo())
    machine.compile_finished(1, error_count=0)
    assert machine.summary().message == "Compilation failed."  # not "0 errors"


def test_console_keeps_blank_lines_the_program_prints(app) -> None:
    view = ConsoleView()
    lines = ["Title", "", "row 1", "", "", "row 2"]
    view.apply_run_state(RunViewState(output_stream=tuple(
        OutputLine(i + 1, StreamTag.STDOUT, t) for i, t in enumerate(lines))))
    view._flush_output()
    assert view.output.toPlainText() == "Title\n\nrow 1\n\n\nrow 2"


def test_console_prompt_is_replaced_by_the_answered_line(app) -> None:
    view = ConsoleView()
    view.apply_run_state(RunViewState(output_stream=(OutputLine(1, StreamTag.STDOUT, "a"),), pending_text="Enter n: "))
    view._flush_output()
    assert view.output.toPlainText() == "a\nEnter n: "
    view.apply_run_state(RunViewState(output_stream=(OutputLine(2, StreamTag.STDOUT, "Enter n: 5"),
                                                     OutputLine(3, StreamTag.STDERR, "oops")), pending_text="> "))
    view._flush_output()
    assert view.output.toPlainText() == "a\nEnter n: 5\noops\n> "
    view.apply_run_state(RunViewState(output_stream=(OutputLine(4, StreamTag.STDOUT, "> done"),)))
    view._flush_output()
    assert view.output.toPlainText() == "a\nEnter n: 5\noops\n> done"


def test_console_draws_a_burst_of_output_quickly(app) -> None:
    """A fast printer froze the window for seconds: every line was laid out on its own."""
    view = ConsoleView()
    view.resize(800, 300)
    view.show()
    lines = tuple(OutputLine(i + 1, StreamTag.STDOUT, f"line {i} " + "x" * 40) for i in range(5000))
    view.apply_run_state(RunViewState(output_stream=lines))
    t0 = time.perf_counter()
    view._flush_output()
    QApplication.processEvents()
    assert time.perf_counter() - t0 < 1.0  # was ~2.5 s for 5000 lines
    assert view.output.blockCount() == 5000
    view.close()



def test_show_closed_outside_replslide_says_how_to_carry_on(win) -> None:
    """Esc pressed in PowerPoint, or PowerPoint crashing, used to end the show with no word."""
    import dataclasses

    from contracts.enums import SessionState

    w, seen = win, win._seen
    base = w.controller.presentation.view_state()
    w._on_presentation_state(dataclasses.replace(base, session_state=SessionState.RUNNING, slide_index=3))
    w._on_presentation_state(dataclasses.replace(base, session_state=SessionState.READY, slide_index=3,
                                                 ended_outside_on_slide=3))
    assert any("closed outside ReplSlide" in s and "Shift+F5" in s and "slide 3" in s for s in seen), seen
    seen.clear()
    w._on_presentation_state(dataclasses.replace(base, session_state=SessionState.RUNNING))
    w._on_presentation_state(dataclasses.replace(base, session_state=SessionState.READY))  # ended in ReplSlide
    assert not any("closed outside" in s for s in seen)
