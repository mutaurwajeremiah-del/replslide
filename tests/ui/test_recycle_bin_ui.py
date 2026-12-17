"""A15 (Build File 3.2.7): Delete in the Explorer used to unlink the file for good. Both
delete paths now go through the Recycle Bin with a ~10 s Undo that brings back the file
and any unsaved edits. A stand-in bin keeps the real Windows Recycle Bin out of tests."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from application.recycle_bin import UNDO_SECONDS, RecycleBin
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application


def _pump() -> None:
    for _ in range(3):
        QApplication.processEvents()


@pytest.fixture()
def app(tmp_path: Path):
    paths = WorkspacePaths(config_dir=tmp_path / "cfg", data_dir=tmp_path / "data",
                           cache_dir=tmp_path / "cache", log_dir=tmp_path / "logs")
    boot = create_application(["--safe"], paths=paths)
    win = boot.window
    win.show()
    win.home_view.btn_sample.click()
    _pump()
    bin_dir = tmp_path / "RecycleBin"
    bin_dir.mkdir()

    def stand_in(p: Path):
        dest = bin_dir / p.name
        shutil.move(str(p), str(dest))
        return str(dest)

    win._recycle_bin = RecycleBin(stand_in)
    toasts: list[tuple[str, dict]] = []
    win.toast.show_toast = lambda msg, *a, **k: toasts.append((msg, k))
    try:
        yield boot, win, toasts, bin_dir
    finally:
        win._confirm_unsaved_before_close = lambda: True
        win.close()
        boot.uninstall_crash_hook()


def _a_source_file(boot) -> str:
    root = Path(boot.controller.projects.root)
    return next(p.relative_to(root).as_posix() for p in sorted((root / "src").glob("*.c")))  # src: editable


def test_explorer_delete_goes_to_the_recycle_bin_with_undo(app) -> None:
    boot, win, toasts, bin_dir = app
    root = Path(boot.controller.projects.root)
    rel = _a_source_file(boot)
    before = (root / rel).read_bytes()
    boot.controller.open_file(rel, activate=True)
    boot.controller.replace_buffer_text(rel, "/* unsaved lecture edit */\n")
    _pump()

    win._delete_project_file(rel)
    _pump()
    assert not (root / rel).exists() and (bin_dir / Path(rel).name).read_bytes() == before
    assert rel not in boot.controller.tabs.order
    msg, kw = toasts[-1]
    assert "Recycle Bin" in msg and kw.get("duration_ms") == UNDO_SECONDS * 1000 and callable(kw.get("undo_callback"))

    kw["undo_callback"]()
    _pump()
    assert (root / rel).read_bytes() == before
    assert boot.controller.tabs.active == rel
    assert boot.controller.buffer_text(rel) == "/* unsaved lecture edit */\n", "unsaved edits come back too"


def test_when_windows_refuses_the_file_goes_to_the_project_trash(app) -> None:
    boot, win, toasts, _bin = app
    root = Path(boot.controller.projects.root)
    rel = _a_source_file(boot)
    win._recycle_bin = RecycleBin(lambda p: None)
    win._delete_project_file(rel)
    _pump()
    assert not (root / rel).exists()
    assert any(p.name == Path(rel).name for p in (root / ".pw" / "trash").rglob("*"))
    msg, kw = toasts[-1]
    assert ".pw/trash" in msg
    kw["undo_callback"]()
    assert (root / rel).is_file()
