"""Finds Java and Node.js only when a file needs them, in the background (R3-3, R3-4). Qt-free.

Asking ``javac`` for its version starts a whole JVM, which is far too slow for the window's
thread and pointless for lecturers who only use Python or C."""
from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Mapping

_log = logging.getLogger(__name__)


class RuntimeTools:
    """Looks each tool up at most once until ``forget()``; safe to call from any thread."""

    def __init__(
        self,
        finders: Mapping[str, Callable[[], Any]],
        *,
        on_found: Callable[[], None],
        gui_dispatch: Callable[[Callable[[], None]], None],
    ) -> None:
        self._finders = dict(finders)
        self._on_found = on_found
        self._dispatch = gui_dispatch
        self._known: dict[str, Any] = {}
        self._locks = {key: threading.Lock() for key in self._finders}
        self._threads: dict[str, threading.Thread] = {}

    def known(self, key: str) -> Any:
        """What was found, or None while nobody has looked yet."""
        return self._known.get(key)

    def get(self, key: str) -> Any:
        """Look now if needed (waits for a search that is already under way)."""
        with self._locks[key]:
            if key not in self._known:
                self._known[key] = self._finders[key]()
            return self._known[key]

    def look_in_background(self, key: str) -> None:
        running = self._threads.get(key)
        if key in self._known or (running is not None and running.is_alive()):
            return

        def work() -> None:
            try:
                self.get(key)
            except Exception:
                _log.warning("Looking for %s failed", key, exc_info=True)
                return
            self._dispatch(self._on_found)

        self._threads[key] = threading.Thread(target=work, name=f"pw-find-{key}", daemon=True)
        self._threads[key].start()

    def forget(self) -> None:
        for key, lock in self._locks.items():
            with lock:
                self._known.pop(key, None)

    def join(self, timeout: float = 30.0) -> None:
        for thread in list(self._threads.values()):
            thread.join(timeout)
