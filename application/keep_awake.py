from __future__ import annotations

import logging
import sys
from typing import Callable, Optional

_LOGGER = logging.getLogger(__name__)

ES_CONTINUOUS: int = 0x80000000
ES_SYSTEM_REQUIRED: int = 0x00000001
ES_DISPLAY_REQUIRED: int = 0x00000002

# Must be called on the SAME thread for acquire and release (thread execution state is per thread).


def _default_set_state() -> tuple[Callable[[int], int], bool]:
    if sys.platform != "win32":
        return (lambda _flags: 0), True
    import ctypes  # Lazy Windows-only import so non-Windows hosts import cleanly.

    fn = ctypes.windll.kernel32.SetThreadExecutionState  # type: ignore[attr-defined]
    fn.argtypes = [ctypes.c_uint]
    fn.restype = ctypes.c_uint
    return fn, False


class KeepAwake:
    """Prevent Windows sleep and display blanking while a presentation is active."""

    def __init__(self, set_state: Optional[Callable[[int], int]] = None) -> None:
        """Create a keep-awake guard with an optional injectable SetThreadExecutionState."""
        self._set_state: Optional[Callable[[int], int]] = set_state
        self._is_noop = False
        self._active = False

    def _resolve(self) -> Callable[[int], int]:
        if self._set_state is None:
            self._set_state, self._is_noop = _default_set_state()
        return self._set_state

    def acquire(self) -> None:
        """Idempotently request continuous system and display keep-awake state."""
        if self._active:
            return
        fn = self._resolve()
        result = fn(ES_CONTINUOUS | ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED)
        if result == 0:
            if not self._is_noop:
                _LOGGER.warning("SetThreadExecutionState returned 0 while acquiring keep-awake.")
            self._active = False
            return
        self._active = True

    def release(self) -> None:
        """Idempotently release the keep-awake state back to ES_CONTINUOUS."""
        if not self._active:
            return
        fn = self._resolve()
        result = fn(ES_CONTINUOUS)
        if result == 0 and not self._is_noop:
            _LOGGER.warning("SetThreadExecutionState returned 0 while releasing keep-awake.")
        self._active = False

    @property
    def active(self) -> bool:
        """Return True while keep-awake is currently acquired."""
        return self._active
