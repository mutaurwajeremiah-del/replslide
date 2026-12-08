from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Optional, Union

Handler = Callable[[Any], None]
WILDCARD: str = "*"

_logger = logging.getLogger(__name__)


class Subscription:
    """Handle returned by subscribe() that detaches a handler on unsubscribe()."""

    def __init__(self, on_unsubscribe: Callable[[], None]) -> None:
        """Create a subscription backed by a one-time removal callback."""
        self._on_unsubscribe = on_unsubscribe
        self._lock = threading.Lock()
        self._active = True

    def unsubscribe(self) -> None:
        """Remove the subscribed handler; safe to call multiple times."""
        with self._lock:
            if not self._active:
                return
            self._active = False
        self._on_unsubscribe()


class _HandlerEntry:
    def __init__(self, handler: Handler) -> None:
        self.handler = handler
        self.active = True


class EventBus:
    """Thread-safe in-process publish/subscribe event bus with optional dispatcher."""

    def __init__(
        self,
        dispatcher: Optional[Callable[[Callable[[], None]], None]] = None,
    ) -> None:
        """Initialize the event bus with an optional call dispatcher."""
        self._dispatcher = dispatcher
        self._lock = threading.Lock()
        self._topics: dict[Union[type, str], list[_HandlerEntry]] = {}

    def subscribe(self, topic: Union[type, str], handler: Handler) -> Subscription:
        """Subscribe handler to topic (or WILDCARD) in registration order."""
        entry = _HandlerEntry(handler)
        with self._lock:
            self._topics.setdefault(topic, []).append(entry)

        def _remove() -> None:
            with self._lock:
                entry.active = False
                entries = self._topics.get(topic)
                if entries is not None:
                    try:
                        entries.remove(entry)
                    except ValueError:
                        pass
                    if not entries:
                        self._topics.pop(topic, None)

        return Subscription(_remove)

    def publish(self, event: Any, topic: Union[type, str, None] = None) -> None:
        """Publish event to exact-topic handlers followed by WILDCARD handlers."""
        resolved_topic: Union[type, str] = type(event) if topic is None else topic
        # Copy handler references under lock so handlers can safely subscribe or unsubscribe.
        with self._lock:
            exact = list(self._topics.get(resolved_topic, ()))
            wildcard = () if resolved_topic == WILDCARD else list(self._topics.get(WILDCARD, ()))

        for entry in (*exact, *wildcard):
            if not entry.active:
                continue
            self._deliver(entry, event)

    def handler_count(self, topic: Union[type, str]) -> int:
        """Return the number of active handlers subscribed to topic."""
        with self._lock:
            return len(self._topics.get(topic, ()))

    def _deliver(self, entry: _HandlerEntry, event: Any) -> None:
        def _invoke() -> None:
            if not entry.active:
                return
            try:
                entry.handler(event)
            except Exception:
                _logger.exception("Event handler failed for %r", type(event).__name__)

        if self._dispatcher is not None:
            self._dispatcher(_invoke)
        else:
            _invoke()


class BusPublisher:
    """StatePublisher adapter that publishes view-state objects onto an EventBus."""

    def __init__(self, bus: EventBus) -> None:
        """Bind this publisher to an EventBus instance."""
        self._bus = bus

    def publish(self, state: object) -> None:
        """Publish state to the bus using its concrete type as the topic."""
        self._bus.publish(state)
