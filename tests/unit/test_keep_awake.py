from __future__ import annotations

import sys

import pytest

from application.keep_awake import (
    ES_CONTINUOUS,
    ES_DISPLAY_REQUIRED,
    ES_SYSTEM_REQUIRED,
    KeepAwake,
)


def test_acquire_release_and_idempotence_with_spy() -> None:
    calls: list[int] = []

    def spy(flags: int) -> int:
        calls.append(flags)
        return ES_CONTINUOUS

    guard = KeepAwake(set_state=spy)
    assert guard.active is False

    guard.acquire()
    guard.acquire()
    assert guard.active is True
    assert calls == [ES_CONTINUOUS | ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED]

    guard.release()
    guard.release()
    assert guard.active is False
    assert calls == [
        ES_CONTINUOUS | ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED,
        ES_CONTINUOUS,
    ]


def test_failure_return_value_keeps_active_false() -> None:
    calls: list[int] = []

    def failing_spy(flags: int) -> int:
        calls.append(flags)
        return 0

    guard = KeepAwake(set_state=failing_spy)
    guard.acquire()
    assert guard.active is False
    assert calls == [ES_CONTINUOUS | ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED]

    guard.release()
    assert calls == [ES_CONTINUOUS | ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED]


def test_off_windows_default_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    guard = KeepAwake()
    guard.acquire()
    assert guard.active is False
    guard.release()
    assert guard.active is False
