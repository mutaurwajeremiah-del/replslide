"""v1.1.1 hardening: closing a project and opening it again must never crash the app.

Before the fix, CodeEditor's change handler ran while QPlainTextEdit.setPlainText was tearing the
old document down; that corrupted memory and the app died (access violation or heap corruption)
within one to seven Close Project / open cycles, on the real Windows display as well as offscreen.
A native crash would take pytest down with it, so the cycles run in a child process.
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_CHILD = textwrap.dedent(
    r"""
    import json, os, sys, faulthandler
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    faulthandler.enable()
    sys.path.insert(0, sys.argv[1])
    from pathlib import Path
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
    QDialog.exec = lambda self, *a, **k: 0
    # Toggle Comment leaves main.c unsaved: answer the close prompt with Discard.
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Discard)
    from application.workspace_controller import WorkspacePaths
    from bootstrap import create_application
    base = Path(sys.argv[2])
    (base / "cfg").mkdir(parents=True)
    (base / "cfg" / "settings.json").write_text(json.dumps(
        {"values": {"presentation.backend_order": "outline_only"}, "version": 1}), encoding="utf-8")
    boot = create_application([], paths=WorkspacePaths(config_dir=base / "cfg", data_dir=base / "data",
                                                        cache_dir=base / "cache", log_dir=base / "logs"))
    w = boot.window
    w.show()
    QApplication.processEvents()
    for i in range(int(sys.argv[3])):
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        assert "sort_array" in w.workbench.editor.toPlainText()
        for cmd in ("bench.mode_notes", "bench.mode_code", "edit.toggle_comment", "tabs.next"):
            w.execute_command(cmd)
            QApplication.processEvents()
        w.execute_command("file.close_project")
        QApplication.processEvents()
        print("cycle", i, flush=True)
    print("ALL CYCLES DONE", flush=True)
    sys.stdout.flush()
    os._exit(0)
    """
)


def test_close_and_reopen_project_twelve_times_without_crashing(tmp_path: Path) -> None:
    script = tmp_path / "reopen_child.py"
    script.write_text(_CHILD, encoding="utf-8")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    proc = subprocess.run(
        [sys.executable, str(script), str(ROOT), str(tmp_path / "ws"), "12"],
        capture_output=True, text=True, timeout=300, env=env, cwd=str(tmp_path),
    )
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0 and "ALL CYCLES DONE" in proc.stdout, (
        f"exit code {proc.returncode} after {proc.stdout.count('cycle ')} cycles:\n{out[-3000:]}"
    )


def test_loading_a_file_still_updates_the_caret_and_highlights(tmp_path: Path) -> None:
    """The guard must not lose the refresh: after setPlainText the change handler runs once."""
    from PySide6.QtWidgets import QApplication

    from domain.language_profile import C_PROFILE
    from ui.widgets.code_editor import CodeEditor

    _app = QApplication.instance() or QApplication([])
    ed = CodeEditor(C_PROFILE)
    moved: list[tuple[int, int]] = []
    revisions: list[int] = []
    ed.caret_moved.connect(lambda line, col: moved.append((line, col)))
    ed.revision_changed.connect(revisions.append)
    ed.setPlainText("int main(void) {\n    return 0;\n}\n")
    assert moved and moved[-1] == (1, 1)
    assert revisions, "revision_changed must fire once the new text is in"
    assert ed.extraSelections(), "current-line highlight must be set after a load"
    ed.setPlainText("")
    assert ed.toPlainText() == ""
