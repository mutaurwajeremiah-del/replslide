"""Injected ports (time, scheduling, state publishing). Logic never calls time.sleep or QTimer directly."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Callable, Protocol, runtime_checkable


@runtime_checkable
class Clock(Protocol):
    def monotonic(self) -> float: ...
    def utc_now(self) -> datetime: ...


class SystemClock:
    """Real clock."""

    def monotonic(self) -> float:
        return time.monotonic()

    def utc_now(self) -> datetime:
        return datetime.now(timezone.utc)


@runtime_checkable
class TimerHandle(Protocol):
    def cancel(self) -> None: ...


@runtime_checkable
class Scheduler(Protocol):
    """One-shot timers. The Qt build implements it with QTimer; tests use FakeScheduler."""

    def call_later(self, delay_s: float, fn: Callable[[], None]) -> TimerHandle: ...


@runtime_checkable
class StatePublisher(Protocol):
    """Services publish immutable view-state objects (contracts.view_states) through this."""

    def publish(self, state: object) -> None: ...
