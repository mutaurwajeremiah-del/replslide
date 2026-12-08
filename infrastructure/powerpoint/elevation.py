"""Detect whether this app and a running PowerPoint run at different elevation levels (P1-7).

Windows refuses COM automation across integrity levels (0x80070005). This module only
collects facts; ``application/powerpoint_diagnosis.py`` interprets them. On non-Windows
platforms every fact is ``None`` (unknown).
"""
from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

logger = logging.getLogger(__name__)

_POWERPOINT_IMAGE = "powerpnt.exe"


@dataclass(frozen=True)
class ElevationFacts:
    app_elevated: Optional[bool] = None
    powerpoint_running: Optional[bool] = None
    powerpoint_elevated: Optional[bool] = None


def probe_elevation(
    *,
    current_elevated: Optional[Callable[[], Optional[bool]]] = None,
    list_pids: Optional[Callable[[str], Iterable[int]]] = None,
    pid_elevated: Optional[Callable[[int], Optional[bool]]] = None,
) -> ElevationFacts:
    """Collect elevation facts. Callables are injectable for tests; defaults use Win32."""
    if current_elevated is None or list_pids is None or pid_elevated is None:
        if sys.platform != "win32":
            return ElevationFacts()
        current_elevated = current_elevated or _win_current_elevated
        list_pids = list_pids or _win_list_pids
        pid_elevated = pid_elevated or _win_pid_elevated
    try:
        app = current_elevated()
        pids = list(list_pids(_POWERPOINT_IMAGE))
    except Exception as exc:  # pragma: no cover - defensive, OS dependent
        logger.debug("Elevation probe failed: %s", exc)
        return ElevationFacts()
    if not pids:
        return ElevationFacts(app_elevated=app, powerpoint_running=False)
    values: list[bool] = []
    for pid in pids:
        try:
            value = pid_elevated(pid)
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("Elevation query for pid %s failed: %s", pid, exc)
            value = None
        if value is not None:
            values.append(bool(value))
    # With several PowerPoint processes, report the one that conflicts with this app's
    # elevation (that is the one COM can't reach), not just the first one found.
    ppt: Optional[bool] = None
    if values:
        if app is not None and any(v != app for v in values):
            ppt = not app
        else:
            ppt = True if any(values) else False
    return ElevationFacts(app_elevated=app, powerpoint_running=True, powerpoint_elevated=ppt)


# ---------------------------------------------------------------- Win32 (not unit-tested on Linux)

def _win_token_elevated(process_handle: int) -> Optional[bool]:  # pragma: no cover - Windows only
    import ctypes
    from ctypes import wintypes

    TOKEN_QUERY = 0x0008
    TOKEN_ELEVATION = 20
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(wintypes.HANDLE(process_handle), TOKEN_QUERY, ctypes.byref(token)):
        return None
    try:
        elevation = wintypes.DWORD()
        size = wintypes.DWORD()
        ok = advapi32.GetTokenInformation(
            token, TOKEN_ELEVATION, ctypes.byref(elevation), ctypes.sizeof(elevation), ctypes.byref(size)
        )
        return bool(elevation.value) if ok else None
    finally:
        kernel32.CloseHandle(token)


def _win_current_elevated() -> Optional[bool]:  # pragma: no cover - Windows only
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    return _win_token_elevated(kernel32.GetCurrentProcess())


def _win_pid_elevated(pid: int) -> Optional[bool]:  # pragma: no cover - Windows only
    import ctypes

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    ERROR_ACCESS_DENIED = 5
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        # A non-elevated process cannot open the token of an elevated one.
        return True if ctypes.get_last_error() == ERROR_ACCESS_DENIED else None
    try:
        return _win_token_elevated(handle)
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def _win_list_pids(image_name: str) -> list[int]:  # pragma: no cover - Windows only
    import ctypes
    from ctypes import wintypes

    TH32CS_SNAPPROCESS = 0x00000002
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_void_p),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE_VALUE:
        return []
    pids: list[int] = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(ctypes.c_void_p(snap), ctypes.byref(entry))
        while ok:
            if entry.szExeFile.lower() == image_name.lower():
                pids.append(int(entry.th32ProcessID))
            ok = kernel32.Process32NextW(ctypes.c_void_p(snap), ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(snap))
    return pids
