from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes
from dataclasses import dataclass
from typing import Optional, Tuple

from PySide6.QtCore import QObject, QRect, Signal
from PySide6.QtGui import QGuiApplication, QScreen

logger = logging.getLogger(__name__)

_SPI_GETHIGHCONTRAST = 0x0042
_SPI_GETCLIENTAREAANIMATION = 0x1042
_HCF_HIGHCONTRASTON = 0x00000001


class _HIGHCONTRASTW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("dwFlags", wintypes.DWORD),
        ("lpszDefaultScheme", wintypes.LPWSTR),
    ]


@dataclass(frozen=True)
class ScreenDescriptor:
    """Immutable snapshot of one connected display."""

    name: str
    is_primary: bool
    logical_geometry: Tuple[int, int, int, int]
    available_geometry: Tuple[int, int, int, int]
    dpr: float


def query_windows_accessibility() -> tuple[bool, bool]:
    """Return (high_contrast, reduced_motion) from Windows SystemParametersInfoW."""
    if sys.platform != "win32":
        return (False, False)
    high_contrast = False
    reduced_motion = False
    try:
        user32 = ctypes.windll.user32
        hc = _HIGHCONTRASTW()
        hc.cbSize = ctypes.sizeof(_HIGHCONTRASTW)
        if user32.SystemParametersInfoW(_SPI_GETHIGHCONTRAST, hc.cbSize, ctypes.byref(hc), 0):
            high_contrast = bool(hc.dwFlags & _HCF_HIGHCONTRASTON)
        anim = wintypes.BOOL(1)
        if user32.SystemParametersInfoW(
            _SPI_GETCLIENTAREAANIMATION,
            0,
            ctypes.byref(anim),
            0,
        ):
            reduced_motion = not bool(anim.value)
    except Exception as exc:
        logger.debug("Could not query Windows accessibility flags: %s", exc)
    return (high_contrast, reduced_motion)


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),  # 1 while battery saver is on
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


def battery_saver_on() -> bool:
    """True while Windows' battery saver is on."""
    if sys.platform != "win32":
        return False
    try:
        status = _SYSTEM_POWER_STATUS()
        return bool(ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status))) and status.SystemStatusFlag == 1
    except Exception as exc:
        logger.debug("Could not read the battery saver state: %s", exc)
        return False


class DisplayManager(QObject):
    """Track connected screens, per-monitor DPI changes, and OS accessibility flags."""

    screens_changed = Signal()
    dpi_changed = Signal(str, float)
    accessibility_changed = Signal(bool, bool)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._high_contrast, self._reduced_motion = query_windows_accessibility()
        self._connected_screens: list[QScreen] = []
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            app.screenAdded.connect(self._on_screen_topology_changed)
            app.screenRemoved.connect(self._on_screen_topology_changed)
            app.primaryScreenChanged.connect(self._on_screen_topology_changed)
            self._bind_screen_signals()

    @property
    def high_contrast(self) -> bool:
        """True when Windows High Contrast / Contrast Theme is active."""
        return self._high_contrast

    @property
    def reduced_motion(self) -> bool:
        """True when OS animation effects are disabled."""
        return self._reduced_motion

    def refresh_accessibility(self) -> tuple[bool, bool]:
        """Re-query Windows accessibility flags and emit accessibility_changed on change."""
        hc, rm = query_windows_accessibility()
        if (hc, rm) != (self._high_contrast, self._reduced_motion):
            self._high_contrast, self._reduced_motion = hc, rm
            self.accessibility_changed.emit(hc, rm)
        return (hc, rm)

    def descriptors(self) -> Tuple[ScreenDescriptor, ...]:
        """Return immutable descriptors for all currently connected screens."""
        primary = QGuiApplication.primaryScreen()
        out: list[ScreenDescriptor] = []
        for scr in QGuiApplication.screens():
            g = scr.geometry()
            ag = scr.availableGeometry()
            out.append(
                ScreenDescriptor(
                    name=scr.name(),
                    is_primary=(scr == primary),
                    logical_geometry=(g.x(), g.y(), g.width(), g.height()),
                    available_geometry=(ag.x(), ag.y(), ag.width(), ag.height()),
                    dpr=float(scr.devicePixelRatio()),
                )
            )
        return tuple(out)

    def select_stage_screen(
        self,
        *,
        preferred_name: str = "primary",
        stage_on_external: bool = True,
    ) -> Optional[QScreen]:
        """Choose target screen for Stage Mode, falling back safely to primary on disconnect."""
        screens = list(QGuiApplication.screens())
        if not screens:
            return None
        primary = QGuiApplication.primaryScreen() or screens[0]

        if preferred_name and preferred_name not in ("primary", "auto"):
            matches = [scr for scr in screens if scr.name() == preferred_name]
            if len(matches) == 1:
                return matches[0]
            if matches:
                # Several screens share the name (laptop and projector both "Generic PnP
                # Monitor"): the name can't pick one, so follow stage_on_external (HP-002b).
                if stage_on_external:
                    external = [scr for scr in matches if scr != primary]
                    if external:
                        return external[0]
                return primary if primary in matches else matches[0]

        if stage_on_external and len(screens) >= 2:
            for scr in screens:
                if scr != primary:
                    return scr

        return primary

    def select_stage_geometry(
        self,
        *,
        preferred_name: str = "primary",
        stage_on_external: bool = True,
    ) -> QRect:
        """Return logical QRect of the selected Stage screen (or a 1280x720 fallback)."""
        scr = self.select_stage_screen(
            preferred_name=preferred_name,
            stage_on_external=stage_on_external,
        )
        if scr is None:
            return QRect(0, 0, 1280, 720)
        return scr.geometry()

    def _bind_screen_signals(self) -> None:
        self._connected_screens = list(QGuiApplication.screens())
        for scr in self._connected_screens:
            try:
                scr.logicalDotsPerInchChanged.connect(
                    lambda _dpi, s=scr: self.dpi_changed.emit(s.name(), float(s.devicePixelRatio()))
                )
                scr.geometryChanged.connect(lambda _rect: self.screens_changed.emit())
            except Exception as exc:
                logger.debug("Could not bind screen signal: %s", exc)

    def _on_screen_topology_changed(self, _screen=None) -> None:
        self._bind_screen_signals()
        self.screens_changed.emit()
