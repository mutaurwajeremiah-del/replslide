from __future__ import annotations

import threading

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QObject, QThread, QTimer, Slot

from ui.qt_adapters import QtScheduler, QtStatePublisher, gui_dispatcher


def _event_loop(app, timeout_ms: int = 500) -> QEventLoop:
    loop = QEventLoop()
    guard = QTimer()
    guard.setSingleShot(True)
    guard.timeout.connect(loop.quit)
    guard.start(timeout_ms)
    loop.exec()
    guard.stop()
    return loop


def test_scheduler_fires_once(app) -> None:
    scheduler = QtScheduler()
    calls: list[str] = []
    loop = QEventLoop()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    handle = scheduler.call_later(0.001, lambda: (calls.append("fired"), loop.quit()))
    timer.start(400)
    loop.exec()
    timer.stop()
    app.processEvents()
    assert calls == ["fired"]
    handle.cancel()


def test_scheduler_cancel_prevents_callback(app) -> None:
    scheduler = QtScheduler()
    calls: list[str] = []
    handle = scheduler.call_later(0.02, lambda: calls.append("fired"))
    handle.cancel()
    _event_loop(app, 60)
    assert calls == []


class _Receiver(QObject):
    def __init__(self) -> None:
        super().__init__()
        self.value: object = None
        self.thread_ident: int | None = None
        self.loop: QEventLoop | None = None

    @Slot(object)
    def receive(self, value: object) -> None:
        self.value = value
        self.thread_ident = threading.get_ident()
        if self.loop is not None:
            self.loop.quit()


def test_publish_from_worker_is_delivered_on_gui_thread(app) -> None:
    publisher = QtStatePublisher()
    receiver = _Receiver()
    receiver.loop = QEventLoop()
    publisher.state_published.connect(receiver.receive)
    gui_ident = threading.get_ident()
    worker = threading.Thread(target=lambda: publisher.publish("state"))
    worker.start()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(receiver.loop.quit)
    timer.start(600)
    receiver.loop.exec()
    timer.stop()
    worker.join(timeout=1.0)
    assert receiver.value == "state"
    assert receiver.thread_ident == gui_ident


def test_gui_dispatcher_queues_calls_from_worker(app) -> None:
    dispatch = gui_dispatcher()
    loop = QEventLoop()
    seen: list[int] = []
    gui_ident = threading.get_ident()
    worker = threading.Thread(target=lambda: dispatch(lambda: (seen.append(threading.get_ident()), loop.quit())))
    worker.start()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    timer.start(600)
    loop.exec()
    timer.stop()
    worker.join(timeout=1.0)
    assert seen == [gui_ident]
