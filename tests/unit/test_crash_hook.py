from __future__ import annotations

import sys
import threading
from pathlib import Path

from contracts.enums import ErrorClass
from contracts.errors import ErrorInfo
from core.crash_hook import install_crash_hook


def test_install_uninstall_and_callback_payload() -> None:
    """Installed hook delivers ErrorInfo and redacted traceback, and uninstall restores hooks."""
    orig_sys = sys.excepthook
    orig_thread = threading.excepthook
    received: list[tuple[ErrorInfo, str]] = []

    uninstall = install_crash_hook(lambda info, report: received.append((info, report)))
    try:
        assert sys.excepthook is not orig_sys
        assert threading.excepthook is not orig_thread

        home_str = str(Path.home())
        try:
            raise RuntimeError(f"failed at {home_str}/secret.txt token=abc999")
        except RuntimeError as exc:
            sys.excepthook(type(exc), exc, exc.__traceback__)
    finally:
        uninstall()

    assert sys.excepthook is orig_sys
    assert threading.excepthook is orig_thread
    assert len(received) == 1
    info, report = received[0]
    assert info.error_class == ErrorClass.INTERNAL
    assert info.code == "UNEXPECTED_ERROR"
    assert info.recovery_action == "restart"
    assert info.detail == "RuntimeError"
    assert "abc999" not in report
    assert "token=<redacted>" in report
    assert "%USERPROFILE%" in report


def test_reentrancy_guard_stops_recursion() -> None:
    """A callback that re-triggers sys.excepthook and raises does not recurse."""
    calls = 0

    def recursive_callback(_info: ErrorInfo, _report: str) -> None:
        nonlocal calls
        calls += 1
        err = ValueError("nested")
        sys.excepthook(type(err), err, err.__traceback__)
        raise RuntimeError("secondary failure")

    uninstall = install_crash_hook(recursive_callback)
    try:
        err = RuntimeError("primary")
        sys.excepthook(type(err), err, err.__traceback__)
    finally:
        uninstall()

    assert calls == 1


def test_thread_exception_path() -> None:
    """Unhandled exceptions in worker threads are routed to on_crash."""
    received: list[ErrorInfo] = []
    done = threading.Event()

    def on_crash(info: ErrorInfo, _report: str) -> None:
        received.append(info)
        done.set()

    uninstall = install_crash_hook(on_crash)
    try:
        def worker() -> None:
            raise ValueError("thread boom")

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join(timeout=2.0)
        assert done.wait(timeout=2.0)
    finally:
        uninstall()

    assert len(received) == 1
    assert received[0].detail == "ValueError"


def test_keyboard_interrupt_passthrough() -> None:
    """KeyboardInterrupt bypasses on_crash and delegates to the previous excepthook."""
    orig_sys = sys.excepthook
    passthrough_calls: list[type[BaseException]] = []
    crash_calls: list[ErrorInfo] = []

    def fake_prev(exc_type: type[BaseException], exc_value: BaseException, exc_tb: object) -> None:
        passthrough_calls.append(exc_type)

    sys.excepthook = fake_prev  # type: ignore[assignment]
    try:
        uninstall = install_crash_hook(lambda info, _report: crash_calls.append(info))
        try:
            err = KeyboardInterrupt()
            sys.excepthook(type(err), err, err.__traceback__)
        finally:
            uninstall()
    finally:
        sys.excepthook = orig_sys

    assert passthrough_calls == [KeyboardInterrupt]
    assert crash_calls == []
