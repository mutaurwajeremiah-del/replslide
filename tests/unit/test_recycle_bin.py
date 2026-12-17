"""A15 Safer Recycle Bin with Undo (Build File 3.2.7): deletes go to the Windows Recycle Bin,
or to the project's trash folder when Windows refuses; Undo puts the file back exactly."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from application.recycle_bin import PROJECT_TRASH, UNDO_SECONDS, RecycleBin, TrashError


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "src" / "main.c").write_bytes(b"int main(void){return 0;}\n")
    return root


def _os_bin(tmp_path: Path):
    """A stand-in Recycle Bin: moves the file into a folder and says where."""
    bin_dir = tmp_path / "RecycleBin"
    bin_dir.mkdir(exist_ok=True)

    def move(p: Path):
        dest = bin_dir / p.name
        shutil.move(str(p), str(dest))
        return str(dest)

    return move


def test_undo_window_is_about_ten_seconds() -> None:
    assert 8 <= UNDO_SECONDS <= 12


def test_delete_goes_to_the_recycle_bin_and_undo_brings_it_back(tmp_path: Path) -> None:
    root = _project(tmp_path)
    rb = RecycleBin(_os_bin(tmp_path), now=lambda: "20261217-140500")
    item = rb.move(root, "src/main.c")
    assert not (root / "src" / "main.c").exists() and item.in_os_bin
    assert rb.undo(item) == root / "src" / "main.c"
    assert (root / "src" / "main.c").read_bytes() == b"int main(void){return 0;}\n"


def test_when_windows_refuses_the_file_goes_to_the_project_trash(tmp_path: Path) -> None:
    root = _project(tmp_path)
    rb = RecycleBin(lambda p: None, now=lambda: "20261217-140500")
    item = rb.move(root, "src/main.c")
    assert not item.in_os_bin
    assert item.where == root / PROJECT_TRASH / "20261217-140500" / "src" / "main.c" and item.where.is_file()
    rb.undo(item)
    assert (root / "src" / "main.c").is_file() and not item.where.exists()


def test_bin_that_moves_without_saying_where_still_allows_undo(tmp_path: Path) -> None:
    root = _project(tmp_path)

    def silent(p: Path):
        p.unlink()
        return ""  # moved, place unknown (QFile.moveToTrash can do this)

    rb = RecycleBin(silent, now=lambda: "t")
    item = rb.move(root, "src/main.c")
    rb.undo(item)  # from the copy kept in memory
    assert (root / "src" / "main.c").read_bytes() == b"int main(void){return 0;}\n"


def test_undo_never_overwrites_a_new_file_with_the_same_name(tmp_path: Path) -> None:
    root = _project(tmp_path)
    rb = RecycleBin(_os_bin(tmp_path), now=lambda: "t")
    item = rb.move(root, "src/main.c")
    (root / "src" / "main.c").write_text("new work", encoding="utf-8")
    with pytest.raises(TrashError):
        rb.undo(item)
    assert (root / "src" / "main.c").read_text(encoding="utf-8") == "new work"


def test_paths_outside_the_project_are_refused(tmp_path: Path) -> None:
    root = _project(tmp_path)
    (tmp_path / "outside.txt").write_text("x", encoding="utf-8")
    rb = RecycleBin(_os_bin(tmp_path), now=lambda: "t")
    with pytest.raises(TrashError):
        rb.move(root, "../outside.txt")
    with pytest.raises(TrashError):
        rb.move(root, "src/missing.c")
    assert (tmp_path / "outside.txt").exists()
