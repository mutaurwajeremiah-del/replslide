from __future__ import annotations

import pytest

from contracts.enums import ErrorClass, SessionState
from contracts.errors import ErrorInfo, ValidationError
from contracts.testing import FakeClock
from domain.presentation_state import (
    NavOutcome,
    NavSnapshot,
    NavigationGate,
    SessionEvent,
    SessionMachine,
    classify_navigation,
    status_bar_text,
    step_label,
)


def _sample_error() -> ErrorInfo:
    return ErrorInfo(ErrorClass.COM_BACKEND, "COM_CALL_FAILED", "PowerPoint failed.")


@pytest.mark.parametrize(
    ("start", "event", "expected"),
    [
        (SessionState.CLOSED, SessionEvent.OPEN_REQUESTED, SessionState.OPENING),
        (SessionState.OPENING, SessionEvent.OPENED, SessionState.READY),
        (SessionState.READY, SessionEvent.STARTED, SessionState.RUNNING),
        (SessionState.RUNNING, SessionEvent.END_SHOW, SessionState.CLOSING),
        (SessionState.CLOSING, SessionEvent.SHOW_CLOSED, SessionState.READY),
        (SessionState.READY, SessionEvent.CLOSE_DECK, SessionState.CLOSING),
        (SessionState.RUNNING, SessionEvent.CLOSE_DECK, SessionState.CLOSING),
        (SessionState.CLOSING, SessionEvent.CLOSED, SessionState.CLOSED),
        (SessionState.OPENING, SessionEvent.FAULT, SessionState.ERROR),
        (SessionState.READY, SessionEvent.FAULT, SessionState.ERROR),
        (SessionState.RUNNING, SessionEvent.FAULT, SessionState.ERROR),
        (SessionState.CLOSING, SessionEvent.FAULT, SessionState.ERROR),
        (SessionState.ERROR, SessionEvent.FAULT, SessionState.ERROR),
        (SessionState.ERROR, SessionEvent.RETRY, SessionState.CLOSED),
        (SessionState.ERROR, SessionEvent.CLOSED, SessionState.CLOSED),
        (SessionState.OPENING, SessionEvent.BACKEND_GONE, SessionState.CLOSED),
        (SessionState.READY, SessionEvent.BACKEND_GONE, SessionState.CLOSED),
        (SessionState.RUNNING, SessionEvent.BACKEND_GONE, SessionState.CLOSED),
        (SessionState.CLOSING, SessionEvent.BACKEND_GONE, SessionState.CLOSED),
    ],
)
def test_session_machine_legal_transitions(
    start: SessionState, event: SessionEvent, expected: SessionState
) -> None:
    machine = SessionMachine(initial=start)
    assert machine.can_fire(event) is True
    assert machine.fire(event) == expected
    assert machine.state == expected


@pytest.mark.parametrize(
    ("start", "event"),
    [
        (SessionState.CLOSED, SessionEvent.STARTED),
        (SessionState.CLOSED, SessionEvent.FAULT),
        (SessionState.CLOSED, SessionEvent.BACKEND_GONE),
        (SessionState.OPENING, SessionEvent.STARTED),
        (SessionState.READY, SessionEvent.END_SHOW),
        (SessionState.RUNNING, SessionEvent.OPEN_REQUESTED),
        (SessionState.ERROR, SessionEvent.OPEN_REQUESTED),
        (SessionState.ERROR, SessionEvent.BACKEND_GONE),
    ],
)
def test_session_machine_illegal_transitions(start: SessionState, event: SessionEvent) -> None:
    machine = SessionMachine(initial=start)
    assert machine.can_fire(event) is False
    with pytest.raises(ValidationError) as exc_info:
        machine.fire(event)
    assert exc_info.value.info.code == "BAD_TRANSITION"


def test_session_machine_error_and_backend_gone_flags() -> None:
    err = _sample_error()
    machine = SessionMachine(initial=SessionState.RUNNING)
    machine.fire(SessionEvent.FAULT, error=err)
    assert machine.last_error == err

    machine.fire(SessionEvent.RETRY)
    assert machine.last_error is None
    assert machine.state == SessionState.CLOSED

    machine.fire(SessionEvent.OPEN_REQUESTED)
    machine.fire(SessionEvent.BACKEND_GONE)
    assert machine.state == SessionState.CLOSED
    assert machine.backend_gone is True

    machine.fire(SessionEvent.OPEN_REQUESTED)
    assert machine.backend_gone is False


def test_classify_navigation_next() -> None:
    before = NavSnapshot(slide=2, slide_count=5, click_index=1, click_count=3)
    assert (
        classify_navigation("next", before, NavSnapshot(2, 5, 2, 3))
        is NavOutcome.BUILD_ADVANCED
    )
    assert (
        classify_navigation("next", before, NavSnapshot(3, 5, 0, 1))
        is NavOutcome.SLIDE_ADVANCED
    )
    assert (
        classify_navigation("next", before, NavSnapshot(5, 5, 0, 0, end_of_show=True))
        is NavOutcome.END_OF_SHOW
    )
    assert classify_navigation("next", before, before) is NavOutcome.NO_RESPONSE
    assert (
        classify_navigation("next", before, NavSnapshot(2, 5, None, None))
        is NavOutcome.NO_RESPONSE
    )
    assert classify_navigation("next", before, None) is NavOutcome.SHOW_GONE


def test_classify_navigation_previous() -> None:
    before = NavSnapshot(slide=3, slide_count=5, click_index=2, click_count=3)
    assert (
        classify_navigation("previous", before, NavSnapshot(2, 5, 1, 1))
        is NavOutcome.SLIDE_BACK
    )
    assert (
        classify_navigation("previous", before, NavSnapshot(3, 5, 1, 3))
        is NavOutcome.BUILD_BACK
    )
    assert (
        classify_navigation("previous", before, NavSnapshot(3, 5, 0, 3))
        is NavOutcome.SLIDE_RESTARTED
    )
    # A drop of exactly 1 to click 0 is classified as BUILD_BACK (R-020).
    one_click = NavSnapshot(slide=3, slide_count=5, click_index=1, click_count=3)
    assert (
        classify_navigation("previous", one_click, NavSnapshot(3, 5, 0, 3))
        is NavOutcome.BUILD_BACK
    )
    start_of_deck = NavSnapshot(slide=1, slide_count=5, click_index=0, click_count=2)
    assert (
        classify_navigation("previous", start_of_deck, start_of_deck)
        is NavOutcome.UNCHANGED_AT_BOUNDARY
    )
    assert classify_navigation("previous", before, before) is NavOutcome.NO_RESPONSE
    assert classify_navigation("previous", before, None) is NavOutcome.SHOW_GONE


def test_mso_click_state_before_auto_animations_and_last_slide_exit() -> None:
    # Microsoft Learn GetClickIndex + observed PowerPoint 16.0: Previous() on auto-animated
    # slide returns click_index = -1 (or -2 in older MsoClickState docs).
    at_auto = NavSnapshot(slide=1, slide_count=3, click_index=0, click_count=1)
    two_clicks = NavSnapshot(slide=1, slide_count=3, click_index=2, click_count=3)
    before_auto = NavSnapshot(slide=1, slide_count=3, click_index=-1, click_count=1)
    before_auto_vba = NavSnapshot(slide=1, slide_count=3, click_index=-2, click_count=1)

    assert classify_navigation("previous", at_auto, before_auto) is NavOutcome.BUILD_BACK
    assert classify_navigation("previous", at_auto, before_auto_vba) is NavOutcome.BUILD_BACK
    assert classify_navigation("previous", two_clicks, before_auto) is NavOutcome.SLIDE_RESTARTED
    assert classify_navigation("previous", before_auto, before_auto) is NavOutcome.UNCHANGED_AT_BOUNDARY
    assert classify_navigation("next", before_auto, at_auto) is NavOutcome.BUILD_ADVANCED

    assert "Before auto animations" in step_label(before_auto, steps_supported=True)
    assert "Pre-auto" in status_bar_text(before_auto, steps_supported=True)

    # Next on last slide when show exits directly (running -> False) classifies as END_OF_SHOW
    last = NavSnapshot(slide=3, slide_count=3, click_index=0, click_count=0, running=True)
    exited = NavSnapshot(slide=3, slide_count=3, click_index=None, click_count=None, running=False)
    assert classify_navigation("next", last, exited) is NavOutcome.END_OF_SHOW


def test_step_label_and_status_bar_text_all_branches() -> None:
    assert step_label(None, steps_supported=True) == ""
    assert (
        step_label(NavSnapshot(3, 12, 1, 3), steps_supported=True, no_response=True)
        == "No response from PowerPoint"
    )
    assert (
        step_label(NavSnapshot(12, 12, 0, 0, end_of_show=True), steps_supported=True)
        == "End of show"
    )
    assert (
        step_label(NavSnapshot(3, 12, 1, 3), steps_supported=False)
        == "Slide 3 of 12"
    )
    assert (
        step_label(NavSnapshot(3, 12, None, None), steps_supported=True)
        == "Slide 3 of 12"
    )
    assert (
        step_label(NavSnapshot(3, 12, 0, 0), steps_supported=True)
        == "Slide 3 of 12 · No builds on this slide"
    )
    assert (
        step_label(NavSnapshot(3, 12, 1, 3), steps_supported=True)
        == "Step 2 of 4 · Slide 3 of 12"
    )
    assert (
        step_label(NavSnapshot(3, 12, None, 3), steps_supported=True)
        == "Slide 3 of 12"
    )

    assert status_bar_text(None, steps_supported=True) == ""
    assert (
        status_bar_text(NavSnapshot(12, 12, 0, 0, end_of_show=True), steps_supported=True)
        == "End of show"
    )
    assert (
        status_bar_text(NavSnapshot(3, 12, 1, 3), steps_supported=True)
        == "Step 2/4 · Slide 3/12"
    )
    assert (
        status_bar_text(NavSnapshot(3, 12, 0, 0), steps_supported=True)
        == "Slide 3/12"
    )
    assert (
        status_bar_text(NavSnapshot(3, 12, 1, 3), steps_supported=False)
        == "Slide 3/12"
    )


def test_navigation_gate_expiry_and_complete() -> None:
    clock = FakeClock(start_monotonic=100.0)
    gate = NavigationGate(clock, timeout_s=1.5)

    assert gate.in_flight is False
    assert gate.begin() is True
    assert gate.in_flight is True
    assert gate.begin() is False

    clock.advance(1.4)
    assert gate.in_flight is True
    assert gate.begin() is False

    clock.advance(0.1)
    assert gate.in_flight is False
    assert gate.begin() is True
    gate.complete()
    assert gate.in_flight is False
