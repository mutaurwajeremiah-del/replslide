from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Union

import pytest

from contracts.errors import FileCorruptionError, PersistenceError, ValidationError
from core import atomicio


def test_atomic_write_creates_and_overwrites_without_temp_files(tmp_path: Path) -> None:
    """atomic_write_text creates and overwrites content cleanly with no leftover temp files."""
    target = tmp_path / "notes.txt"
    atomicio.atomic_write_text(target, "first\nline", newline="\r\n", sleep=lambda _: None)
    assert target.read_bytes() == b"first\r\nline"

    atomicio.atomic_write_bytes(target, b"second", sleep=lambda _: None)
    assert target.read_bytes() == b"second"
    assert [p.name for p in tmp_path.iterdir()] == ["notes.txt"]


def test_atomic_write_retries_and_succeeds_on_third_attempt(tmp_path: Path) -> None:
    """atomic_write_bytes retries transient PermissionError and succeeds on the 3rd attempt."""
    target = tmp_path / "data.bin"
    attempts = 0
    sleeps: list[float] = []

    def flaky_replace(src: Union[str, Path], dst: Union[str, Path]) -> None:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise PermissionError("file in use")
        os.replace(src, dst)

    atomicio.atomic_write_bytes(
        target,
        b"payload",
        retries=4,
        backoff_s=0.1,
        sleep=sleeps.append,
        replace=flaky_replace,
    )

    assert attempts == 3
    assert sleeps == [0.1, 0.2]
    assert target.read_bytes() == b"payload"
    assert [p.name for p in tmp_path.iterdir()] == ["data.bin"]


def test_atomic_write_all_retries_fail_keeps_temp(tmp_path: Path) -> None:
    """Exhausting retries raises PersistenceError and preserves the temp file for recovery."""
    target = tmp_path / "locked.bin"
    sleeps: list[float] = []

    def always_locked(src: Union[str, Path], dst: Union[str, Path]) -> None:
        raise PermissionError("locked")

    with pytest.raises(PersistenceError) as exc_info:
        atomicio.atomic_write_bytes(
            target,
            b"important",
            retries=2,
            backoff_s=0.05,
            sleep=sleeps.append,
            replace=always_locked,
        )

    assert exc_info.value.info.code == "ATOMIC_REPLACE_FAILED"
    assert sleeps == [0.05, 0.1]
    assert exc_info.value.info.detail is not None
    kept_temp = Path(exc_info.value.info.detail)
    assert kept_temp.exists()
    assert kept_temp.read_bytes() == b"important"


def test_read_limits_missing_and_bad_encoding(tmp_path: Path) -> None:
    """read_*_limited enforces size limits, missing files, and UTF-8 decoding."""
    missing = tmp_path / "missing.txt"
    with pytest.raises(PersistenceError) as exc_missing:
        atomicio.read_bytes_limited(missing, max_bytes=16)
    assert exc_missing.value.info.code == "FILE_MISSING"

    large = tmp_path / "large.bin"
    large.write_bytes(b"0123456789")
    with pytest.raises(ValidationError) as exc_large:
        atomicio.read_bytes_limited(large, max_bytes=5)
    assert exc_large.value.info.code == "FILE_TOO_LARGE"

    bad_utf8 = tmp_path / "bad.txt"
    bad_utf8.write_bytes(b"\xff\xfe\xfd")
    with pytest.raises(FileCorruptionError) as exc_enc:
        atomicio.read_text_limited(bad_utf8, max_bytes=16)
    assert exc_enc.value.info.code == "BAD_ENCODING"

    good = tmp_path / "good.txt"
    good.write_text("hello", encoding="utf-8")
    assert atomicio.read_text_limited(good, max_bytes=16) == "hello"


def test_sha256_file(tmp_path: Path) -> None:
    """sha256_file returns the expected lower-case hex digest."""
    sample = tmp_path / "sample.bin"
    payload = b"presentation workspace"
    sample.write_bytes(payload)

    expected = hashlib.sha256(payload).hexdigest()
    assert atomicio.sha256_file(sample, chunk=4) == expected
