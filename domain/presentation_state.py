from __future__ import annotations

# NOTE: FAULT is permitted from any non-CLOSED state including ERROR; step_label checks no_response before snap is None.
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Mapping, Optional, Tuple

from contracts.enums import SessionState
from contracts.errors import ErrorInfo, ValidationError
from contracts.ports import Clock


class SessionEvent(str, Enum):
    """Events that drive presentation session state transitions."""

    OPEN_REQUESTED = "open_requested"
    OPENED = "opened"
    STARTED = "started"
    END_SHOW = "end_show"
    CLOSE_DECK = "close_deck"
    SHOW_CLOSED = "show_closed"
    CLOSED = "closed"
    FAULT = "fault"
    BACKEND_GONE = "backend_gone"
    RETRY = "retry"


_NON_CLOSED_STATES: Tuple[SessionState, ...] = tuple(
    state for state in SessionState if state is not SessionState.CLOSED
)
_BACKEND_GONE_STATES: Tuple[SessionState, ...] = (
    SessionState.OPENING,
    SessionState.READY,
    SessionState.RUNNING,
    SessionState.CLOSING,
)


def _build_transitions() -> Mapping[Tuple[SessionState, SessionEvent], SessionState]:
    table: dict[Tuple[SessionState, SessionEvent], SessionState] = {
        (SessionState.CLOSED, SessionEvent.OPEN_REQUESTED): SessionState.OPENING,
        (SessionState.OPENING, SessionEvent.OPENED): SessionState.READY,
        # closed (project closed, backend switched) while the deck was still opening
        (SessionState.OPENING, SessionEvent.CLOSE_DECK): SessionState.CLOSING,
        (SessionState.READY, SessionEvent.STARTED): SessionState.RUNNING,
        (SessionState.RUNNING, SessionEvent.END_SHOW): SessionState.CLOSING,
        (SessionState.CLOSING, SessionEvent.SHOW_CLOSED): SessionState.READY,
        (SessionState.READY, SessionEvent.CLOSE_DECK): SessionState.CLOSING,
        (SessionState.RUNNING, SessionEvent.CLOSE_DECK): SessionState.CLOSING,
        (SessionState.CLOSING, SessionEvent.CLOSED): SessionState.CLOSED,
        (SessionState.ERROR, SessionEvent.RETRY): SessionState.CLOSED,
        (SessionState.ERROR, SessionEvent.CLOSED): SessionState.CLOSED,
    }
    for state in _NON_CLOSED_STATES:
        table[(state, SessionEvent.FAULT)] = SessionState.ERROR
    for state in _BACKEND_GONE_STATES:
        table[(state, SessionEvent.BACKEND_GONE)] = SessionState.CLOSED
    return MappingProxyType(table)


_TRANSITIONS: Mapping[Tuple[SessionState, SessionEvent], SessionState] = _build_transitions()


class SessionMachine:
    """Finite state machine governing a presentation session lifecycle."""

    def __init__(self, initial: SessionState = SessionState.CLOSED) -> None:
        """Initialize the session machine in the given state."""
        self._state: SessionState = initial
        self._last_error: Optional[ErrorInfo] = None
        self._backend_gone: bool = False

    @property
    def state(self) -> SessionState:
        """Return the current session state."""
        return self._state

    @property
    def last_error(self) -> Optional[ErrorInfo]:
        """Return the last recorded error, if any."""
        return self._last_error

    @property
    def backend_gone(self) -> bool:
        """Return True if the session ended because the backend disappeared."""
        return self._backend_gone

    def can_fire(self, event: SessionEvent) -> bool:
        """Return True if the event is valid from the current state."""
        return (self._state, event) in _TRANSITIONS

    def fire(self, event: SessionEvent, *, error: Optional[ErrorInfo] = None) -> SessionState:
        """Apply an event transition or raise ValidationError on illegal transitions."""
        key = (self._state, event)
        if key not in _TRANSITIONS:
            raise ValidationError(
                "BAD_TRANSITION",
                f"Session cannot handle {event.value} while in {self._state.value} state.",
            )
        prev_state = self._state
        next_state = _TRANSITIONS[key]
        self._state = next_state

        if event is SessionEvent.FAULT:
            self._last_error = error
        elif prev_state is SessionState.ERROR and event in (SessionEvent.RETRY, SessionEvent.CLOSED):
            self._last_error = None

        if event is SessionEvent.BACKEND_GONE:
            self._backend_gone = True
        elif event is SessionEvent.OPEN_REQUESTED:
            self._backend_gone = False

        return self._state


# PowerPoint SlideShowView.GetClickIndex sentinel returned after Previous() rewinds before
# automatic (WithPrevious / AfterPrevious) animations on a slide (observed -1 on PowerPoint 16.0;
# VBA docs also document msoClickStateBeforeAutomaticAnimations = -2 in older type libraries).
MSO_CLICK_BEFORE_AUTO_ANIMATIONS: int = -1


@dataclass(frozen=True)
class NavSnapshot:
    """Point-in-time navigation state reported by the presentation backend."""

    slide: int
    slide_count: int
    click_index: Optional[int]
    click_count: Optional[int]
    running: bool = True
    end_of_show: bool = False


class NavOutcome(str, Enum):
    """Observed outcome of a navigation request."""

    BUILD_ADVANCED = "build_advanced"
    SLIDE_ADVANCED = "slide_advanced"
    END_OF_SHOW = "end_of_show"
    BUILD_BACK = "build_back"
    SLIDE_BACK = "slide_back"
    SLIDE_RESTARTED = "slide_restarted"
    UNCHANGED_AT_BOUNDARY = "unchanged_at_boundary"
    NO_RESPONSE = "no_response"
    SHOW_GONE = "show_gone"


def classify_navigation(
    direction: str, before: NavSnapshot, after: Optional[NavSnapshot]
) -> NavOutcome:
    """Classify an observed navigation transition from before and after snapshots."""
    if direction not in ("next", "previous"):
        raise ValidationError(
            "INVALID_DIRECTION",
            f"Navigation direction '{direction}' is not valid; expected 'next' or 'previous'.",
        )
    if after is None:
        return NavOutcome.SHOW_GONE

    if direction == "next":
        if after.end_of_show or (
            before.running
            and not after.running
            and (before.end_of_show or before.slide >= max(1, before.slide_count))
        ):
            return NavOutcome.END_OF_SHOW
        if after.slide > before.slide:
            return NavOutcome.SLIDE_ADVANCED
        if (
            after.slide == before.slide
            and before.click_index is not None
            and after.click_index is not None
            and after.click_index > before.click_index
        ):
            return NavOutcome.BUILD_ADVANCED
        if _static_unchanged(before, after):
            return NavOutcome.UNCHANGED_AT_BOUNDARY
        return NavOutcome.NO_RESPONSE

    if before.end_of_show and not after.end_of_show:
        return NavOutcome.SLIDE_BACK
    if after.slide < before.slide:
        return NavOutcome.SLIDE_BACK
    if after.slide == before.slide and before.click_index is not None and after.click_index is not None:
        # Assumption (R-020): a drop of >1 back to <=0 means slide restart; a drop of 1 (including
        # 0 -> msoClickStateBeforeAutomaticAnimations) means one build/auto-animation step back.
        if before.click_index > 0 and after.click_index <= 0 and (before.click_index - after.click_index) > 1:
            return NavOutcome.SLIDE_RESTARTED
        if after.click_index < before.click_index:
            return NavOutcome.BUILD_BACK
        if before.slide == 1 and before.click_index <= 0 and after.click_index <= 0:
            return NavOutcome.UNCHANGED_AT_BOUNDARY
    if _static_unchanged(before, after):
        return NavOutcome.UNCHANGED_AT_BOUNDARY
    return NavOutcome.NO_RESPONSE


def _static_unchanged(before: NavSnapshot, after: NavSnapshot) -> bool:
    """A build-less (static/outline/PDF) backend answers synchronously: if nothing moved,
    the request hit the first/last (or first/last visible) slide. That is a boundary, not
    an unresponsive PowerPoint, and must not lock navigation."""
    return (
        before.click_index is None
        and after.click_index is None
        and after.slide == before.slide
        and after.end_of_show == before.end_of_show
    )


def step_label(
    snap: Optional[NavSnapshot], *, steps_supported: bool, no_response: bool = False
) -> str:
    """Format the primary step and slide label without inventing unknown counts."""
    if no_response:
        return "No response from PowerPoint"
    if snap is None:
        return ""
    if snap.end_of_show:
        return "End of show"
    if not steps_supported or snap.click_count is None:
        return f"Slide {snap.slide} of {snap.slide_count}"
    if snap.click_index is not None and snap.click_index < 0:
        return f"Before auto animations · Slide {snap.slide} of {snap.slide_count}"
    if snap.click_count == 0:
        return f"Slide {snap.slide} of {snap.slide_count} · No builds on this slide"
    if snap.click_index is None:
        return f"Slide {snap.slide} of {snap.slide_count}"
    return (
        f"Step {snap.click_index + 1} of {snap.click_count + 1}"
        f" · Slide {snap.slide} of {snap.slide_count}"
    )


def status_bar_text(snap: Optional[NavSnapshot], *, steps_supported: bool) -> str:
    """Format the compact status-bar position text without inventing unknown counts."""
    if snap is None:
        return ""
    if snap.end_of_show:
        return "End of show"
    if (
        steps_supported
        and snap.click_count is not None
        and snap.click_index is not None
        and snap.click_index < 0
    ):
        return f"Pre-auto · Slide {snap.slide}/{snap.slide_count}"
    if (
        not steps_supported
        or snap.click_count is None
        or snap.click_count == 0
        or snap.click_index is None
    ):
        return f"Slide {snap.slide}/{snap.slide_count}"
    return f"Step {snap.click_index + 1}/{snap.click_count + 1} · Slide {snap.slide}/{snap.slide_count}"


class NavigationGate:
    """Coalescing gate that ignores repeated navigation clicks while one is in flight."""

    def __init__(self, clock: Clock, timeout_s: float = 1.5) -> None:
        """Initialize the gate with an injected clock and expiry timeout."""
        if timeout_s <= 0:
            raise ValidationError("INVALID_TIMEOUT", "Navigation gate timeout must be positive.")
        self._clock = clock
        self._timeout_s = float(timeout_s)
        self._started_at: Optional[float] = None

    @property
    def in_flight(self) -> bool:
        """Return True while a navigation is active and has not expired."""
        if self._started_at is None:
            return False
        if self._clock.monotonic() - self._started_at >= self._timeout_s:
            # Expire automatically so a lost reply cannot wedge navigation.
            self._started_at = None
            return False
        return True

    def begin(self) -> bool:
        """Acquire the gate if idle or expired; return False if already in flight."""
        if self.in_flight:
            return False
        self._started_at = self._clock.monotonic()
        return True

    def complete(self) -> None:
        """Release the gate once a navigation reply has been processed."""
        self._started_at = None


def step_moves(current: Optional[int], target: int, count: Optional[int]) -> Tuple[str, int]:
    """P3-29: how to reach build step ``target`` (0 = slide start) on the current slide by
    single steps. Returns ("next" | "previous" | "", n). Unknown state or an out-of-range
    target gives ("", 0) so nothing moves."""
    if current is None or not count or not 0 <= int(target) <= int(count):
        return "", 0
    delta = int(target) - max(0, min(int(current), int(count)))
    if delta > 0:
        return "next", delta
    if delta < 0:
        return "previous", -delta
    return "", 0
