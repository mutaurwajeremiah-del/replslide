from __future__ import annotations

import os
import threading
from typing import Optional

from contracts.errors import MissingDependencyError, ProcessExecutionError

JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
JOB_OBJECT_LIMIT_BREAKAWAY_OK = 0x00000800
JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK = 0x00001000
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000


def job_objects_available() -> bool:
    """Return whether Windows Job Object APIs are available."""
    if os.name != "nt":
        return False

    try:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        return all(
            hasattr(kernel32, name)
            for name in (
                "CreateJobObjectW",
                "SetInformationJobObject",
                "AssignProcessToJobObject",
                "TerminateJobObject",
                "CloseHandle",
                "OpenProcess",
            )
        )
    except (ImportError, OSError, AttributeError):
        return False

def taskkill_tree_argv(pid: int) -> list[str]:
    """Return a shell-free Windows process-tree termination command."""
    if pid <= 0:
        raise ValueError("Process ID must be positive.")

    return [
        "taskkill",
        "/T",
        "/F",
        "/PID",
        str(pid),
    ]

_WIN32_JOB_API: Optional[tuple] = None
_WIN32_JOB_API_LOCK = threading.Lock()


def _get_win32_job_api() -> tuple:
    """Define and cache ctypes JobObject structs and Win32 signatures once per process."""
    global _WIN32_JOB_API
    if _WIN32_JOB_API is not None:
        return _WIN32_JOB_API
    with _WIN32_JOB_API_LOCK:
        if _WIN32_JOB_API is not None:
            return _WIN32_JOB_API
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class IO_COUNTERS(ctypes.Structure):
            """Windows job I/O counters."""

            _fields_ = [
                ("ReadOperationCount", ctypes.c_ulonglong),
                ("WriteOperationCount", ctypes.c_ulonglong),
                ("OtherOperationCount", ctypes.c_ulonglong),
                ("ReadTransferCount", ctypes.c_ulonglong),
                ("WriteTransferCount", ctypes.c_ulonglong),
                ("OtherTransferCount", ctypes.c_ulonglong),
            ]

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            """Basic Windows job limits."""

            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            """Extended Windows job limits and accounting information."""

            _fields_ = [
                (
                    "BasicLimitInformation",
                    JOBOBJECT_BASIC_LIMIT_INFORMATION,
                ),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel32.CreateJobObjectW.argtypes = [
            ctypes.c_void_p,
            wintypes.LPCWSTR,
        ]
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE

        kernel32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        kernel32.SetInformationJobObject.restype = wintypes.BOOL

        kernel32.OpenProcess.argtypes = [
            wintypes.DWORD,
            wintypes.BOOL,
            wintypes.DWORD,
        ]
        kernel32.OpenProcess.restype = wintypes.HANDLE

        kernel32.AssignProcessToJobObject.argtypes = [
            wintypes.HANDLE,
            wintypes.HANDLE,
        ]
        kernel32.AssignProcessToJobObject.restype = wintypes.BOOL

        kernel32.TerminateJobObject.argtypes = [
            wintypes.HANDLE,
            wintypes.UINT,
        ]
        kernel32.TerminateJobObject.restype = wintypes.BOOL

        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        kernel32.QueryInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.c_void_p,
        ]
        kernel32.QueryInformationJobObject.restype = wintypes.BOOL

        _WIN32_JOB_API = (
            ctypes,
            wintypes,
            kernel32,
            IO_COUNTERS,
            JOBOBJECT_BASIC_LIMIT_INFORMATION,
            JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        )
        return _WIN32_JOB_API


class JobObject:
    """Manage a Windows Job Object for process-tree lifetime and memory control."""

    def __init__(
        self,
        *,
        kill_on_close: bool = True,
        memory_limit_bytes: Optional[int] = None,
    ) -> None:
        if not job_objects_available():
            raise MissingDependencyError(
                "JOB_OBJECTS_UNAVAILABLE",
                "Windows process-group management is unavailable.",
                recovery_action="use_alternative_termination",
            )

        (
            ctypes,
            wintypes,
            kernel32,
            IO_COUNTERS,
            JOBOBJECT_BASIC_LIMIT_INFORMATION,
            JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        ) = _get_win32_job_api()

        self._ctypes = ctypes
        self._wintypes = wintypes
        self._kernel32 = kernel32
        self._IO_COUNTERS = IO_COUNTERS
        self._BASIC_LIMIT_INFORMATION = JOBOBJECT_BASIC_LIMIT_INFORMATION
        self._EXTENDED_LIMIT_INFORMATION = JOBOBJECT_EXTENDED_LIMIT_INFORMATION

        self._handle: Optional[int] = None
        self._closed = False
        # Stop (GUI thread) and process exit (waiter thread) can race on the handle.
        self._lock = threading.RLock()
        self._kill_on_close = kill_on_close
        self.memory_limit_bytes: Optional[int] = (
            int(memory_limit_bytes) if memory_limit_bytes and int(memory_limit_bytes) > 0 else None
        )
        flags = 0
        if kill_on_close:
            flags |= JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if self.memory_limit_bytes is not None:
            flags |= JOB_OBJECT_LIMIT_PROCESS_MEMORY
        # Explicitly never allow child processes to break away from containment.
        assert (flags & (JOB_OBJECT_LIMIT_BREAKAWAY_OK | JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK)) == 0
        self.limit_flags: int = flags

        handle = kernel32.CreateJobObjectW(None, None)

        if not handle:
            self._raise_windows_error(
                "JOB_CREATE_FAILED",
                "Couldn't create a process group.",
            )

        self._handle = handle

        if flags:
            self._configure_limits(flags, self.memory_limit_bytes)

    def _windows_error_detail(self) -> str:
        """Return the last Windows API error code."""
        code = self._ctypes.get_last_error()
        return f"Windows error code: {code}"

    def _raise_windows_error(
        self,
        code: str,
        message: str,
    ) -> None:
        """Raise a process-management error with Windows diagnostics."""
        raise ProcessExecutionError(
            code,
            message,
            recovery_action="restart",
            detail=self._windows_error_detail(),
        )

    def _configure_kill_on_close(self) -> None:
        """Configure automatic process-tree termination when the job closes."""
        self._configure_limits(JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, None)

    def _configure_limits(self, flags: int, memory_limit_bytes: Optional[int]) -> None:
        """Apply Windows extended limit flags and optional per-process memory cap."""
        info = self._EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = int(flags)
        if memory_limit_bytes is not None and memory_limit_bytes > 0:
            info.ProcessMemoryLimit = int(memory_limit_bytes)

        success = self._kernel32.SetInformationJobObject(
            self._handle,
            9,
            self._ctypes.byref(info),
            self._ctypes.sizeof(info),
        )

        if not success:
            detail = self._windows_error_detail()
            self.close()

            raise ProcessExecutionError(
                "JOB_CONFIGURATION_FAILED",
                "Couldn't configure process-group execution limits.",
                recovery_action="restart",
                detail=detail,
            )

    def assign_pid(self, pid: int) -> None:
        """Attach a process to this Job Object."""
        if self._closed or self._handle is None:
            raise ProcessExecutionError(
                "JOB_ASSIGN_FAILED",
                "Couldn't attach the program to a process group. "
                "It will be stopped without its child processes.",
                recovery_action="restart",
                detail="The Job Object is closed.",
            )

        if pid <= 0:
            raise ProcessExecutionError(
                "JOB_ASSIGN_FAILED",
                "Couldn't attach the program to a process group. "
                "It will be stopped without its child processes.",
                detail="The process ID must be positive.",
            )

        process_handle = self._kernel32.OpenProcess(
            0x0100 | 0x0001,
            False,
            pid,
        )

        if not process_handle:
            detail = self._windows_error_detail()
            raise ProcessExecutionError(
                "JOB_ASSIGN_FAILED",
                "Couldn't attach the program to a process group. "
                "It will be stopped without its child processes.",
                recovery_action="restart",
                detail=detail,
            )

        try:
            success = self._kernel32.AssignProcessToJobObject(
                self._handle,
                process_handle,
            )

            if not success:
                self._raise_windows_error(
                    "JOB_ASSIGN_FAILED",
                    "Couldn't attach the program to a process group. "
                    "It will be stopped without its child processes.",
                )
        finally:
            self._kernel32.CloseHandle(process_handle)

    def peak_memory_bytes(self) -> Optional[int]:
        """Peak committed memory of the whole process tree in this job (None if unavailable)."""
        if self._closed or self._handle is None:
            return None
        info = self._EXTENDED_LIMIT_INFORMATION()
        ok = self._kernel32.QueryInformationJobObject(
            self._handle,
            9,  # JobObjectExtendedLimitInformation
            self._ctypes.byref(info),
            self._ctypes.sizeof(info),
            None,
        )
        if not ok:
            return None
        return int(info.PeakJobMemoryUsed) or None

    def terminate(self, exit_code: int = 1) -> None:
        """Terminate every process assigned to the job."""
        with self._lock:
            if self._closed or self._handle is None:
                return
            success = self._kernel32.TerminateJobObject(
                self._handle,
                exit_code,
            )

        if not success:
            self._raise_windows_error(
                "JOB_TERMINATE_FAILED",
                "Couldn't terminate the program's process group.",
            )

    def close(self) -> None:
        """Close the job handle, optionally terminating its process tree."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            handle = self._handle
            self._handle = None

        if handle is not None:
            success = self._kernel32.CloseHandle(handle)

            if not success:
                self._raise_windows_error(
                    "JOB_CLOSE_FAILED",
                    "Couldn't close the program's process group.",
                )

    def __enter__(self) -> JobObject:
        """Return this job object as a context manager."""
        if self._closed:
            raise ProcessExecutionError(
                "JOB_OBJECT_CLOSED",
                "The process group has already been closed.",
                recovery_action="restart",
            )
        return self

    def __exit__(
        self,
        *exc: object,
    ) -> None:
        """Close the job object when leaving its context (never masks the original error)."""
        try:
            self.close()
        except ProcessExecutionError:
            pass
