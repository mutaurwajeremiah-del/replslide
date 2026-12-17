"""P1-2: Qt-free presenter logic (pacing, next peek, notes, screen choice)."""
from __future__ import annotations

from application.presenter_view import (
    PacingLevel,
    ScreenInfo,
    choose_presenter_screen,
    next_peek,
    pacing,
    private_notes,
    slide_picture_peek,
    slide_section,
)
from contracts.view_states import PresentationViewState, SlideSummary, TimerState


def test_pacing_thresholds() -> None:
    assert pacing(TimerState(elapsed_s=10)).level is PacingLevel.NONE
    t = 50 * 60.0
    assert pacing(TimerState(elapsed_s=0, target_s=t)).level is PacingLevel.OK
    assert pacing(TimerState(elapsed_s=t - 301, target_s=t)).level is PacingLevel.OK
    assert pacing(TimerState(elapsed_s=t - 300, target_s=t)).level is PacingLevel.AMBER
    assert pacing(TimerState(elapsed_s=t - 61, target_s=t)).level is PacingLevel.AMBER
    assert pacing(TimerState(elapsed_s=t - 60, target_s=t)).level is PacingLevel.RED
    over = pacing(TimerState(elapsed_s=t + 30, target_s=t))
    assert over.level is PacingLevel.RED and over.remaining_s == -30 and over.fraction == 1.0


def _state(**kw) -> PresentationViewState:
    slides = (
        SlideSummary(1, "Intro"), SlideSummary(2, "Loops", build_steps=2),
        SlideSummary(3, "Hidden", hidden=True), SlideSummary(4, "Wrap-up"),
    )
    base = dict(deck_name="d.pptx", slide_index=2, slide_count=4, slides=slides)
    base.update(kw)
    return PresentationViewState(**base)


def test_next_peek_prefers_next_build_then_next_visible_slide() -> None:
    st = _state(step_index=0, step_count=2)
    assert next_peek(st).caption == "Next: build 1 of 2"
    assert slide_picture_peek(st).caption == "Slide 2 of 4 · build 0 of 2"
    st2 = _state(step_index=2, step_count=2)
    nxt = next_peek(st2)
    assert (nxt.slide, nxt.title, nxt.caption) == (4, "Wrap-up", "Next: slide 4")  # skips hidden 3
    assert next_peek(_state(slide_index=4)).caption == "End of show"
    assert next_peek(_state(slide_index=0)) is None


def test_static_backend_without_summaries_still_peeks() -> None:
    st = PresentationViewState(deck_name="d", slide_index=1, slide_count=3)
    assert next_peek(st).slide == 2


def test_private_notes_section_then_speaker_notes() -> None:
    md = "# Lecture\nintro\n## Slide 2\nAsk about **off-by-one**.\n## Slide 3 — loops\nDemo.\n"
    assert slide_section(md, 2) == "Ask about **off-by-one**."
    assert slide_section(md, 3) == "Demo."
    assert slide_section(md, 9) is None
    assert private_notes(md, _state()) == "Ask about **off-by-one**."
    assert private_notes("", _state(current_notes="Speaker note")) == "Speaker note"


def test_presenter_screen_choice() -> None:
    laptop = ScreenInfo("laptop", True, (0, 0, 1920, 1080))
    proj = ScreenInfo("proj", False, (1920, 0, 1280, 720))
    assert choose_presenter_screen([laptop], "laptop") is None  # single display
    assert choose_presenter_screen([laptop, proj], "proj") == laptop
    assert choose_presenter_screen([laptop, proj], "laptop") == proj
    assert choose_presenter_screen([laptop, proj], "gone") is None  # projector unplugged
    assert choose_presenter_screen([laptop, proj], None) is None
