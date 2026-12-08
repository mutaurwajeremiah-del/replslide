from __future__ import annotations

import os
import stat
import zipfile
from pathlib import Path

import pytest

from contracts.errors import ValidationError
from core import pathsafe


def test_validate_name_valid_and_invalid() -> None:
    """validate_name strips valid names and rejects illegal, reserved, trailing-dot, and long names."""
    assert pathsafe.validate_name("  lesson_01.c  ") == "lesson_01.c"

    for bad in ("", "   ", "bad:name", "a/b", "a\\b", "bad\x01char", "trailing.", "con", "CON.txt", "Com1.c", "x" * 101):
        with pytest.raises(ValidationError) as exc_info:
            pathsafe.validate_name(bad)
        assert exc_info.value.info.code == "NAME_INVALID"


def test_is_reserved_name() -> None:
    """is_reserved_name catches Windows device names regardless of case or extension."""
    assert pathsafe.is_reserved_name("con")
    assert pathsafe.is_reserved_name("CON.txt")
    assert pathsafe.is_reserved_name("Com1.c")
    assert pathsafe.is_reserved_name("lpt9.md")
    assert not pathsafe.is_reserved_name("console.c")


def test_resolve_inside_ok_and_escapes(tmp_path: Path) -> None:
    """resolve_inside allows nested non-existent paths and blocks traversal, absolutes, and drives."""
    root = tmp_path / "proj"
    root.mkdir()

    ok = pathsafe.resolve_inside(root, "src/new_dir/main.c")
    assert ok == root.resolve() / "src" / "new_dir" / "main.c"
    assert pathsafe.to_project_relative(root, ok) == "src/new_dir/main.c"

    for bad in ("../outside.txt", "a/../../outside.txt", "/etc/passwd", "C:\\Windows\\win.ini", "src/CON.txt"):
        with pytest.raises(ValidationError) as exc_info:
            pathsafe.resolve_inside(root, bad)
        assert exc_info.value.info.code == "PATH_ESCAPES_ROOT"


def test_resolve_inside_blocks_symlink_escape(tmp_path: Path) -> None:
    """resolve_inside rejects a symlink pointing outside the root."""
    root = tmp_path / "proj"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    link = root / "escape_link"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except OSError:
        pytest.skip("Symlink creation requires elevated privileges on this platform.")

    with pytest.raises(ValidationError) as exc_info:
        pathsafe.resolve_inside(root, "escape_link/secret.txt")
    assert exc_info.value.info.code == "PATH_ESCAPES_ROOT"


def test_same_path_case_and_slash_insensitive() -> None:
    """same_path ignores slash direction and case differences."""
    assert pathsafe.same_path("C:\\Users\\Alice\\Deck.pptx", "c:/users/alice/deck.pptx")
    assert pathsafe.same_path("a/b/../c/file.txt", "A\\C\\FILE.TXT")
    assert not pathsafe.same_path("a/b.txt", "a/c.txt")


def test_detect_cloud_sync_env_and_segments() -> None:
    """detect_cloud_sync detects OneDrive via env mapping and cloud providers via path segments."""
    env = {"OneDrive": "C:\\Users\\Teacher\\SyncedWork"}
    assert pathsafe.detect_cloud_sync(Path("c:/users/teacher/syncedwork/course"), env=env) == "OneDrive"
    assert pathsafe.detect_cloud_sync(Path("/Users/t/Dropbox/course"), env={}) == "Dropbox"
    assert pathsafe.detect_cloud_sync(Path("/Users/t/Google Drive/course"), env={}) == "Google Drive"
    assert pathsafe.detect_cloud_sync(Path("/Users/t/Projects/course"), env={}) is None


def test_check_archive_member_and_safe_extract_zip(tmp_path: Path) -> None:
    """safe_extract_zip blocks zip-slip, symlinks, and size breaches, and extracts valid archives."""
    for bad in ("", "../evil.txt", "a/../../evil.txt", "/abs.txt", "\\abs.txt", "C:\\abs.txt"):
        with pytest.raises(ValidationError) as exc_info:
            pathsafe.check_archive_member(bad)
        assert exc_info.value.info.code == "ARCHIVE_UNSAFE_PATH"

    slip_zip = tmp_path / "slip.zip"
    with zipfile.ZipFile(slip_zip, "w") as zf:
        zf.writestr("../escape.txt", b"nope")
    with zipfile.ZipFile(slip_zip, "r") as zf, pytest.raises(ValidationError):
        pathsafe.safe_extract_zip(zf, tmp_path / "out_slip")

    symlink_zip = tmp_path / "sym.zip"
    with zipfile.ZipFile(symlink_zip, "w") as zf:
        info = zipfile.ZipInfo("link.txt")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "/etc/passwd")
    with zipfile.ZipFile(symlink_zip, "r") as zf, pytest.raises(ValidationError):
        pathsafe.safe_extract_zip(zf, tmp_path / "out_sym")

    big_zip = tmp_path / "big.zip"
    with zipfile.ZipFile(big_zip, "w") as zf:
        zf.writestr("a.bin", b"x" * 100)
    with zipfile.ZipFile(big_zip, "r") as zf, pytest.raises(ValidationError):
        pathsafe.safe_extract_zip(zf, tmp_path / "out_big", max_entry_bytes=50)

    good_zip = tmp_path / "good.zip"
    with zipfile.ZipFile(good_zip, "w") as zf:
        zf.writestr("dir/hello.txt", b"hello")
    dest = tmp_path / "out_good"
    with zipfile.ZipFile(good_zip, "r") as zf:
        written = pathsafe.safe_extract_zip(zf, dest)

    assert len(written) == 1
    assert written[0] == dest.resolve() / "dir" / "hello.txt"
    assert written[0].read_bytes() == b"hello"
