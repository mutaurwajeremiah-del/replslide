from __future__ import annotations

# NOTE: COM_STILLS and LIBREOFFICE_PDF mark animation_step_*, step_count, and native_rendering UNSUPPORTED; error banner takes precedence over mode banners.
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, Optional, Union

from contracts.enums import (
    BackendMode,
    CapabilityName,
    CapabilityStatus,
    SessionState,
    WindowMode,
)
from contracts.view_states import Capability, PresentationViewState
from domain.presentation_state import NavSnapshot, status_bar_text

_UNVERIFIED_REASON = "Not verified on this machine"
_STILLS_REASON = "Slides are shown as images"
_OUTLINE_REASON = "Outline mode does not render slides"
_NONE_REASON = "No presentation backend is active"

_BACKEND_LABELS: Mapping[BackendMode, str] = MappingProxyType(
    {
        BackendMode.COM_LIVE: "PowerPoint",
        BackendMode.COM_STILLS: "Slide images",
        BackendMode.LIBREOFFICE_PDF: "Static preview",
        BackendMode.OUTLINE_ONLY: "Outline",
        BackendMode.NONE: "No presentation",
    }
)


def _cap_key(name: Union[CapabilityName, str]) -> str:
    return name.value if isinstance(name, CapabilityName) else str(name)


class CapabilityRecord:
    """Immutable mapping of discovered presentation backend capabilities."""

    def __init__(self, items: Optional[Mapping[str, Capability]] = None) -> None:
        """Create an immutable capability record from an optional mapping."""
        copied: dict[str, Capability] = {}
        if items is not None:
            for key, cap in items.items():
                copied[_cap_key(key)] = cap
        self._items: Mapping[str, Capability] = MappingProxyType(copied)

    def get(self, name: Union[CapabilityName, str]) -> Capability:
        """Return the capability entry for name, defaulting to UNKNOWN when absent."""
        return self._items.get(_cap_key(name), Capability(CapabilityStatus.UNKNOWN, ""))

    def supports(self, name: Union[CapabilityName, str]) -> bool:
        """Return True only when the named capability is explicitly SUPPORTED."""
        return self.get(name).status is CapabilityStatus.SUPPORTED

    def with_(
        self, name: Union[CapabilityName, str], status: CapabilityStatus, reason: str = ""
    ) -> "CapabilityRecord":
        """Return a new CapabilityRecord with one capability entry updated."""
        updated = dict(self._items)
        updated[_cap_key(name)] = Capability(status=status, reason=reason)
        return CapabilityRecord(updated)

    def as_mapping(self) -> "dict[str, Capability]":
        """Return a plain dict copy keyed by CapabilityName string values."""
        return dict(self._items)

    @classmethod
    def for_mode(
        cls, mode: BackendMode, *, probed: Optional[Mapping[str, Capability]] = None
    ) -> "CapabilityRecord":
        """Build baseline capabilities for a backend mode without assuming unprobed support."""
        items: dict[str, Capability] = {}
        if mode is BackendMode.COM_LIVE:
            for cap_name in CapabilityName:
                items[cap_name.value] = Capability(CapabilityStatus.UNKNOWN, _UNVERIFIED_REASON)
        elif mode in (BackendMode.COM_STILLS, BackendMode.LIBREOFFICE_PDF):
            for cap_name in CapabilityName:
                items[cap_name.value] = Capability(CapabilityStatus.UNKNOWN, _UNVERIFIED_REASON)
            for cap_name in (
                CapabilityName.ANIMATION_STEP_FORWARD,
                CapabilityName.ANIMATION_STEP_BACKWARD,
                CapabilityName.STEP_COUNT,
                CapabilityName.NATIVE_RENDERING,
            ):
                items[cap_name.value] = Capability(CapabilityStatus.UNSUPPORTED, _STILLS_REASON)
            if mode is BackendMode.LIBREOFFICE_PDF:
                items[CapabilityName.STATIC_EXPORT.value] = Capability(
                    CapabilityStatus.SUPPORTED, ""
                )
        elif mode is BackendMode.OUTLINE_ONLY:
            for cap_name in CapabilityName:
                items[cap_name.value] = Capability(CapabilityStatus.UNSUPPORTED, _OUTLINE_REASON)
            items[CapabilityName.SLIDE_SELECTION.value] = Capability(
                CapabilityStatus.SUPPORTED, ""
            )
            items[CapabilityName.SPEAKER_NOTES.value] = Capability(
                CapabilityStatus.SUPPORTED, ""
            )
        else:
            for cap_name in CapabilityName:
                items[cap_name.value] = Capability(CapabilityStatus.UNSUPPORTED, _NONE_REASON)

        if probed is not None:
            for key, cap in probed.items():
                items[_cap_key(key)] = cap
        return cls(items)


@dataclass(frozen=True)
class Enabled:
    """Enabled flag and optional tooltip reason for a stage control."""

    enabled: bool
    reason: str = ""


@dataclass(frozen=True)
class StageControls:
    """Resolved enabled state and units for all presentation stage controls."""

    start: Enabled
    next: Enabled
    next_unit: str
    previous: Enabled
    previous_unit: str
    goto: Enabled
    blank: Enabled
    end_show: Enabled
    sorter: Enabled
    retry: Enabled


def _disabled_reason_for_missing(
    caps: CapabilityRecord, primary: CapabilityName, fallback: Optional[CapabilityName], default: str
) -> str:
    primary_unknown = caps.get(primary).status is CapabilityStatus.UNKNOWN
    fallback_unknown = (
        fallback is None or caps.get(fallback).status is CapabilityStatus.UNKNOWN
    )
    if primary_unknown and fallback_unknown:
        return _UNVERIFIED_REASON
    return default


def stage_controls(view: PresentationViewState) -> StageControls:
    """Compute enabled states and tooltips for stage controls from the current view state."""
    caps = CapabilityRecord(view.capabilities)
    is_running = view.session_state is SessionState.RUNNING

    if view.session_state is SessionState.READY:
        start = Enabled(True)
    elif is_running:
        start = Enabled(False, "Presentation is already running")
    else:
        start = Enabled(False, "Open a presentation first")

    if caps.supports(CapabilityName.ANIMATION_STEP_FORWARD):
        next_unit = "step"
        next_supported = True
        next_reason = ""
    elif caps.supports(CapabilityName.SLIDE_SELECTION):
        next_unit = "slide"
        next_supported = True
        next_reason = ""
    else:
        next_unit = "slide"
        next_supported = False
        next_reason = _disabled_reason_for_missing(
            caps,
            CapabilityName.ANIMATION_STEP_FORWARD,
            CapabilityName.SLIDE_SELECTION,
            "This backend can't advance slides",
        )

    if caps.supports(CapabilityName.ANIMATION_STEP_BACKWARD):
        previous_unit = "step"
        previous_supported = True
        previous_reason = ""
    elif caps.supports(CapabilityName.SLIDE_SELECTION):
        previous_unit = "slide"
        previous_supported = True
        previous_reason = "This backend can only go back a slide"
    else:
        previous_unit = "slide"
        previous_supported = False
        previous_reason = _disabled_reason_for_missing(
            caps,
            CapabilityName.ANIMATION_STEP_BACKWARD,
            CapabilityName.SLIDE_SELECTION,
            "This backend can't go back",
        )

    if not is_running:
        not_running_reason = "Start the presentation first"
        next_ctrl = Enabled(False, not_running_reason)
        prev_ctrl = Enabled(False, not_running_reason)
        goto_ctrl = Enabled(False, not_running_reason)
        blank_ctrl = Enabled(False, not_running_reason)
        end_show_ctrl = Enabled(False, not_running_reason)
        sorter_ctrl = Enabled(False, not_running_reason)
    else:
        if view.no_response:
            no_resp_reason = "No response from PowerPoint"
            next_ctrl = Enabled(False, no_resp_reason)
            prev_ctrl = Enabled(False, no_resp_reason)
        else:
            next_ctrl = Enabled(next_supported, "" if next_supported else next_reason)
            prev_ctrl = Enabled(previous_supported, previous_reason)

        goto_ok = caps.supports(CapabilityName.SLIDE_SELECTION)
        goto_ctrl = Enabled(
            goto_ok,
            ""
            if goto_ok
            else _disabled_reason_for_missing(
                caps, CapabilityName.SLIDE_SELECTION, None, "This backend can't jump to a slide"
            ),
        )

        blank_ok = caps.supports(CapabilityName.BLANK_SCREEN)
        blank_ctrl = Enabled(
            blank_ok,
            ""
            if blank_ok
            else _disabled_reason_for_missing(
                caps, CapabilityName.BLANK_SCREEN, None, "This backend can't blank the screen"
            ),
        )

        end_show_ctrl = Enabled(True)

        sorter_ok = caps.supports(CapabilityName.SLIDE_THUMBNAILS) or caps.supports(
            CapabilityName.SLIDE_SELECTION
        )
        sorter_ctrl = Enabled(
            sorter_ok,
            ""
            if sorter_ok
            else _disabled_reason_for_missing(
                caps,
                CapabilityName.SLIDE_THUMBNAILS,
                CapabilityName.SLIDE_SELECTION,
                "Slide sorter isn't available in this mode",
            ),
        )

    retry_ok = view.error is not None or view.no_response
    retry_ctrl = Enabled(retry_ok, "" if retry_ok else "Nothing to retry")

    return StageControls(
        start=start,
        next=next_ctrl,
        next_unit=next_unit,
        previous=prev_ctrl,
        previous_unit=previous_unit,
        goto=goto_ctrl,
        blank=blank_ctrl,
        end_show=end_show_ctrl,
        sorter=sorter_ctrl,
        retry=retry_ctrl,
    )


@dataclass(frozen=True)
class Banner:
    """User-facing stage banner with severity kind and optional action."""

    kind: str
    text: str
    action: Optional[str]


def banner_for(view: PresentationViewState) -> Optional[Banner]:
    """Return the applicable stage banner for the view state, or None when silent."""
    if view.error is not None and (
        view.session_state is SessionState.ERROR or view.error.code == "COM_BACKEND_GONE"
    ):
        restart_slide = view.slide_index if view.slide_index > 0 else 1
        return Banner(
            kind="error",
            text=f"The PowerPoint show was closed. Restart at slide {restart_slide}?",
            action="restart",
        )

    if view.backend_mode is BackendMode.OUTLINE_ONLY or (
        view.backend_mode is BackendMode.NONE and bool(view.deck_name)
    ):
        return Banner(
            kind="warning",
            text=(
                "PowerPoint isn't available. You can read slide text and notes here, "
                "but slides can't be shown."
            ),
            action=None,
        )

    if view.backend_mode is BackendMode.LIBREOFFICE_PDF:
        return Banner(
            kind="info",
            text="Static preview only: animations and transitions are not shown.",
            action=None,
        )

    if (
        view.window_mode is WindowMode.IN_PANE_STILLS
        or view.backend_mode is BackendMode.COM_STILLS
    ):
        return Banner(
            kind="info",
            text="Slides are shown as images. Animations are not played.",
            action="learn_more",
        )

    if (
        view.window_mode is WindowMode.SEPARATE
        and view.session_state is SessionState.RUNNING
    ):
        return Banner(
            kind="info",
            text="PowerPoint is running in its own window. Use the controls here or the keyboard.",
            action=None,
        )

    if view.window_mode is WindowMode.ALIGNED:
        return None

    return None


def status_text(view: PresentationViewState) -> str:
    """Compose the presentation status-bar string from backend, position, and timer."""
    parts: list[str] = [_BACKEND_LABELS[view.backend_mode]]

    if view.slide_count > 0 or view.end_of_show:
        caps = CapabilityRecord(view.capabilities)
        steps_supported = caps.supports(CapabilityName.STEP_COUNT) or caps.supports(
            CapabilityName.ANIMATION_STEP_FORWARD
        )
        snap = NavSnapshot(
            slide=view.slide_index,
            slide_count=view.slide_count,
            click_index=view.step_index,
            click_count=view.step_count,
            running=view.session_state is SessionState.RUNNING,
            end_of_show=view.end_of_show,
        )
        pos = status_bar_text(snap, steps_supported=steps_supported)
        if pos:
            parts.append(pos)

    if view.timer.running:
        total_seconds = max(0, int(view.timer.elapsed_s))
        minutes, seconds = divmod(total_seconds, 60)
        parts.append(f"{minutes:02d}:{seconds:02d}")

    return " · ".join(parts)
