"""Which connector each screen uses (HDMI, DisplayPort, ...), from Windows' display config.

``QScreen.name()`` on Windows is the GDI device name (``\\\\.\\DISPLAY2``); Windows'
``QueryDisplayConfig`` maps that source to the monitor behind it and its connector kind.
Best effort: anything that fails gives an empty list and the caller names screens neutrally.
"""
from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes

from application.projector_names import INTERNAL, OutputInfo, name_outputs

_log = logging.getLogger(__name__)

_QDC_ONLY_ACTIVE_PATHS = 0x2
_GET_SOURCE_NAME = 1
_GET_TARGET_NAME = 2


class _LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class _RATIONAL(ctypes.Structure):
    _fields_ = [("Numerator", ctypes.c_uint32), ("Denominator", ctypes.c_uint32)]


class _PATH_SOURCE(ctypes.Structure):
    _fields_ = [("adapterId", _LUID), ("id", ctypes.c_uint32), ("modeInfoIdx", ctypes.c_uint32),
                ("statusFlags", ctypes.c_uint32)]


class _PATH_TARGET(ctypes.Structure):
    _fields_ = [("adapterId", _LUID), ("id", ctypes.c_uint32), ("modeInfoIdx", ctypes.c_uint32),
                ("outputTechnology", ctypes.c_uint32), ("rotation", ctypes.c_uint32),
                ("scaling", ctypes.c_uint32), ("refreshRate", _RATIONAL),
                ("scanLineOrdering", ctypes.c_uint32), ("targetAvailable", wintypes.BOOL),
                ("statusFlags", ctypes.c_uint32)]


class _PATH_INFO(ctypes.Structure):
    _fields_ = [("sourceInfo", _PATH_SOURCE), ("targetInfo", _PATH_TARGET), ("flags", ctypes.c_uint32)]


class _MODE_INFO(ctypes.Structure):
    # The 48-byte union (target / source / desktop-image mode) is read as raw bytes.
    _fields_ = [("infoType", ctypes.c_uint32), ("id", ctypes.c_uint32), ("adapterId", _LUID),
                ("info", ctypes.c_uint64 * 6)]


class _HEADER(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("size", ctypes.c_uint32), ("adapterId", _LUID),
                ("id", ctypes.c_uint32)]


class _SOURCE_NAME(ctypes.Structure):
    _fields_ = [("header", _HEADER), ("viewGdiDeviceName", ctypes.c_wchar * 32)]


class _TARGET_NAME(ctypes.Structure):
    _fields_ = [("header", _HEADER), ("flags", ctypes.c_uint32), ("outputTechnology", ctypes.c_uint32),
                ("edidManufactureId", ctypes.c_uint16), ("edidProductCodeId", ctypes.c_uint16),
                ("connectorInstance", ctypes.c_uint32), ("monitorFriendlyDeviceName", ctypes.c_wchar * 64),
                ("monitorDevicePath", ctypes.c_wchar * 128)]


def query_outputs() -> list[OutputInfo]:
    """One entry per active Windows display source (what Qt calls a screen)."""
    if sys.platform != "win32":
        return []
    try:
        user32 = ctypes.windll.user32
        n_paths, n_modes = ctypes.c_uint32(0), ctypes.c_uint32(0)
        if user32.GetDisplayConfigBufferSizes(_QDC_ONLY_ACTIVE_PATHS, ctypes.byref(n_paths), ctypes.byref(n_modes)):
            return []
        paths = (_PATH_INFO * max(1, n_paths.value))()
        modes = (_MODE_INFO * max(1, n_modes.value))()
        if user32.QueryDisplayConfig(_QDC_ONLY_ACTIVE_PATHS, ctypes.byref(n_paths), paths,
                                     ctypes.byref(n_modes), modes, None):
            return []
        by_device: dict[str, OutputInfo] = {}
        for path in paths[: n_paths.value]:
            src = _SOURCE_NAME()
            src.header.type, src.header.size = _GET_SOURCE_NAME, ctypes.sizeof(_SOURCE_NAME)
            src.header.adapterId, src.header.id = path.sourceInfo.adapterId, path.sourceInfo.id
            if user32.DisplayConfigGetDeviceInfo(ctypes.byref(src)):
                continue
            tgt = _TARGET_NAME()
            tgt.header.type, tgt.header.size = _GET_TARGET_NAME, ctypes.sizeof(_TARGET_NAME)
            tgt.header.adapterId, tgt.header.id = path.targetInfo.adapterId, path.targetInfo.id
            friendly = ""
            if not user32.DisplayConfigGetDeviceInfo(ctypes.byref(tgt)):
                friendly = tgt.monitorFriendlyDeviceName
            info = OutputInfo(src.viewGdiDeviceName, int(path.targetInfo.outputTechnology), friendly)
            seen = by_device.get(info.device)
            # Duplicated (mirrored) screens have several targets: name it by the external one.
            if seen is None or seen.technology == INTERNAL:
                by_device[info.device] = info
        return list(by_device.values())
    except Exception as exc:  # noqa: BLE001 - a missing API must never break presenting
        _log.debug("Display connector query failed: %s", exc)
        return []


def screen_output_names() -> dict[str, str]:
    """``{QScreen.name(): "HDMI-1"}`` for the screens connected now."""
    return name_outputs(query_outputs())
