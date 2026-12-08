# NOTE: remaining_s depends only on target_s (not on mode); format_clock shows "--:--" for non-finite input and never prints "-00:00".
from __future__ import annotations

import math
from typing import Optional

from contracts.enums import TimerMode
from contracts.errors import ValidationError
from contracts.ports import Clock
from contracts.view_states import TimerState


def _check_target(target_s: Optional[float]) -> Optional[float]:
    if target_s is None:
        return None
    if not math.isfinite(target_s) or target_s < 0:
        raise ValidationError("BAD_TIMER_TARGET", "The timer target must be zero or more seconds.")
    return float(target_s)


class PresenterTimer:  # monotonic clock only
    """Elapsed or countdown timer that is immune to wall-clock changes."""

    def __init__(self, clock: Clock, *, mode: TimerMode = TimerMode.ELAPSED, target_s: Optional[float] = None) -> None:
        self._clock = clock
        self._mode = mode
        self._target_s = _check_target(target_s)
        self._accumulated_s = 0.0  # time banked by earlier start/pause cycles
        self._started_at: Optional[float] = None  # monotonic reading while running

    def start(self) -> None:
        """Start or resume; does nothing when already running."""
        if self._started_at is None:
            self._started_at = self._clock.monotonic()

    def pause(self) -> None:
        """Stop counting and keep the elapsed time."""
        if self._started_at is not None:
            self._accumulated_s += max(0.0, self._clock.monotonic() - self._started_at)
            self._started_at = None

    def toggle(self) -> None:
        """Start when paused, pause when running."""
        if self._started_at is None:
            self.start()
        else:
            self.pause()

    def reset(self) -> None:
        """Zero the elapsed time and pause."""
        self._accumulated_s = 0.0
        self._started_at = None

    def set_mode(self, mode: TimerMode) -> None:
        """Switch between elapsed and countdown without touching the elapsed time."""
        self._mode = mode

    def set_target(self, target_s: Optional[float]) -> None:
        """Set the countdown target in seconds, or None for no target."""
        self._target_s = _check_target(target_s)

    def elapsed_s(self) -> float:
        """Seconds counted so far."""
        if self._started_at is None:
            return self._accumulated_s
        return self._accumulated_s + max(0.0, self._clock.monotonic() - self._started_at)

    def remaining_s(self) -> Optional[float]:
        """Target minus elapsed (negative = overrun); None without a target."""
        if self._target_s is None:
            return None
        return self._target_s - self.elapsed_s()

    def state(self) -> TimerState:
        """Immutable snapshot for the UI."""
        return TimerState(
            mode=self._mode,
            elapsed_s=self.elapsed_s(),
            target_s=self._target_s,
            running=self._started_at is not None,
        )


def format_clock(seconds: float) -> str:
    """Format as mm:ss (h:mm:ss from one hour); negatives get a '-' prefix; whole seconds, rounded down."""
    if not math.isfinite(seconds):
        return "--:--"
    whole = int(math.floor(abs(seconds)))  # floor the magnitude so -12.9 reads "-00:12", like 12.9 reads "00:12"
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    body = f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"
    return f"-{body}" if seconds < 0 and whole > 0 else body


def timer_display_seconds(timer: object) -> float:
    """Seconds a presenter clock should show: remaining time in countdown mode, else elapsed."""
    elapsed = float(getattr(timer, "elapsed_s", 0.0) or 0.0)
    mode = getattr(timer, "mode", None)
    target = getattr(timer, "target_s", None)
    if getattr(mode, "value", mode) == "countdown" and target is not None:
        return float(target) - elapsed
    return elapsed
