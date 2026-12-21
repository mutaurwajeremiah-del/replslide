from __future__ import annotations

# NOTE: default_pid_alive imports ctypes lazily on Windows and uses os.kill(pid, 0) on POSIX.
from dataclasses import dataclass
from enum import Enum
import json
import os
from pathlib import Path
import socket
import sys
from typing import Callable, Optional

from contracts.errors import InternalError, PersistenceError
from contracts.ports import Clock
from core.atomicio import atomic_write_text


class LockResult(str, Enum):
    """Outcome of attempting to acquire a project lock."""

    ACQUIRED = "acquired"
    HELD_BY_LIVE = "held_by_live"
    STALE = "stale"


@dataclass(frozen=True)
class LockInfo:
    """Metadata stored inside the .pw/lock file."""

    pid: int
    started_utc: str
    project_id: str
    hostname: str


def default_pid_alive(pid: int) -> bool:
    """Return True if a process with the given PID is currently running on this machine."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        if pid > 0xFFFFFFFF:
            # A Windows PID is a 32-bit DWORD: anything larger can't be a live process
            # (a corrupt or hand-edited lock file), and would overflow the ctypes call.
            return False
        import ctypes
        from ctypes import wintypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            # ERROR_ACCESS_DENIED means the PID now belongs to a protected/system process.
            # A real lock owner is this user's own app, which we can always open, so a
            # recycled PID (common after reboots / OneDrive sync) must not lock us out.
            return False
        try:
            exit_code = wintypes.DWORD()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            if not ok or exit_code.value != STILL_ACTIVE:
                return False
            # The PID may have been reused by an unrelated program: only our own
            # executable (frozen app or a Python interpreter) can hold the lock.
            size = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                name = buf.value.replace(chr(92), "/").rsplit("/", 1)[-1].lower()
                return name.startswith(("python", "pythonw", "presentationworkspace"))
            return True
        finally:
            kernel32.CloseHandle(handle)
    else:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False


class ProjectLock:
    """Single-instance project lock backed by <root>/.pw/lock."""

    def __init__(
        self,
        root: Path,
        project_id: str,
        clock: Clock,
        *,
        pid: Optional[int] = None,
        pid_alive: Optional[Callable[[int], bool]] = None,
    ) -> None:
        """Initialize a lock manager for root/.pw/lock."""
        self._root = Path(root)
        self._lock_path = self._root / ".pw" / "lock"
        self._project_id = project_id
        self._clock = clock
        self._pid = pid if pid is not None else os.getpid()
        self._pid_alive = pid_alive or default_pid_alive
        self._last_result: Optional[LockResult] = None

    def _serialize_own_lock(self) -> str:
        """Build the JSON string for our own lock payload."""
        payload = {
            "pid": self._pid,
            "started_utc": self._clock.utc_now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "project_id": self._project_id,
            "hostname": socket.gethostname(),
        }
        return json.dumps(payload, indent=2) + "\n"

    def read(self) -> Optional[LockInfo]:
        """Read and parse the lock file if present and valid; return None if missing or corrupt."""
        if not self._lock_path.is_file():
            return None
        try:
            raw_text = self._lock_path.read_text(encoding="utf-8")
            data = json.loads(raw_text)
            if not isinstance(data, dict):
                return None
            pid = data.get("pid")
            started_utc = data.get("started_utc")
            project_id = data.get("project_id")
            hostname = data.get("hostname")
            if (
                not isinstance(pid, int)
                or isinstance(pid, bool)
                or not isinstance(started_utc, str)
                or not isinstance(project_id, str)
                or not isinstance(hostname, str)
            ):
                return None
            return LockInfo(
                pid=pid,
                started_utc=started_utc,
                project_id=project_id,
                hostname=hostname,
            )
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError):
            return None

    def acquire(self) -> LockResult:
        """Attempt exclusive lock creation; never modifies or deletes an existing lock file."""
        try:
            self._lock_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:  # .pw is a file, or the folder is read-only
            raise PersistenceError(
                "LOCK_IO_ERROR",
                "Could not create the project's .pw folder. If a file named .pw is in the project "
                "folder, rename or move it, then open the project again.",
                recovery_action="retry",
                detail=str(exc),
                cause=exc,
            ) from exc
        try:
            with open(self._lock_path, "x", encoding="utf-8") as fh:
                fh.write(self._serialize_own_lock())
                fh.flush()
            self._last_result = LockResult.ACQUIRED
            return LockResult.ACQUIRED
        except FileExistsError:
            info = self.read()
            if info is None:
                self._last_result = LockResult.STALE
                return LockResult.STALE
            if self._pid_alive(info.pid):
                self._last_result = LockResult.HELD_BY_LIVE
                return LockResult.HELD_BY_LIVE
            self._last_result = LockResult.STALE
            return LockResult.STALE
        except OSError as exc:
            raise PersistenceError(
                "LOCK_IO_ERROR",
                "Could not create the project lock file.",
                recovery_action="retry",
                detail=str(exc),
                cause=exc,
            ) from exc

    def take_over(self) -> None:
        """Atomically replace a stale lock file; valid only immediately after acquire() returned STALE."""
        if self._last_result != LockResult.STALE:
            raise InternalError(
                "LOCK_STATE",
                "Cannot take over a project lock unless the previous acquire detected a stale lock.",
            )
        try:
            self._lock_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(self._lock_path, self._serialize_own_lock(), encoding="utf-8")
            self._last_result = LockResult.ACQUIRED
        except OSError as exc:
            raise PersistenceError(
                "LOCK_TAKEOVER_FAILED",
                "Could not take over the stale project lock file.",
                recovery_action="retry",
                detail=str(exc),
                cause=exc,
            ) from exc

    def release(self) -> None:
        """Remove the lock file only if it currently exists and names our PID."""
        info = self.read()
        if info is None or info.pid != self._pid:
            return
        try:
            self._lock_path.unlink(missing_ok=True)
        except OSError:
            return

    def __enter__(self) -> ProjectLock:
        """Acquire the lock upon entering a context manager block."""
        self.acquire()
        return self

    def __exit__(self, *exc: object) -> None:
        """Release the lock (if held by our PID) upon exiting a context manager block."""
        self.release()
