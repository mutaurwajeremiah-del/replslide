from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Callable

from core.events import WILDCARD, BusPublisher, EventBus


@dataclass(frozen=True)
class _SampleEvent:
    value: int


@dataclass(frozen=True)
class _OtherEvent:
    label: str


def test_order_and_exact_topic_delivery() -> None:
    """Handlers run in subscription order and receive only matching topics."""
    bus = EventBus()
    seen: list[str] = []

    bus.subscribe(_SampleEvent, lambda e: seen.append(f"first:{e.value}"))
    bus.subscribe(_SampleEvent, lambda e: seen.append(f"second:{e.value}"))
    bus.subscribe(_OtherEvent, lambda e: seen.append(f"other:{e.label}"))

    bus.publish(_SampleEvent(1))
    bus.publish(_OtherEvent("ok"))

    assert seen == ["first:1", "second:1", "other:ok"]
    assert bus.handler_count(_SampleEvent) == 2
    assert bus.handler_count(_OtherEvent) == 1


def test_wildcard_runs_after_exact_handlers() -> None:
    """WILDCARD subscribers receive every event after exact-topic handlers."""
    bus = EventBus()
    seen: list[str] = []

    bus.subscribe(WILDCARD, lambda e: seen.append(f"wild:{type(e).__name__}"))
    bus.subscribe(_SampleEvent, lambda e: seen.append(f"exact:{e.value}"))

    bus.publish(_SampleEvent(7))
    bus.publish("raw", topic="custom")

    assert seen == ["exact:7", "wild:_SampleEvent", "wild:str"]


def test_handler_exception_is_isolated() -> None:
    """An exception in one handler does not stop subsequent handlers or raise to publisher."""
    bus = EventBus()
    seen: list[int] = []

    def boom(_: Any) -> None:
        raise RuntimeError("handler failed")

    bus.subscribe(_SampleEvent, boom)
    bus.subscribe(_SampleEvent, lambda e: seen.append(e.value))

    bus.publish(_SampleEvent(42))
    assert seen == [42]


def test_unsubscribe_during_publish() -> None:
    """Unsubscribing inside a handler is safe and prevents later invocation."""
    bus = EventBus()
    seen: list[str] = []
    sub_b = None

    def handler_a(event: _SampleEvent) -> None:
        seen.append(f"a:{event.value}")
        if sub_b is not None:
            sub_b.unsubscribe()

    bus.subscribe(_SampleEvent, handler_a)
    sub_b = bus.subscribe(_SampleEvent, lambda e: seen.append(f"b:{e.value}"))

    bus.publish(_SampleEvent(1))
    assert seen == ["a:1"]
    assert bus.handler_count(_SampleEvent) == 1


def test_dispatcher_and_bus_publisher() -> None:
    """Provided dispatcher receives wrapped callbacks and BusPublisher publishes by type."""
    queued: list[Callable[[], None]] = []
    bus = EventBus(dispatcher=queued.append)
    publisher = BusPublisher(bus)
    seen: list[int] = []

    bus.subscribe(_SampleEvent, lambda e: seen.append(e.value))
    publisher.publish(_SampleEvent(9))

    assert seen == []
    assert len(queued) == 1
    queued[0]()
    assert seen == [9]


def test_publish_from_several_threads() -> None:
    """Concurrent publishes across multiple threads deliver all events safely."""
    bus = EventBus()
    lock = threading.Lock()
    received: list[int] = []

    def record(event: _SampleEvent) -> None:
        with lock:
            received.append(event.value)

    bus.subscribe(_SampleEvent, record)

    def worker(start: int) -> None:
        for idx in range(start, start + 50):
            bus.publish(_SampleEvent(idx))

    threads = [threading.Thread(target=worker, args=(t * 50,)) for t in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(received) == 200
    assert sorted(received) == list(range(200))
