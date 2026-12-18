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


class _QtBin:
    """Stands in for QFile, as PySide6 6.9.2 really behaves: the static moveToTrash(name)
    returns a plain bool, though its docstring promises (bool, str) (HP2-005)."""

    def __init__(self, bin_dir: Path, result) -> None:
        self.bin_dir, self.result = bin_dir, result

    def moveToTrash(self, name: str):  # noqa: N802
        if self.result is True or (isinstance(self.result, tuple) and self.result[0]):
            shutil.move(name, str(self.bin_dir / Path(name).name))
        return self.result


def test_os_trash_accepts_both_shapes_qt_returns(tmp_path: Path, monkeypatch) -> None:
    import ui.main_window as mw

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for result, expected in ((True, ""), (False, None), ((True, "C:/$Recycle.Bin/x"), "C:/$Recycle.Bin/x"),
                             ((False, ""), None)):
        f = tmp_path / "f.txt"
        f.write_text("x", encoding="utf-8")
        monkeypatch.setattr(mw, "QFile", _QtBin(bin_dir, result))
        assert mw.MainWindow._os_trash(f) == expected
        f.unlink(missing_ok=True)
        for p in bin_dir.iterdir():
            p.unlink()


def test_real_delete_path_with_qt_returning_a_bool_offers_undo(app, monkeypatch) -> None:
    import ui.main_window as mw

    boot, win, toasts, bin_dir = app
    win._recycle_bin = None  # the shipped wiring: RecycleBin(MainWindow._os_trash)
    monkeypatch.setattr(mw, "QFile", _QtBin(bin_dir, True))
    root = Path(boot.controller.projects.root)
    rel = _a_source_file(boot)
    before = (root / rel).read_bytes()

    win._delete_project_file(rel)
    _pump()
    assert not (root / rel).exists() and (bin_dir / Path(rel).name).read_bytes() == before
    assert not (root / ".pw" / "trash").exists()
    msg, kw = toasts[-1]
    assert "Recycle Bin" in msg and callable(kw.get("undo_callback"))
