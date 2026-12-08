from __future__ import annotations

from pathlib import Path

import pytest

from contracts.enums import BackendMode, CapabilityName, CapabilityStatus
from contracts.errors import ComBackendError, MissingDependencyError
from domain.presentation_state import NavOutcome, classify_navigation
from infrastructure.powerpoint.backend import assert_backend
from infrastructure.powerpoint.fake_backend import (
    FakeDeck,
    FakePresentationBackend,
    FakeSlide,
)


def test_assert_backend_passes() -> None:
    assert_backend(FakePresentationBackend())


def test_walk_default_deck_and_hidden_slide_skipped(tmp_path: Path) -> None:
    backend = FakePresentationBackend(scenario="all_ok")
    info = backend.open_deck(tmp_path / "demo.pptx")
    assert info.slide_count == 12
    assert 6 in info.hidden_slides
    backend.start_show(from_slide=None, windowed=True)

    visited_slides: list[int] = []
    outcomes: list[NavOutcome] = []
    for _ in range(40):
        before = backend.read_state()
        visited_slides.append(before.slide)
        backend.next()
        after = backend.read_state()
        outcome = classify_navigation("next", before, after)
        outcomes.append(outcome)
        if outcome is NavOutcome.END_OF_SHOW:
            break

    assert NavOutcome.BUILD_ADVANCED in outcomes
    assert NavOutcome.SLIDE_ADVANCED in outcomes
    assert outcomes[-1] is NavOutcome.END_OF_SHOW
    assert 6 not in visited_slides

    thumb = backend.thumbnail(1, 160, 90, tmp_path / "t1.png")
    assert thumb.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_previous_semantics_three_modes(tmp_path: Path) -> None:
    deck = FakeDeck(slides=(FakeSlide(clicks=1), FakeSlide(clicks=3)))

    build_be = FakePresentationBackend(deck=deck, previous_semantics="build")
    build_be.open_deck(tmp_path / "d.pptx")
    build_be.start_show(from_slide=2, windowed=True)
    build_be.next()
    build_be.next()
    assert build_be.read_state().click_index == 2
    build_be.previous()
    assert build_be.read_state().click_index == 1
    build_be.previous()
    assert build_be.read_state().click_index == 0
    build_be.previous()
    snap = build_be.read_state()
    assert snap.slide == 1 and snap.click_index == 1

    restart_be = FakePresentationBackend(deck=deck, previous_semantics="restart")
    restart_be.open_deck(tmp_path / "d.pptx")
    restart_be.start_show(from_slide=2, windowed=True)
    restart_be.next()
    restart_be.next()
    restart_be.previous()
    snap_r = restart_be.read_state()
    assert snap_r.slide == 2 and snap_r.click_index == 0

    slide_be = FakePresentationBackend(deck=deck, previous_semantics="slide")
    slide_be.open_deck(tmp_path / "d.pptx")
    slide_be.start_show(from_slide=2, windowed=True)
    slide_be.next()
    slide_be.previous()
    snap_s = slide_be.read_state()
    assert snap_s.slide == 1 and snap_s.click_index == 0


def test_gone_after_calls_and_no_powerpoint(tmp_path: Path) -> None:
    gone_be = FakePresentationBackend(gone_after_calls=2)
    gone_be.open_deck(tmp_path / "d.pptx")
    gone_be.start_show(from_slide=1, windowed=True)
    with pytest.raises(ComBackendError) as exc_info:
        gone_be.read_state()
    assert exc_info.value.info.code == "COM_BACKEND_GONE"
    gone_be.shutdown()

    no_ppt = FakePresentationBackend(scenario="no_powerpoint")
    with pytest.raises(MissingDependencyError) as missing_exc:
        no_ppt.open_deck(tmp_path / "d.pptx")
    assert missing_exc.value.info.code == "NO_POWERPOINT"


def test_auto_advance_models_no_response(tmp_path: Path) -> None:
    backend = FakePresentationBackend(scenario="auto_advance")
    backend.open_deck(tmp_path / "timed.pptx")
    backend.start_show(from_slide=1, windowed=True)

    before = backend.read_state()
    backend.next()
    after = backend.read_state()
    assert classify_navigation("next", before, after) is NavOutcome.NO_RESPONSE

    backend.next()
    after_second = backend.read_state()
    assert classify_navigation("next", after, after_second) is NavOutcome.SLIDE_ADVANCED

    stills = FakePresentationBackend(mode=BackendMode.COM_STILLS)
    assert (
        stills.capabilities()[CapabilityName.ANIMATION_STEP_FORWARD.value].status
        is CapabilityStatus.UNSUPPORTED
    )


def test_last_slide_next_closes_show_and_auto_animation_click_state(tmp_path: Path) -> None:
    deck = FakeDeck(
        slides=(
            FakeSlide(clicks=1, auto_animations=True),
            FakeSlide(clicks=0),
        )
    )
    be = FakePresentationBackend(deck=deck, end_with_black_slide=True)
    be.open_deck(tmp_path / "d.pptx")
    be.start_show(from_slide=1, windowed=True)

    # Previous on auto-animated slide enters msoClickStateBeforeAutomaticAnimations (-1)
    be.previous()
    assert be.read_state().click_index == -1
    be.next()
    assert be.read_state().click_index == 0

    # Advance to last slide, then Next -> end_of_show, then Next -> closes show (running=False)
    be.goto(2)
    be.next()
    assert be.read_state().end_of_show is True
    assert be.read_state().running is True
    be.next()
    assert be.read_state().running is False

    # With end_with_black_slide=False, Next on last slide closes show immediately
    be_no_black = FakePresentationBackend(deck=deck, end_with_black_slide=False)
    be_no_black.open_deck(tmp_path / "d.pptx")
    be_no_black.start_show(from_slide=2, windowed=True)
    be_no_black.next()
    assert be_no_black.read_state().running is False
