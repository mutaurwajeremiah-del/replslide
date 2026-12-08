from __future__ import annotations

from datetime import datetime

import pytest

from application.presenter_timer import PresenterTimer, format_clock
from contracts.enums import TimerMode
from contracts.errors import ValidationError
from contracts.testing import FakeClock
from contracts.view_states import TimerState


class MonotonicOnlyClock:
    """Fails the test if the timer ever reads wall time."""

    def __init__(self) -> None:
        self.now = 500.0

    def monotonic(self) -> float:
        return self.now

    def utc_now(self) -> datetime:
        raise AssertionError("PresenterTimer must not read wall-clock time")


def test_new_timer_is_idle() -> None:
    timer = PresenterTimer(FakeClock())
    assert timer.elapsed_s() == 0.0
    assert timer.remaining_s() is None
    assert timer.state() == TimerState(TimerMode.ELAPSED, 0.0, None, False)


def test_start_pause_resume_accumulates() -> None:
    clock = FakeClock()
    timer = PresenterTimer(clock)
    timer.start()
    clock.advance(10.0)
    assert timer.elapsed_s() == 10.0
    timer.pause()
    clock.advance(5.0)  # paused time is not counted
    assert timer.elapsed_s() == 10.0
    timer.start()
    clock.advance(2.5)
    assert timer.elapsed_s() == 12.5
    assert timer.state().running is True
    timer.pause()
    assert timer.state().running is False
    assert timer.state().elapsed_s == 12.5


def test_start_when_running_and_pause_when_paused_are_no_ops() -> None:
    clock = FakeClock()
    timer = PresenterTimer(clock)
    timer.pause()
    assert timer.elapsed_s() == 0.0
    timer.start()
    clock.advance(3.0)
    timer.start()  # must not restart the interval
    clock.advance(3.0)
    assert timer.elapsed_s() == 6.0


def test_toggle_starts_and_pauses() -> None:
    clock = FakeClock()
    timer = PresenterTimer(clock)
    timer.toggle()
    clock.advance(4.0)
    assert timer.state().running is True
    timer.toggle()
    clock.advance(4.0)
    assert timer.state().running is False
    assert timer.elapsed_s() == 4.0


def test_reset_zeroes_and_pauses() -> None:
    clock = FakeClock()
    timer = PresenterTimer(clock)
    timer.start()
    clock.advance(30.0)
    timer.reset()
    assert timer.elapsed_s() == 0.0
    assert timer.state().running is False
    clock.advance(10.0)
    assert timer.elapsed_s() == 0.0
    timer.start()
    clock.advance(1.0)
    assert timer.elapsed_s() == 1.0


def test_countdown_remaining_and_overrun() -> None:
    clock = FakeClock()
    timer = PresenterTimer(clock, mode=TimerMode.COUNTDOWN, target_s=60.0)
    assert timer.remaining_s() == 60.0
    timer.start()
    clock.advance(45.0)
    assert timer.remaining_s() == 15.0
    clock.advance(30.0)
    assert timer.remaining_s() == -15.0  # negative = overrun
    state = timer.state()
    assert state.mode is TimerMode.COUNTDOWN
    assert state.target_s == 60.0 and state.elapsed_s == 75.0


def test_countdown_without_target_has_no_remaining() -> None:
    timer = PresenterTimer(FakeClock(), mode=TimerMode.COUNTDOWN)
    assert timer.remaining_s() is None
    timer.set_target(120.0)
    assert timer.remaining_s() == 120.0
    timer.set_target(None)
    assert timer.remaining_s() is None


def test_set_mode_keeps_elapsed() -> None:
    clock = FakeClock()
    timer = PresenterTimer(clock, target_s=100.0)
    timer.start()
    clock.advance(20.0)
    timer.set_mode(TimerMode.COUNTDOWN)
    assert timer.state().mode is TimerMode.COUNTDOWN
    assert timer.elapsed_s() == 20.0
    assert timer.remaining_s() == 80.0


def test_bad_targets_are_rejected() -> None:
    with pytest.raises(ValidationError) as exc:
        PresenterTimer(FakeClock(), target_s=-1.0)
    assert exc.value.info.code == "BAD_TIMER_TARGET"
    timer = PresenterTimer(FakeClock())
    with pytest.raises(ValidationError):
        timer.set_target(float("nan"))
    with pytest.raises(ValidationError):
        timer.set_target(float("inf"))
    timer.set_target(0.0)  # zero is allowed
    assert timer.remaining_s() == 0.0


def test_uses_monotonic_time_only() -> None:
    clock = MonotonicOnlyClock()
    timer = PresenterTimer(clock, target_s=10.0)
    timer.start()
    clock.now += 4.0
    assert timer.elapsed_s() == 4.0
    timer.pause()
    assert timer.state().elapsed_s == 4.0
    assert timer.remaining_s() == 6.0


def test_wall_clock_jump_does_not_move_elapsed() -> None:
    clock = FakeClock()
    timer = PresenterTimer(clock)
    timer.start()
    clock.advance(5.0)
    clock._utc = datetime(2030, 1, 1, tzinfo=clock._utc.tzinfo)  # simulate the user changing the system time
    assert timer.elapsed_s() == 5.0


def test_format_clock_matrix() -> None:
    cases = [
        (0, "00:00"),
        (5, "00:05"),
        (59.9, "00:59"),
        (60, "01:00"),
        (303, "05:03"),
        (303.99, "05:03"),
        (3599, "59:59"),
        (3600, "1:00:00"),
        (3723, "1:02:03"),
        (36000, "10:00:00"),
        (-12, "-00:12"),
        (-12.9, "-00:12"),
        (-3723, "-1:02:03"),
        (-0.4, "00:00"),
        (-0.0, "00:00"),
    ]
    for seconds, expected in cases:
        assert format_clock(seconds) == expected, seconds


def test_format_clock_non_finite() -> None:
    assert format_clock(float("nan")) == "--:--"
    assert format_clock(float("inf")) == "--:--"
