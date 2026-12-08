from __future__ import annotations

# NOTE: In the "powerpoint_closed" scenario with gone_after_calls=None, open_deck and start_show succeed (2 calls) before COM_BACKEND_GONE is raised.
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional, Sequence, Tuple

from contracts.enums import BackendMode, BlankKind, CapabilityName, CapabilityStatus
from contracts.errors import ComBackendError, MissingDependencyError, ValidationError
from contracts.ports import Clock
from contracts.view_states import Capability
from domain.presentation_state import NavSnapshot
from infrastructure.powerpoint.backend import DeckInfo, PresentationBackend, ShowInfo

SCENARIOS: Tuple[str, ...] = (
    "all_ok",
    "no_powerpoint",
    "powerpoint_closed",
    "chained_effects",
    "auto_advance",
    "busy",
    "hidden_slide",
)

_STEP_CAPABILITIES = frozenset(
    {
        CapabilityName.ANIMATION_STEP_FORWARD,
        CapabilityName.ANIMATION_STEP_BACKWARD,
        CapabilityName.STEP_COUNT,
    }
)

# Valid 1x1 transparent PNG bytes literal for deterministic offline thumbnail generation.
_TINY_PNG: bytes = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


@dataclass(frozen=True)
class FakeSlide:
    """Scripted slide definition for FakePresentationBackend."""

    clicks: int = 0
    hidden: bool = False
    has_media: bool = False
    timed_advance: bool = False
    interactive_triggers: bool = False
    auto_animations: bool = False
    notes: str = ""


@dataclass(frozen=True)
class FakeDeck:
    """Scripted presentation deck definition for FakePresentationBackend."""

    slides: Sequence[FakeSlide]
    title: str = "Sample deck"


def _default_deck_for_scenario(scenario: str) -> FakeDeck:
    if scenario == "chained_effects":
        return FakeDeck(
            title="Chained effects deck",
            slides=(
                FakeSlide(clicks=0, notes="Intro"),
                FakeSlide(clicks=5, notes="Chained builds"),
                FakeSlide(clicks=0, notes="Summary"),
            ),
        )
    if scenario == "auto_advance":
        return FakeDeck(
            title="Auto-advance deck",
            slides=(
                FakeSlide(clicks=0, timed_advance=True, notes="Timed slide"),
                FakeSlide(clicks=1, notes="Follow-up"),
                FakeSlide(clicks=0, notes="End"),
            ),
        )
    if scenario == "hidden_slide":
        return FakeDeck(
            title="Hidden slide deck",
            slides=(
                FakeSlide(clicks=0, notes="Visible 1"),
                FakeSlide(clicks=0, hidden=True, notes="Hidden 2"),
                FakeSlide(clicks=0, notes="Visible 3"),
            ),
        )
    clicks_pattern = (0, 2, 3, 0, 1, 0, 2, 0, 1, 0, 2, 0)
    slides = tuple(
        FakeSlide(
            clicks=clicks,
            hidden=(idx == 6),
            has_media=(idx == 4),
            notes=f"Notes for slide {idx}",
        )
        for idx, clicks in enumerate(clicks_pattern, start=1)
    )
    return FakeDeck(slides=slides, title="Sample deck")


class FakePresentationBackend:
    """Deterministic scripted PresentationBackend for tests and demo mode."""

    def __init__(
        self,
        scenario: str = "all_ok",
        deck: Optional[FakeDeck] = None,
        *,
        clock: Optional[Clock] = None,
        previous_semantics: str = "build",
        mode: BackendMode = BackendMode.COM_LIVE,
        gone_after_calls: Optional[int] = None,
        end_with_black_slide: bool = True,
    ) -> None:
        """Create a deterministic fake backend configured for a scenario and semantics."""
        if scenario not in SCENARIOS:
            raise ValidationError(
                "UNKNOWN_SCENARIO",
                f"Unknown fake backend scenario '{scenario}'.",
            )
        if previous_semantics not in ("build", "restart", "slide"):
            raise ValidationError(
                "INVALID_PREVIOUS_SEMANTICS",
                f"Invalid previous_semantics '{previous_semantics}'.",
            )
        self._scenario = scenario
        self._deck = deck if deck is not None else _default_deck_for_scenario(scenario)
        self._clock = clock
        self._previous_semantics = previous_semantics
        self._mode = mode
        self._end_with_black_slide = bool(end_with_black_slide)
        if gone_after_calls is not None:
            self._gone_after_calls: Optional[int] = gone_after_calls
        elif scenario == "powerpoint_closed":
            self._gone_after_calls = 2
        else:
            self._gone_after_calls = None

        self._call_count = 0
        self._busy_raised = False
        self._auto_advance_stalled_slides: set[int] = set()
        self._deck_open = False
        self._running = False
        self._slide = 1
        self._click_index = 0
        self._blank = BlankKind.NONE
        self._end_of_show = False

    @property
    def mode(self) -> BackendMode:
        """Return the configured BackendMode."""
        return self._mode

    def _check_faults(self) -> None:
        if self._gone_after_calls is not None and self._call_count >= self._gone_after_calls:
            raise ComBackendError(
                "COM_BACKEND_GONE",
                "The PowerPoint show was closed.",
                "restart",
            )
        if self._scenario == "busy" and not self._busy_raised:
            self._busy_raised = True
            raise ComBackendError(
                "COM_BUSY",
                "PowerPoint is busy (a dialog may be open).",
                "retry",
            )
        self._call_count += 1

    def _first_visible_slide(self) -> int:
        for idx, slide in enumerate(self._deck.slides, start=1):
            if not slide.hidden:
                return idx
        return 1

    def _last_visible_slide(self) -> int:
        for idx in range(len(self._deck.slides), 0, -1):
            if not self._deck.slides[idx - 1].hidden:
                return idx
        return len(self._deck.slides)

    def _next_visible_slide(self, current: int) -> Optional[int]:
        for idx in range(current + 1, len(self._deck.slides) + 1):
            if not self._deck.slides[idx - 1].hidden:
                return idx
        return None

    def _prev_visible_slide(self, current: int) -> Optional[int]:
        for idx in range(current - 1, 0, -1):
            if not self._deck.slides[idx - 1].hidden:
                return idx
        return None

    def open_deck(self, path: Path) -> DeckInfo:
        """Open the scripted deck and return its metadata."""
        if self._scenario == "no_powerpoint":
            raise MissingDependencyError(
                "NO_POWERPOINT",
                "Microsoft PowerPoint isn't installed on this machine.",
            )
        self._check_faults()
        self._deck_open = True
        self._running = False
        self._end_of_show = False
        self._auto_advance_stalled_slides.clear()

        hidden = tuple(i for i, s in enumerate(self._deck.slides, start=1) if s.hidden)
        media = tuple(i for i, s in enumerate(self._deck.slides, start=1) if s.has_media)
        timed = tuple(i for i, s in enumerate(self._deck.slides, start=1) if s.timed_advance)
        triggers = tuple(
            i for i, s in enumerate(self._deck.slides, start=1) if s.interactive_triggers
        )
        return DeckInfo(
            slide_count=len(self._deck.slides),
            title=self._deck.title or path.stem,
            hidden_slides=hidden,
            slides_with_media=media,
            slides_with_timed_advance=timed,
            slides_with_interactive_triggers=triggers,
        )

    def start_show(self, *, from_slide: Optional[int], windowed: bool) -> ShowInfo:
        """Start the scripted slide show from the requested or first visible slide."""
        self._check_faults()
        count = len(self._deck.slides)
        if count == 0:
            raise ValidationError("EMPTY_DECK", "Presentation deck has no slides.")
        if from_slide is not None:
            if not (1 <= from_slide <= count):
                raise ValidationError("INVALID_SLIDE", f"Slide {from_slide} is out of range.")
            self._slide = from_slide
        else:
            self._slide = self._first_visible_slide()
        self._click_index = 0
        self._blank = BlankKind.NONE
        self._end_of_show = False
        self._running = True
        self._auto_advance_stalled_slides.clear()
        return ShowInfo(
            slide_count=count,
            window_handle=self.window_handle(),
            applied_settings={
                "windowed": "true" if windowed else "false",
                "scenario": self._scenario,
            },
        )

    def read_state(self) -> NavSnapshot:
        """Return the current navigation snapshot."""
        self._check_faults()
        current_slide = self._deck.slides[self._slide - 1]
        return NavSnapshot(
            slide=self._slide,
            slide_count=len(self._deck.slides),
            click_index=self._click_index,
            click_count=current_slide.clicks,
            running=self._running,
            end_of_show=self._end_of_show,
        )

    def next(self) -> None:
        """Advance one build or move to the next non-hidden slide (closing show after end)."""
        self._check_faults()
        if not self._running:
            return
        if self._end_of_show:
            # Matches real PowerPoint 16.0: advancing on ppSlideShowDone (state=5) exits the show.
            self._running = False
            self._end_of_show = False
            return
        current = self._deck.slides[self._slide - 1]
        if (
            self._scenario == "auto_advance"
            and current.timed_advance
            and self._slide not in self._auto_advance_stalled_slides
        ):
            # Model a single unacknowledged next() on a timed slide.
            self._auto_advance_stalled_slides.add(self._slide)
            return

        if self._click_index < current.clicks:
            self._click_index += 1
            return

        next_slide = self._next_visible_slide(self._slide)
        if next_slide is not None:
            self._slide = next_slide
            self._click_index = 0
        elif self._end_with_black_slide:
            self._end_of_show = True
        else:
            # When PowerPoint's "End with black slide" is disabled, Next on last slide exits immediately.
            self._running = False
            self._end_of_show = False

    def previous(self) -> None:
        """Move back according to the configured previous_semantics."""
        self._check_faults()
        if self._end_of_show:
            self._end_of_show = False
            return

        current = self._deck.slides[self._slide - 1]
        if self._previous_semantics == "build":
            if self._click_index > 0:
                self._click_index -= 1
                return
            if self._click_index == 0 and current.auto_animations:
                # Matches PowerPoint GetClickIndex -> msoClickStateBeforeAutomaticAnimations (-1).
                self._click_index = -1
                return
            prev_slide = self._prev_visible_slide(self._slide)
            if prev_slide is not None:
                self._slide = prev_slide
                self._click_index = self._deck.slides[prev_slide - 1].clicks
            return

        if self._previous_semantics == "restart":
            if self._click_index > 0:
                self._click_index = 0
                return
            prev_slide = self._prev_visible_slide(self._slide)
            if prev_slide is not None:
                self._slide = prev_slide
                self._click_index = 0
            return

        prev_slide = self._prev_visible_slide(self._slide)
        if prev_slide is not None:
            self._slide = prev_slide
            self._click_index = 0
        else:
            self._click_index = 0

    def goto(self, slide: int) -> None:
        """Jump directly to a 1-based slide index, including hidden slides."""
        self._check_faults()
        if not (1 <= slide <= len(self._deck.slides)):
            raise ValidationError("INVALID_SLIDE", f"Slide {slide} is out of range.")
        self._slide = slide
        self._click_index = 0
        self._end_of_show = False

    def first(self) -> None:
        """Jump to the first non-hidden slide."""
        self._check_faults()
        self._slide = self._first_visible_slide()
        self._click_index = 0
        self._end_of_show = False

    def last(self) -> None:
        """Jump to the last non-hidden slide."""
        self._check_faults()
        self._slide = self._last_visible_slide()
        self._click_index = 0
        self._end_of_show = False

    def set_blank(self, kind: BlankKind) -> None:
        """Set or clear the simulated blank screen state."""
        self._check_faults()
        self._blank = kind

    def end_show(self) -> None:
        """End the active slide show while keeping the deck open."""
        self._check_faults()
        self._running = False
        self._end_of_show = False

    def close_deck(self) -> None:
        """Close the scripted deck."""
        self._check_faults()
        self._running = False
        self._deck_open = False
        self._end_of_show = False

    def window_handle(self) -> Optional[int]:
        """Return a synthetic window handle while running in COM_LIVE mode."""
        if self._running and self._mode is BackendMode.COM_LIVE:
            return 1001
        return None

    def thumbnail(self, slide: int, width: int, height: int, dest: Path) -> Path:
        """Write a valid minimal PNG to dest and return its path."""
        self._check_faults()
        if not (1 <= slide <= len(self._deck.slides)):
            raise ValidationError("INVALID_SLIDE", f"Slide {slide} is out of range.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(_TINY_PNG)
        return dest

    def speaker_notes(self, slide: int) -> Optional[str]:
        """Return speaker notes for the 1-based slide, or None when empty."""
        self._check_faults()
        if not (1 <= slide <= len(self._deck.slides)):
            raise ValidationError("INVALID_SLIDE", f"Slide {slide} is out of range.")
        notes = self._deck.slides[slide - 1].notes
        return notes if notes else None

    def capabilities(self) -> Mapping[str, Capability]:
        """Return capabilities supported by this fake backend configuration."""
        if self._mode is BackendMode.COM_LIVE:
            return {cap.value: Capability(CapabilityStatus.SUPPORTED) for cap in CapabilityName}
        result: dict[str, Capability] = {}
        for cap in CapabilityName:
            if cap in _STEP_CAPABILITIES:
                result[cap.value] = Capability(
                    CapabilityStatus.UNSUPPORTED,
                    "Animation steps aren't available in this mode.",
                )
            else:
                result[cap.value] = Capability(CapabilityStatus.SUPPORTED)
        return result

    def shutdown(self) -> None:
        """Idempotently stop the fake backend without raising."""
        self._running = False
        self._deck_open = False
        self._end_of_show = False
