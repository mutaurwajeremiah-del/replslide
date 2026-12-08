"""Qt-free diagnosis of why PowerPoint automation is or isn't usable (P1-7).

Tells "PowerPoint isn't installed" apart from "Windows blocked automation because
this app and PowerPoint run at different integrity (elevation) levels", so the
Stage banner and the Preflight checklist (P1-4) can give the right fix.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Tuple

from contracts.enums import BackendMode
from contracts.view_states import EnvironmentViewState

from application.backend_selector import select_backend

#: Error codes that mean "Windows refused the COM call", not "PowerPoint missing".
ACCESS_DENIED_CODES = frozenset({"COM_ACCESS_DENIED"})
NOT_INSTALLED_CODES = frozenset({"COM_NOT_REGISTERED"})


class PowerPointAvailability(str, Enum):
    READY = "ready"
    NOT_INSTALLED = "not_installed"
    BLOCKED_BY_ELEVATION = "blocked_by_elevation"
    ACCESS_DENIED = "access_denied"  # blocked, but the elevation cause could not be confirmed
    PROBE_FAILED = "probe_failed"
    UNKNOWN = "unknown"


class CheckSeverity(str, Enum):
    GREEN = "green"
    AMBER = "amber"
    RED = "red"


@dataclass(frozen=True)
class PowerPointDiagnosis:
    availability: PowerPointAvailability
    severity: CheckSeverity
    title: str
    detail: str
    fix: str = ""
    #: True when switching to a non-PowerPoint backend is the sensible one-click fix.
    offer_fallback: bool = False


def diagnose_powerpoint(
    *,
    installed: bool,
    last_error_code: str = "",
    probe_ok: Optional[bool] = None,
    app_elevated: Optional[bool] = None,
    powerpoint_elevated: Optional[bool] = None,
) -> PowerPointDiagnosis:
    """Classify PowerPoint availability from plain facts (no OS calls here).

    ``app_elevated`` / ``powerpoint_elevated`` are ``None`` when unknown (non-Windows,
    PowerPoint not running, or the query itself failed).
    """
    code = (last_error_code or "").strip()
    if not installed or code in NOT_INSTALLED_CODES:
        return PowerPointDiagnosis(
            availability=PowerPointAvailability.NOT_INSTALLED,
            severity=CheckSeverity.AMBER,
            title="PowerPoint isn't installed",
            detail="Microsoft PowerPoint isn't installed or isn't registered for automation on this PC.",
            fix="Slides will show as Stills or an Outline. Install desktop PowerPoint for live animations.",
            offer_fallback=True,
        )

    mismatch = (
        app_elevated is not None
        and powerpoint_elevated is not None
        and app_elevated != powerpoint_elevated
    )
    if mismatch:
        which = "PowerPoint is running as administrator" if powerpoint_elevated else "this app is running as administrator"
        return PowerPointDiagnosis(
            availability=PowerPointAvailability.BLOCKED_BY_ELEVATION,
            severity=CheckSeverity.RED,
            title="Blocked by elevation",
            detail=(
                f"PowerPoint is installed, but {which} and the other isn't. "
                "Windows blocks automation between different elevation levels."
            ),
            fix="Close PowerPoint and start both normally (not 'Run as administrator'), or switch to Stills / Outline.",
            offer_fallback=True,
        )

    if code in ACCESS_DENIED_CODES:
        return PowerPointDiagnosis(
            availability=PowerPointAvailability.ACCESS_DENIED,
            severity=CheckSeverity.RED,
            title="PowerPoint automation was blocked",
            detail=(
                "PowerPoint is installed, but Windows denied access (0x80070005). "
                "This is usually an elevation mismatch or a policy restriction."
            ),
            fix="Close every PowerPoint window and retry, or switch to Stills / Outline.",
            offer_fallback=True,
        )

    if probe_ok is False:
        return PowerPointDiagnosis(
            availability=PowerPointAvailability.PROBE_FAILED,
            severity=CheckSeverity.AMBER,
            title="PowerPoint automation failed its check",
            detail="PowerPoint is installed but the capability probe could not drive a slide show.",
            fix="Retry after closing PowerPoint, or switch to Stills / Outline.",
            offer_fallback=True,
        )

    if probe_ok is True:
        return PowerPointDiagnosis(
            availability=PowerPointAvailability.READY,
            severity=CheckSeverity.GREEN,
            title="PowerPoint ready",
            detail="PowerPoint is installed and automation works.",
        )

    return PowerPointDiagnosis(
        availability=PowerPointAvailability.UNKNOWN,
        severity=CheckSeverity.GREEN,
        title="PowerPoint installed",
        detail="PowerPoint is installed. Live automation is checked when a show starts.",
    )


_COM_MODES: Tuple[BackendMode, ...] = (BackendMode.COM_LIVE, BackendMode.COM_STILLS)


def fallback_mode_after_com_failure(
    env: EnvironmentViewState,
    *,
    outline_available: bool = True,
) -> BackendMode:
    """Best backend that doesn't need PowerPoint automation (PDF stills, else Outline)."""
    choice = select_backend(
        env,
        preference="auto",
        outline_available=outline_available,
        exclusions=_COM_MODES,
    )
    return choice.mode if choice.mode is not BackendMode.NONE else BackendMode.OUTLINE_ONLY


def is_fallback_error(code: str, recovery_action: Optional[str]) -> bool:
    """Whether an ErrorInfo should show the 'Switch to Stills / Outline' banner button."""
    return code in ACCESS_DENIED_CODES or recovery_action == "fallback"
