from __future__ import annotations

# NOTE: ComWorker.start() waits for init() to complete on the worker thread before returning so callers see deterministic initialization.
import dataclasses
import logging
import queue
import sys
import threading
import time
from concurrent.futures import Future, TimeoutError as FutureTimeoutError
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Optional, Sequence, Tuple, TypeVar

from contracts.enums import ErrorClass
from contracts.errors import AppError, ComBackendError, ErrorInfo, InternalError
from contracts.ports import Clock

_LOGGER = logging.getLogger(__name__)
_STOP = object()
_MAX_PLAIN_DEPTH = 32
_NOT_REGISTERED_HRESULT = 0x80040154
_ACCESS_DENIED_HRESULT = 0x80070005

T = TypeVar("T")
BUSY_HRESULTS: frozenset[int] = frozenset({0x80010001, 0x8001010A})
GONE_HRESULTS: frozenset[int] = frozenset({0x800706BA, 0x80010108, 0x800706BE})


def hresult_of(exc: BaseException) -> Optional[int]:
    """Extract an unsigned 32-bit HRESULT from a COM-like exception, or None."""
    raw = getattr(exc, "hresult", None)
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw & 0xFFFFFFFF
    if exc.args:
        first = exc.args[0]
        if isinstance(first, int) and not isinstance(first, bool):
            return first & 0xFFFFFFFF
    return None


def classify_com_error(exc: BaseException, *, context: str = "") -> ErrorInfo:
    """Map a COM exception to a stable ErrorInfo code and user-safe message."""
    hr = hresult_of(exc)
    prefix = f"{context}: " if context else ""
    detail = f"{prefix}{type(exc).__name__}: {exc}"

    if hr in BUSY_HRESULTS:
        return ErrorInfo(
            error_class=ErrorClass.COM_BACKEND,
            code="COM_BUSY",
            safe_message="PowerPoint is busy (a dialog may be open).",
            recovery_action="retry",
            detail=detail,
        )
    if hr in GONE_HRESULTS:
        return ErrorInfo(
            error_class=ErrorClass.COM_BACKEND,
            code="COM_BACKEND_GONE",
            safe_message="The PowerPoint show was closed.",
            recovery_action="restart",
            detail=detail,
        )
    if hr == _NOT_REGISTERED_HRESULT:
        return ErrorInfo(
            error_class=ErrorClass.COM_BACKEND,
            code="COM_NOT_REGISTERED",
            safe_message="Microsoft PowerPoint isn't installed or isn't registered.",
            recovery_action=None,
            detail=detail,
        )
    if hr == _ACCESS_DENIED_HRESULT:
        # Typically PowerPoint already running elevated / at another integrity level.
        return ErrorInfo(
            error_class=ErrorClass.COM_BACKEND,
            code="COM_ACCESS_DENIED",
            safe_message=(
                "Windows blocked PowerPoint automation (permission or elevation mismatch). "
                "Close any open PowerPoint window and retry, or switch to Stills / Outline."
            ),
            recovery_action="fallback",
            detail=detail,
        )
    return ErrorInfo(
        error_class=ErrorClass.COM_BACKEND,
        code="COM_CALL_FAILED",
        safe_message="PowerPoint couldn't complete that action.",
        recovery_action=None,
        detail=detail,
    )


def _validate_plain(value: Any, depth: int) -> None:
    if depth > _MAX_PLAIN_DEPTH:
        raise InternalError(
            "COM_PROXY_LEAK",
            "Worker return value exceeded maximum nesting depth.",
        )
    if hasattr(value, "_oleobj_"):
        raise InternalError(
            "COM_PROXY_LEAK",
            f"COM proxy object of type {type(value).__name__} cannot leave the worker thread.",
        )
    if value is None or isinstance(value, (bool, int, float, str, bytes, Path, Enum)):
        return
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        for dc_field in dataclasses.fields(value):
            _validate_plain(getattr(value, dc_field.name), depth + 1)
        return
    if isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            _validate_plain(item, depth + 1)
        return
    if isinstance(value, (dict, MappingProxyType)):
        for key, item in value.items():
            _validate_plain(key, depth + 1)
            _validate_plain(item, depth + 1)
        return
    raise InternalError(
        "COM_PROXY_LEAK",
        f"Non-plain object of type {type(value).__name__} cannot leave the worker thread.",
    )


def ensure_plain(value: Any) -> Any:
    """Validate recursively that value contains only plain data and no COM proxies."""
    _validate_plain(value, 0)
    return value


class ComWorker:
    """Single dedicated thread owning all COM objects and serializing calls."""

    def __init__(
        self,
        *,
        init: Callable[[], None] = lambda: None,
        uninit: Callable[[], None] = lambda: None,
        pump: Optional[Callable[[], None]] = None,
        clock: Clock,
        sleep: Callable[[float], None] = time.sleep,
        name: str = "com-worker",
        retry_backoff_s: Sequence[float] = (0.05, 0.1, 0.2, 0.4, 0.4),
    ) -> None:
        """Configure the COM worker thread with injected lifecycle hooks and timing."""
        self._init = init
        self._uninit = uninit
        self._pump = pump
        self._clock = clock
        self._sleep = sleep
        self._name = name
        self._retry_backoff_s: Tuple[float, ...] = tuple(retry_backoff_s)
        self._queue: queue.Queue[Any] = queue.Queue()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._started_event = threading.Event()
        self._init_error: Optional[BaseException] = None
        self._stuck = False

    def start(self) -> None:
        """Spawn the worker thread and run init() on it."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._started_event.clear()
            self._init_error = None
            # Daemon: a COM call or CoUninitialize that never returns (PowerPoint quitting while
            # it still holds our proxies) must not keep ReplSlide running after its window closes.
            thread = threading.Thread(target=self._run, name=self._name, daemon=True)
            self._thread = thread
        thread.start()
        self._started_event.wait()
        if self._init_error is not None:
            info = classify_com_error(self._init_error, context="init")
            raise ComBackendError(
                info.code,
                info.safe_message,
                info.recovery_action,
                info.detail,
                cause=self._init_error,
            )

    def _run(self) -> None:
        try:
            self._init()
        except Exception as exc:
            self._init_error = exc
            self._started_event.set()
            return
        self._started_event.set()
        try:
            while True:
                item = self._queue.get()
                if item is _STOP:
                    break
                fn, op, fut = item
                if fut.set_running_or_notify_cancel():
                    self._execute_item(fn, op, fut)
        finally:
            try:
                self._uninit()
            except Exception:
                _LOGGER.exception("COM worker uninit failed")

    def _execute_item(self, fn: Callable[[], Any], op: str, fut: "Future[Any]") -> None:
        attempt = 0
        while True:
            try:
                result = fn()
            except AppError as exc:
                fut.set_exception(exc)
                return
            except Exception as exc:
                if hresult_of(exc) in BUSY_HRESULTS and attempt < len(self._retry_backoff_s):
                    self._sleep(self._retry_backoff_s[attempt])
                    if self._pump is not None:
                        self._pump()
                    attempt += 1
                    continue
                info = classify_com_error(exc, context=op)
                fut.set_exception(
                    ComBackendError(
                        info.code,
                        info.safe_message,
                        info.recovery_action,
                        info.detail,
                        cause=exc,
                    )
                )
                return

            try:
                plain = ensure_plain(result)
            except AppError as exc:
                fut.set_exception(exc)
                return
            fut.set_result(plain)
            return

    def submit(self, fn: Callable[[], T], *, op: str = "") -> "Future[T]":
        """Enqueue fn on the worker thread and return a Future for its plain result."""
        fut: Future[T] = Future()
        with self._lock:
            if self._stuck:
                fut.set_exception(
                    ComBackendError(
                        "COM_WORKER_STUCK",
                        "PowerPoint worker is not responding. Choose Retry to reset.",
                        "retry",
                    )
                )
                return fut
            if self._thread is None or not self._thread.is_alive():
                fut.set_exception(
                    InternalError(
                        "COM_WORKER_NOT_STARTED",
                        "COM worker thread is not running.",
                    )
                )
                return fut
        self._queue.put((fn, op, fut))
        return fut

    def call(self, fn: Callable[[], T], *, timeout_s: float = 10.0, op: str = "") -> T:
        """Run fn synchronously on the worker thread, raising ComBackendError on timeout or failure."""
        if self.is_stuck:
            raise ComBackendError(
                "COM_WORKER_STUCK",
                "PowerPoint worker is not responding. Choose Retry to reset.",
                "retry",
            )
        fut = self.submit(fn, op=op)
        try:
            return _wait_servicing_sent_messages(fut, timeout_s)
        except FutureTimeoutError as exc:
            with self._lock:
                self._stuck = True
            raise ComBackendError(
                "COM_TIMEOUT",
                "PowerPoint isn't responding.",
                "retry",
                cause=exc,
            ) from exc

    @property
    def is_stuck(self) -> bool:
        """Return True if a previous call timed out and the worker has not been reset."""
        with self._lock:
            return self._stuck

    def reset(self) -> None:
        """Clear the stuck flag so callers may retry operations."""
        with self._lock:
            self._stuck = False

    def stop(self, *, join_timeout_s: float = 3.0) -> None:
        """Enqueue a stop sentinel and join the worker thread without forcibly killing it."""
        with self._lock:
            thread = self._thread
        if thread is None:
            return
        self._queue.put(_STOP)
        thread.join(timeout=join_timeout_s)
        if thread.is_alive():
            # Never terminate a stuck COM thread; log and return cleanly.
            _LOGGER.warning(
                "COM worker '%s' did not stop within %.2fs; leaving thread running.",
                self._name,
                join_timeout_s,
            )


_PM_NOREMOVE = 0x0000
_PM_QS_SENDMESSAGE = 0x0040 << 16  # QS_SENDMESSAGE << 16


def _service_sent_messages() -> None:
    """Let Win32 deliver cross-process *sent* messages to this thread without dispatching input.

    PowerPoint broadcasts SendMessage calls to every top-level window while a slide show
    starts (and on some navigation).  If the GUI thread sits in a plain blocking wait, those
    calls never return, PowerPoint stalls, and every COM call times out.  PeekMessage with
    PM_QS_SENDMESSAGE processes only sent messages, so no clicks or keys are re-entered.
    """
    import ctypes
    from ctypes import wintypes

    msg = wintypes.MSG()
    ctypes.windll.user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, _PM_NOREMOVE | _PM_QS_SENDMESSAGE)


def _wait_servicing_sent_messages(fut: "Future[T]", timeout_s: float) -> T:
    """Future.result(timeout) that keeps the calling thread responsive to sent messages on Windows."""
    if sys.platform != "win32" or threading.current_thread() is not threading.main_thread():
        return fut.result(timeout=timeout_s)
    deadline = time.monotonic() + max(0.0, float(timeout_s))
    while True:
        remaining = deadline - time.monotonic()
        try:
            return fut.result(timeout=max(0.0, min(0.015, remaining)))
        except FutureTimeoutError:
            if remaining <= 0:
                raise
            try:
                _service_sent_messages()
            except (OSError, AttributeError, ValueError):
                return fut.result(timeout=max(0.0, deadline - time.monotonic()))
