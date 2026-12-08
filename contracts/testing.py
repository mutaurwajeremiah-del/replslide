"""Deterministic fakes for tests: FakeClock, FakeScheduler, RecordingPublisher."""
from __future__ import annotations

import heapq
import itertools
from datetime import datetime, timedelta, timezone
from typing import Callable, List, Optional, Tuple


class FakeClock:
    def __init__(self, start_monotonic: float = 1000.0, start_utc: Optional[datetime] = None) -> None:
        self._mono = float(start_monotonic)
        self._utc = start_utc or datetime(2026, 12, 4, 9, 0, 0, tzinfo=timezone.utc)

    def monotonic(self) -> float:
        return self._mono

    def utc_now(self) -> datetime:
        return self._utc

    def advance(self, seconds: float) -> None:
        self._mono += seconds
        self._utc += timedelta(seconds=seconds)


class _Handle:
    def __init__(self) -> None:
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True


class FakeScheduler:
    """advance(dt) moves the shared FakeClock and runs due callbacks in time order
    (callbacks scheduled while advancing also run if they fall inside the window)."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self._heap: List[Tuple[float, int, Callable[[], None], _Handle]] = []
        self._seq = itertools.count()

    def call_later(self, delay_s: float, fn: Callable[[], None]) -> _Handle:
        h = _Handle()
        heapq.heappush(self._heap, (self.clock.monotonic() + max(0.0, delay_s), next(self._seq), fn, h))
        return h

    def pending(self) -> int:
        return sum(1 for _, _, _, h in self._heap if not h.cancelled)

    def advance(self, seconds: float) -> None:
        target = self.clock.monotonic() + seconds
        while self._heap and self._heap[0][0] <= target:
            when, _, fn, h = heapq.heappop(self._heap)
            if h.cancelled:
                continue
            self.clock.advance(max(0.0, when - self.clock.monotonic()))
            fn()
        self.clock.advance(max(0.0, target - self.clock.monotonic()))


class RecordingPublisher:
    def __init__(self) -> None:
        self.states: List[object] = []

    def publish(self, state: object) -> None:
        self.states.append(state)

    def of_type(self, cls: type) -> list:
        return [s for s in self.states if isinstance(s, cls)]

    def last(self, cls: Optional[type] = None) -> Optional[object]:
        items = self.states if cls is None else self.of_type(cls)
        return items[-1] if items else None
