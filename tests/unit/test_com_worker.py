from __future__ import annotations

import threading
from dataclasses import dataclass

import pytest

from contracts.errors import ComBackendError, InternalError, ValidationError
from contracts.testing import FakeClock
from infrastructure.powerpoint.com_worker import (
    ComWorker,
    classify_com_error,
    ensure_plain,
    hresult_of,
)


class _ComErrorArgs(Exception):
    pass


class _ComErrorAttr(Exception):
    def __init__(self, hresult: int, message: str = "com error") -> None:
        super().__init__(message)
        self.hresult = hresult


@dataclass(frozen=True)
class _PlainRecord:
    count: int
    items: tuple[str, ...]


class _FakeComProxy:
    _oleobj_ = object()


def test_worker_runs_on_single_dedicated_thread_with_init_and_uninit() -> None:
    caller_tid = threading.get_ident()
    lifecycle_tids: dict[str, int] = {}
    call_tids: list[int] = []

    worker = ComWorker(
        init=lambda: lifecycle_tids.__setitem__("init", threading.get_ident()),
        uninit=lambda: lifecycle_tids.__setitem__("uninit", threading.get_ident()),
        clock=FakeClock(),
    )
    worker.start()
    try:
        for _ in range(3):
            call_tids.append(worker.call(threading.get_ident, op="tid"))
    finally:
        worker.stop()

    assert len(set(call_tids)) == 1
    worker_tid = call_tids[0]
    assert worker_tid != caller_tid
    assert lifecycle_tids["init"] == worker_tid
    assert lifecycle_tids["uninit"] == worker_tid


def test_busy_retry_succeeds_and_exhaustion_raises_com_busy() -> None:
    sleeps: list[float] = []
    pumps: list[int] = []
    attempts = {"n": 0}

    def flaky() -> str:
        attempts["n"] += 1
        if attempts["n"] <= 2:
            raise _ComErrorArgs(-2147418111, "RPC_E_CALL_REJECTED")
        return "ok"

    worker = ComWorker(
        clock=FakeClock(),
        sleep=sleeps.append,
        pump=lambda: pumps.append(1),
        retry_backoff_s=(0.01, 0.02, 0.03),
    )
    worker.start()
    try:
        assert worker.call(flaky, op="flaky") == "ok"
        assert sleeps == [0.01, 0.02]
        assert len(pumps) == 2

        sleeps.clear()
        with pytest.raises(ComBackendError) as exc_info:
            worker.call(
                lambda: (_ for _ in ()).throw(_ComErrorAttr(0x8001010A, "busy")),
                op="always_busy",
            )
        assert exc_info.value.info.code == "COM_BUSY"
        assert sleeps == [0.01, 0.02, 0.03]
    finally:
        worker.stop()


def test_classify_gone_and_not_registered() -> None:
    gone_exc = _ComErrorArgs(-2147023174, "RPC_S_SERVER_UNAVAILABLE")
    assert hresult_of(gone_exc) == 0x800706BA
    gone_info = classify_com_error(gone_exc, context="next")
    assert gone_info.code == "COM_BACKEND_GONE"
    assert gone_info.recovery_action == "restart"

    not_reg = _ComErrorAttr(0x80040154, "REGDB_E_CLASSNOTREG")
    not_reg_info = classify_com_error(not_reg, context="open")
    assert not_reg_info.code == "COM_NOT_REGISTERED"


def test_timeout_marks_stuck_fail_fast_and_reset_recovers() -> None:
    unblock = threading.Event()
    entered = threading.Event()

    def slow_call() -> str:
        entered.set()
        unblock.wait(timeout=2.0)
        return "done"

    worker = ComWorker(clock=FakeClock())
    worker.start()
    try:
        with pytest.raises(ComBackendError) as exc_info:
            worker.call(slow_call, timeout_s=0.05, op="slow")
        assert exc_info.value.info.code == "COM_TIMEOUT"
        assert worker.is_stuck is True

        with pytest.raises(ComBackendError) as stuck_exc:
            worker.call(lambda: "fast", timeout_s=0.1, op="fast")
        assert stuck_exc.value.info.code == "COM_WORKER_STUCK"

        unblock.set()
        worker.reset()
        assert worker.is_stuck is False
        assert worker.call(lambda: "recovered", timeout_s=1.0, op="recover") == "recovered"
    finally:
        unblock.set()
        worker.stop()


def test_app_error_passthrough() -> None:
    worker = ComWorker(clock=FakeClock())
    worker.start()
    try:
        def fail_validation() -> None:
            raise ValidationError("BAD_SLIDE", "Slide 99 does not exist.")

        with pytest.raises(ValidationError) as exc_info:
            worker.call(fail_validation, op="goto")
        assert exc_info.value.info.code == "BAD_SLIDE"
    finally:
        worker.stop()


def test_ensure_plain_accepts_dataclasses_and_rejects_com_proxy() -> None:
    rec = _PlainRecord(count=2, items=("a", "b"))
    assert ensure_plain([rec, {"k": 1}]) == [rec, {"k": 1}]

    with pytest.raises(InternalError) as exc_info:
        ensure_plain(_FakeComProxy())
    assert exc_info.value.info.code == "COM_PROXY_LEAK"


def test_stop_with_blocked_worker_returns_within_join_timeout() -> None:
    release = threading.Event()
    started = threading.Event()

    def block_forever() -> None:
        started.set()
        release.wait(timeout=2.0)

    worker = ComWorker(clock=FakeClock())
    worker.start()
    fut = worker.submit(block_forever, op="block")
    assert started.wait(timeout=1.0)
    worker.stop(join_timeout_s=0.05)
    release.set()
    fut.result(timeout=1.0)


def test_a_worker_stuck_in_uninit_does_not_keep_the_app_running_after_it_closes() -> None:
    """CoUninitialize hung after PowerPoint quit, and ReplSlide.exe stayed in the background."""
    import subprocess
    import sys
    from pathlib import Path

    script = (
        "import threading\n"
        "from contracts.testing import FakeClock\n"
        "from infrastructure.powerpoint.com_worker import ComWorker\n"
        "w = ComWorker(init=lambda: None, uninit=lambda: threading.Event().wait(), clock=FakeClock(), name='stuck')\n"
        "w.start()\n"
        "w.stop(join_timeout_s=0.2)\n"
        "print('closed')\n"
    )
    root = Path(__file__).resolve().parents[2]
    done = subprocess.run([sys.executable, "-c", script], cwd=root, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0 and "closed" in done.stdout
