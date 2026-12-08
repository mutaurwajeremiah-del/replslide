from __future__ import annotations

# NOTE: BackendMode.NONE is omitted from alternatives because it represents the absence of a backend.
from dataclasses import dataclass
from typing import Collection, Optional, Tuple

from contracts.enums import BackendMode
from contracts.view_states import EnvironmentViewState, PresentationViewState

_LADDER: Tuple[BackendMode, ...] = (
    BackendMode.COM_LIVE,
    BackendMode.COM_STILLS,
    BackendMode.LIBREOFFICE_PDF,
    BackendMode.OUTLINE_ONLY,
    BackendMode.NONE,
)


@dataclass(frozen=True)
class BackendChoice:
    """Selected presentation backend, human-readable reason, and lower alternatives."""

    mode: BackendMode
    reason: str
    alternatives: Tuple[BackendMode, ...]


def _prereq_status(
    mode: BackendMode,
    env: EnvironmentViewState,
    com_probe_ok: Optional[bool],
    outline_available: bool,
) -> Tuple[bool, str]:
    if mode in (BackendMode.COM_LIVE, BackendMode.COM_STILLS):
        if not env.powerpoint.found:
            return False, "PowerPoint isn't installed on this machine"
        if com_probe_ok is False:
            return False, "PowerPoint COM automation failed its probe"
        return True, ""
    if mode is BackendMode.LIBREOFFICE_PDF:
        if not env.libreoffice.found:
            return False, "LibreOffice isn't installed on this machine"
        if not env.qtpdf_available:
            return False, "Qt PDF rendering isn't available"
        return True, ""
    if mode is BackendMode.OUTLINE_ONLY:
        if not outline_available:
            return False, "outline reader isn't available"
        return True, ""
    return True, ""


def _selected_reason(mode: BackendMode) -> str:
    if mode is BackendMode.COM_LIVE:
        return "PowerPoint is available; using it to run the show."
    if mode is BackendMode.COM_STILLS:
        return "PowerPoint is available; rendering slides as images."
    if mode is BackendMode.LIBREOFFICE_PDF:
        return "PowerPoint isn't usable; using LibreOffice static PDF preview."
    if mode is BackendMode.OUTLINE_ONLY:
        return "No slide renderer is available; using outline mode."
    return "No presentation backend is available."


def _parse_preference(preference: str) -> Optional[BackendMode]:
    if preference == "auto":
        return None
    for mode in _LADDER:
        if mode.value == preference:
            return mode
    return None


def select_backend(
    env: EnvironmentViewState,
    *,
    preference: str = "auto",
    com_probe_ok: Optional[bool] = None,
    outline_available: bool = True,
    exclusions: Collection[BackendMode] = (),
) -> BackendChoice:
    """Select the highest usable backend on the A->B->C->D fallback ladder."""
    excluded = frozenset(exclusions)

    def _is_usable(mode: BackendMode) -> bool:
        if mode in excluded:
            return False
        ok, _ = _prereq_status(mode, env, com_probe_ok, outline_available)
        return ok

    def _alternatives_below(chosen: BackendMode) -> Tuple[BackendMode, ...]:
        idx = _LADDER.index(chosen)
        return tuple(
            candidate
            for candidate in _LADDER[idx + 1 :]
            if candidate is not BackendMode.NONE and _is_usable(candidate)
        )

    preferred = _parse_preference(preference)
    fallback_prefix = ""
    if preferred is not None:
        if preferred in excluded:
            fallback_prefix = f"Preferred mode '{preferred.value}' is excluded; "
        else:
            ok, why = _prereq_status(preferred, env, com_probe_ok, outline_available)
            if ok:
                return BackendChoice(
                    mode=preferred,
                    reason=_selected_reason(preferred),
                    alternatives=_alternatives_below(preferred),
                )
            fallback_prefix = f"Preferred mode '{preferred.value}' unavailable ({why}); "
    elif preference != "auto":
        fallback_prefix = f"Unknown preference '{preference}'; "

    for candidate in _LADDER:
        if _is_usable(candidate):
            base_reason = _selected_reason(candidate)
            reason = f"{fallback_prefix}{base_reason[0].lower()}{base_reason[1:]}" if fallback_prefix else base_reason
            return BackendChoice(
                mode=candidate,
                reason=reason,
                alternatives=_alternatives_below(candidate),
            )

    return BackendChoice(
        mode=BackendMode.NONE,
        reason="No presentation backend is available.",
        alternatives=(),
    )


@dataclass(frozen=True)
class ModeSwitchPlan:
    """Target mode and preserved slide/step position for a backend switch."""

    new_mode: BackendMode
    slide_index: int
    step_index: Optional[int]
    note: str


def plan_mode_switch(current: PresentationViewState, new_mode: BackendMode) -> ModeSwitchPlan:
    """Plan a switch to another backend while preserving slide position."""
    if new_mode is BackendMode.COM_LIVE:
        return ModeSwitchPlan(
            new_mode=new_mode,
            slide_index=current.slide_index,
            step_index=current.step_index,
            note="",
        )
    return ModeSwitchPlan(
        new_mode=new_mode,
        slide_index=current.slide_index,
        step_index=None,
        note="Animation steps aren't available in this mode.",
    )
