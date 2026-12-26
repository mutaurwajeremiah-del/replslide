"""v2.4.2 hard-press fixes, UI halves (hunter B, HPB2-001 / HPB2-006 / HPB2-007).

Each of these raised out of a Qt slot before: the teacher saw the "Unexpected Error" box.
Calling the slot directly here makes that exception fail the test."""
from __future__ import annotations

import os
import stat
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application


def _pump() -> None:
    for _ in range(3):
        QApplication.processEvents()


@pytest.fixture()
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    warned: list[tuple[str, str]] = []
    for name in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, name,
                            staticmethod(lambda _p, title, text, *a, **k: (warned.append((title, text)),
                                                                           QMessageBox.StandardButton.Ok)[1]))
    paths = WorkspacePaths(config_dir=tmp_path / "cfg", data_dir=tmp_path / "data",
                           cache_dir=tmp_path / "cache", log_dir=tmp_path / "logs")
    boot = create_application(["--safe"], paths=paths)
    win = boot.window
    win.show()
    win.home_view.btn_sample.click()
    _pump()
    toasts: list[str] = []
    win.toast.show_toast = lambda msg, *a, **k: toasts.append(msg)
    try:
        yield boot, win, toasts, warned
    finally:
        win._confirm_unsaved_before_close = lambda: True
        win.close()
        boot.uninstall_crash_hook()


def test_delete_with_a_blocked_project_trash_says_why_and_keeps_the_file(app) -> None:
    from application.recycle_bin import RecycleBin

    boot, win, toasts, _w = app
    root = Path(boot.controller.projects.root)
    rel = next(p.relative_to(root).as_posix() for p in sorted((root / "src").glob("*.c")))
    win._recycle_bin = RecycleBin(lambda _p: None)  # Windows refuses
    trash = root / ".pw" / "trash"
    if trash.is_dir():
        import shutil
        shutil.rmtree(trash)
    trash.write_text("not a dir", encoding="utf-8")

    assert win._trash_with_undo(rel) is False  # raised FileExistsError before v2.4.2
    assert (root / rel).is_file()
    assert toasts and Path(rel).name in toasts[-1]


def test_shortcut_import_of_a_non_utf8_file_warns(app, tmp_path: Path, monkeypatch) -> None:
    from ui.dialogs.shortcut_editor_dialog import ShortcutEditorDialog

    boot, win, _t, warned = app
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"\xff\xfe\x00bad")
    dlg = ShortcutEditorDialog(boot.controller.settings, on_saved=lambda: None, parent=win)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(bad), "")))
    try:
        dlg._on_import_clicked()  # raised UnicodeDecodeError before v2.4.2
    finally:
        dlg.deleteLater()
    assert warned and warned[-1][0] == "Import shortcuts"


def test_shortcut_export_to_a_read_only_file_warns_and_leaves_it(app, tmp_path: Path, monkeypatch) -> None:
    from ui.dialogs.shortcut_editor_dialog import ShortcutEditorDialog

    boot, win, _t, warned = app
    ro = tmp_path / "ro.json"
    ro.write_text("{}", encoding="utf-8")
    os.chmod(ro, stat.S_IREAD)
    dlg = ShortcutEditorDialog(boot.controller.settings, on_saved=lambda: None, parent=win)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(ro), "")))
    try:
        dlg._on_export_clicked()  # raised PermissionError before v2.4.2
    finally:
        os.chmod(ro, stat.S_IWRITE | stat.S_IREAD)
        dlg.deleteLater()
    assert warned and warned[-1][0] == "Export shortcuts"
    assert ro.read_text(encoding="utf-8") == "{}"


def test_opening_a_damaged_sample_project_warns(app) -> None:
    boot, win, _t, warned = app
    root = Path(boot.controller.projects.root)
    boot.controller.close_project()
    (root / "project.pw.json").write_text("{corrupt", encoding="utf-8")
    for p in root.rglob("*.bak"):
        p.unlink()

    win._open_sample_project()  # raised FileCorruptionError before v2.4.2
    _pump()
    assert warned and warned[-1][0] == "This project can't be opened"
