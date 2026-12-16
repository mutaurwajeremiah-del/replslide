"""Peak memory of a finished child process (Windows), read from its still-open process handle."""
from __future__ import annotations

import os
import threading
from typing import Optional

_WIN32_PSAPI_API: Optional[tuple] = None
_WIN32_PSAPI_LOCK = threading.Lock()


def _get_win32_psapi_api() -> tuple:
    """Define and cache ctypes PROCESS_MEMORY_COUNTERS and psapi signature once per process."""
    global _WIN32_PSAPI_API
    if _WIN32_PSAPI_API is not None:
        return _WIN32_PSAPI_API
    with _WIN32_PSAPI_LOCK:
        if _WIN32_PSAPI_API is not None:
            return _WIN32_PSAPI_API
        import ctypes
        from ctypes import wintypes

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        _WIN32_PSAPI_API = (ctypes, wintypes, psapi, PROCESS_MEMORY_COUNTERS)
        return _WIN32_PSAPI_API


def peak_memory_bytes(proc) -> Optional[int]:
    """Return peak memory of ``proc`` (a subprocess.Popen) in bytes, or None.

    Works after the process has exited, as long as Popen still holds its handle,
    which it does until the Popen object is garbage-collected.
    """
    if os.name != "nt":
        return None
    handle = getattr(proc, "_handle", None)
    if handle is None:
        return None
    try:
        ctypes, wintypes, psapi, PROCESS_MEMORY_COUNTERS = _get_win32_psapi_api()
        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        ok = psapi.GetProcessMemoryInfo(wintypes.HANDLE(int(handle)), ctypes.byref(counters), counters.cb)
        if not ok:
            return None
        # Peak committed private memory: what the program actually asked for (malloc/new/objects).
        return int(max(counters.PeakPagefileUsage, counters.PeakWorkingSetSize)) or None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


from core.units import format_bytes, format_duration  # noqa: E402,F401  (re-export)
