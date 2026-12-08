from __future__ import annotations

# verify on the target machine: R-100 threading
from threading import Lock
from typing import Callable, Optional

from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal, Slot

from contracts.ports import Scheduler, StatePublisher, TimerHandle


class _TimerHandle(TimerHandle):
    """Thread-safe cancellation state for a scheduler-owned QTimer."""

    def __init__(self, scheduler: QtScheduler) -> None:
        self._scheduler = scheduler
        self._lock = Lock()
        self._timer: Optional[QTimer] = None
        self._cancelled = False

    def cancel(self) -> None:
        """Stop the timer once, marshalling the operation to the GUI thread."""
        with self._lock:
            if self._cancelled:
                return
            self._cancelled = True
        self._scheduler._cancel(self)

    def _attach(self, timer: QTimer) -> bool:
        with self._lock:
            if self._cancelled:
                return False
            self._timer = timer
            return True

    def _take_timer(self) -> Optional[QTimer]:
        with self._lock:
            timer, self._timer = self._timer, None
            return timer

    @property
    def _is_cancelled(self) -> bool:
        with self._lock:
            return self._cancelled


class _SchedulerBridge(QObject):
    """Queued requests used when scheduling or cancelling from worker threads."""

    create_requested = Signal(object)
    cancel_requested = Signal(object)


class QtScheduler(QObject):
    """Single-shot Scheduler whose timers are created and stopped on the GUI thread."""

    def __init__(self, parent: Optional[QObject] = None) -> None:
        """Create the scheduler on the GUI thread, with a queued cross-thread bridge."""
        super().__init__(parent)
        self._bridge = _SchedulerBridge(self)
        self._bridge.create_requested.connect(self._create_timer, Qt.ConnectionType.QueuedConnection)
        self._bridge.cancel_requested.connect(self._cancel_timer, Qt.ConnectionType.QueuedConnection)

    def call_later(self, delay_s: float, fn: Callable[[], None]) -> TimerHandle:
        """Schedule a precise one-shot callback and return its cancellation handle."""
        handle = _TimerHandle(self)
        delay_ms = max(0, round(float(delay_s) * 1000))
        request = (handle, delay_ms, fn)
        if QThread.currentThread() == self.thread():
            self._create_timer(request)
        else:
            self._bridge.create_requested.emit(request)
        return handle

    def _cancel(self, handle: _TimerHandle) -> None:
        if QThread.currentThread() == self.thread():
            self._cancel_timer(handle)
        else:
            self._bridge.cancel_requested.emit(handle)

    @Slot(object)
    def _create_timer(self, request: object) -> None:
        handle, delay_ms, callback = request  # type: ignore[misc]
        if handle._is_cancelled:
            return
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setTimerType(Qt.TimerType.PreciseTimer)
        if not handle._attach(timer):
            timer.deleteLater()
            return

        def fire() -> None:
            active_timer = handle._take_timer()
            if active_timer is None or handle._is_cancelled:
                if active_timer is not None:
                    active_timer.deleteLater()
                return
            try:
                callback()
            finally:
                active_timer.deleteLater()

        timer.timeout.connect(fire)
        timer.start(delay_ms)

    @Slot(object)
    def _cancel_timer(self, handle: _TimerHandle) -> None:
        timer = handle._take_timer()
        if timer is not None:
            timer.stop()
            timer.deleteLater()


class QtStatePublisher(QObject):
    """Qt signal publisher for immutable state objects from any thread."""

    state_published = Signal(object)

    def publish(self, state: object) -> None:
        """Emit state; Qt queues delivery when a receiver lives on another thread."""
        self.state_published.emit(state)


class _GuiCallBridge(QObject):
    """Queue arbitrary callables onto the thread that owns this bridge."""

    requested = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.requested.connect(self._run, Qt.ConnectionType.QueuedConnection)

    @Slot(object)
    def _run(self, callback: object) -> None:
        callback()  # type: ignore[operator]


def gui_dispatcher() -> Callable[[Callable[[], None]], None]:
    """Return a dispatcher that always queues a callable on the current GUI thread."""
    bridge = _GuiCallBridge()

    def dispatch(callback: Callable[[], None]) -> None:
        bridge.requested.emit(callback)

    return dispatch
