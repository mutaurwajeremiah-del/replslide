"""Presentation backend protocol and plain-data transfer records.

Contract rules for every PresentationBackend implementation:
1. All methods are synchronous.
2. All methods return plain Python data only.
3. Implementations never hand a COM proxy object to the caller.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional, Protocol, Tuple, runtime_checkable

from contracts.enums import BackendMode, BlankKind
from contracts.errors import InternalError
from contracts.view_states import Capability
from domain.presentation_state import NavSnapshot

_REQUIRED_METHODS: Tuple[str, ...] = (
    "open_deck",
    "start_show",
    "read_state",
    "next",
    "previous",
    "goto",
    "first",
    "last",
    "set_blank",
    "end_show",
    "close_deck",
    "window_handle",
    "thumbnail",
    "speaker_notes",
    "capabilities",
    "shutdown",
)


@dataclass(frozen=True)
class DeckInfo:
    """Plain-data metadata extracted when opening a presentation deck."""

    slide_count: int
    title: str = ""
    hidden_slides: Tuple[int, ...] = ()
    slides_with_media: Tuple[int, ...] = ()
    slides_with_timed_advance: Tuple[int, ...] = ()
    slides_with_interactive_triggers: Tuple[int, ...] = ()


@dataclass(frozen=True)
class ShowInfo:
    """Plain-data summary of a started slide show session."""

    slide_count: int
    window_handle: Optional[int]
    applied_settings: Mapping[str, str]


@runtime_checkable
class PresentationBackend(Protocol):
    """Synchronous plain-data contract implemented by COM, outline, and fake backends."""

    @property
    def mode(self) -> BackendMode:
        """Return the BackendMode represented by this backend."""

    def open_deck(self, path: Path) -> DeckInfo:
        """Open a presentation deck read-only and return its metadata."""

    def start_show(self, *, from_slide: Optional[int], windowed: bool) -> ShowInfo:
        """Start the slide show and return applied settings and window handle."""

    def read_state(self) -> NavSnapshot:
        """Query the backend as source of truth for the current navigation state."""

    def next(self) -> None:
        """Advance to the next build or slide."""

    def previous(self) -> None:
        """Move back to the previous build or slide."""

    def goto(self, slide: int) -> None:
        """Jump directly to the given 1-based slide index."""

    def first(self) -> None:
        """Jump to the first slide of the show."""

    def last(self) -> None:
        """Jump to the last slide of the show."""

    def set_blank(self, kind: BlankKind) -> None:
        """Set or clear blank screen mode."""

    def end_show(self) -> None:
        """End the active slide show while keeping the deck open."""

    def close_deck(self) -> None:
        """Close the open presentation deck."""

    def window_handle(self) -> Optional[int]:
        """Return the native slide-show window handle, if available."""

    def thumbnail(self, slide: int, width: int, height: int, dest: Path) -> Path:
        """Render a slide thumbnail to dest and return the written path."""

    def speaker_notes(self, slide: int) -> Optional[str]:
        """Return speaker notes text for the 1-based slide, or None if absent."""

    def capabilities(self) -> Mapping[str, Capability]:
        """Return discovered capabilities keyed by CapabilityName values."""

    def shutdown(self) -> None:
        """Idempotently release resources opened by this backend."""


def assert_backend(obj: object) -> None:
    """Verify that obj implements PresentationBackend or raise InternalError."""
    missing: list[str] = []
    if not hasattr(obj, "mode"):
        missing.append("mode")
    for method_name in _REQUIRED_METHODS:
        attr = getattr(obj, method_name, None)
        if not callable(attr):
            missing.append(method_name)
    if missing:
        names = ", ".join(missing)
        raise InternalError(
            "BACKEND_CONTRACT",
            f"Backend {type(obj).__name__} does not satisfy PresentationBackend; missing: {names}.",
        )
