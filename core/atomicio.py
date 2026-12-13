from __future__ import annotations

import errno
import hashlib
import os
import secrets
import time
from pathlib import Path
from typing import Any, Callable, Optional, Union

from contracts.errors import FileCorruptionError, PersistenceError, ValidationError

_RETRYABLE_ERRNOS: frozenset[int] = frozenset({errno.EACCES, errno.EPERM, errno.EBUSY})
_RETRYABLE_WINERRORS: frozenset[int] = frozenset({5, 32, 33})


def _is_retryable_replace_error(exc: OSError) -> bool:
    if isinstance(exc, PermissionError):
        return True
    if exc.errno in _RETRYABLE_ERRNOS:
        return True
    winerror = getattr(exc, "winerror", None)
    return winerror in _RETRYABLE_WINERRORS


def replace_with_retry(
    src: Union[str, Path],
    dst: Union[str, Path],
    *,
    retries: int = 6,
    backoff_s: float = 0.05,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """os.replace that waits out short-lived locks (OneDrive sync, antivirus scans).

    Renaming a folder of freshly written files inside a OneDrive or Defender-scanned
    location fails with "Access is denied" for a few hundred milliseconds."""
    for attempt in range(retries + 1):
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            if attempt < retries and _is_retryable_replace_error(exc):
                sleep(backoff_s * (2 ** attempt))
                continue
            raise


def atomic_write_bytes(
    path: Path,
    data: bytes,
    *,
    retries: int = 3,
    backoff_s: float = 0.02,
    sleep: Callable[[float], None] = time.sleep,
    replace: Callable[[Union[str, Path], Union[str, Path]], None] = os.replace,
    fsync: bool = True,
) -> None:
    """Atomically write bytes to path via a sibling temporary file with retry on lock errors.

    Saves run on the window's thread, so the retry wait is kept short (0.02+0.04+0.08 s at
    most): a file another program keeps open fails fast with a plain "try again" message
    instead of freezing the window for seconds (HP-021)."""
    tmp_path = path.parent / f".{path.name}.{secrets.token_hex(6)}.tmp"
    try:
        with open(tmp_path, "xb") as handle:
            handle.write(data)
            handle.flush()
            if fsync:
                os.fsync(handle.fileno())
    except OSError as exc:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise PersistenceError(
            "WRITE_FAILED",
            f"Could not write '{path.name}'.",
            "retry",
            detail=str(exc),
            cause=exc,
        ) from exc

    last_exc: Optional[OSError] = None
    for attempt in range(retries + 1):
        try:
            replace(tmp_path, path)
            return
        except OSError as exc:
            last_exc = exc
            if attempt < retries and _is_retryable_replace_error(exc):
                sleep(backoff_s * (2 ** attempt))
                continue
            break

    # Keep the temp file on replace failure so the caller or user can recover the written bytes.
    raise PersistenceError(
        "ATOMIC_REPLACE_FAILED",
        f"Couldn't save {path.name}: the file is read-only, or another program (OneDrive, an "
        "antivirus scan, an editor) has it open. Try again in a moment.",
        "retry",
        detail=str(tmp_path),
        cause=last_exc,
    ) from last_exc


def atomic_write_text(
    path: Path,
    text: str,
    *,
    encoding: str = "utf-8",
    newline: Optional[str] = None,
    **kw: Any,
) -> None:
    """Atomically write text to path, optionally normalizing line endings."""
    payload = text
    if newline is not None:
        payload = payload.replace("\r\n", "\n").replace("\r", "\n").replace("\n", newline)
    atomic_write_bytes(path, payload.encode(encoding), **kw)


def read_bytes_limited(path: Path, *, max_bytes: int) -> bytes:
    """Read raw bytes from path after verifying the file size does not exceed max_bytes."""
    try:
        size = path.stat().st_size
    except FileNotFoundError as exc:
        raise PersistenceError(
            "FILE_MISSING",
            f"The file '{path.name}' could not be found.",
            "choose_another_file",
            cause=exc,
        ) from exc
    except OSError as exc:
        raise PersistenceError(
            "READ_FAILED",
            f"Could not inspect '{path.name}'.",
            "retry",
            detail=str(exc),
            cause=exc,
        ) from exc

    if size > max_bytes:
        raise ValidationError(
            "FILE_TOO_LARGE",
            f"The file '{path.name}' exceeds the maximum allowed size of {max_bytes} bytes.",
        )

    try:
        with open(path, "rb") as handle:
            data = handle.read(max_bytes + 1)
    except FileNotFoundError as exc:
        raise PersistenceError(
            "FILE_MISSING",
            f"The file '{path.name}' could not be found.",
            "choose_another_file",
            cause=exc,
        ) from exc
    except OSError as exc:
        raise PersistenceError(
            "READ_FAILED",
            f"Could not read '{path.name}'.",
            "retry",
            detail=str(exc),
            cause=exc,
        ) from exc

    if len(data) > max_bytes:
        raise ValidationError(
            "FILE_TOO_LARGE",
            f"The file '{path.name}' exceeds the maximum allowed size of {max_bytes} bytes.",
        )
    return data


def read_text_limited(path: Path, *, max_bytes: int, encoding: str = "utf-8") -> str:
    """Read and decode text from path within max_bytes."""
    raw = read_bytes_limited(path, max_bytes=max_bytes)
    try:
        return raw.decode(encoding)
    except UnicodeDecodeError as exc:
        raise FileCorruptionError(
            "BAD_ENCODING",
            f"The file '{path.name}' could not be decoded as {encoding} text.",
            "choose_another_file",
            detail=str(exc),
            cause=exc,
        ) from exc


def sha256_file(path: Path, *, chunk: int = 1 << 20) -> str:
    """Return the lower-case hex SHA-256 digest of a file."""
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            while True:
                block = handle.read(chunk)
                if not block:
                    break
                digest.update(block)
    except FileNotFoundError as exc:
        raise PersistenceError(
            "FILE_MISSING",
            f"The file '{path.name}' could not be found.",
            "choose_another_file",
            cause=exc,
        ) from exc
    except OSError as exc:
        raise PersistenceError(
            "READ_FAILED",
            f"Could not read '{path.name}'.",
            "retry",
            detail=str(exc),
            cause=exc,
        ) from exc
    return digest.hexdigest()
