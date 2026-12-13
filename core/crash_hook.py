from __future__ import annotations

import logging
import sys
import threading
import traceback
from types import TracebackType
from typing import Callable, Optional, Type

from contracts.enums import ErrorClass
from contracts.errors import ErrorInfo
from core.logging_config import redact

# Deliberately promises nothing about saved work: the hook cannot know whether the recovery
# folder is up to date. The app's crash handler adds what it actually managed to save.
_SAFE_CRASH_MESSAGE: str = "Something went wrong."


def install_crash_hook(
    on_crash: Callable[[ErrorInfo, str], None],
    *,
    logger_name: str = "crash",
) -> Callable[[], None]:
    """Install global sys and threading exception hooks and return an uninstall function."""
    prev_sys_hook = sys.excepthook
    prev_thread_hook = threading.excepthook
    logger = logging.getLogger(logger_name)
    guard_lock = threading.Lock()
    in_progress = False
    installed = True

    def _handle_exception(
        exc_type: Type[BaseException],
        exc_value: BaseException,
        exc_tb: Optional[TracebackType],
    ) -> None:
        nonlocal in_progress
        # Prevent infinite recursion if the crash callback itself raises or re-triggers the hook.
        with guard_lock:
            if in_progress:
                logger.error("Re-entrant crash hook invocation suppressed for %s", exc_type.__name__)
                return
            in_progress = True

        try:
            logger.critical(
                "Unhandled exception",
                exc_info=(exc_type, exc_value, exc_tb),
            )
            info = ErrorInfo(
                error_class=ErrorClass.INTERNAL,
                code="UNEXPECTED_ERROR",
                safe_message=_SAFE_CRASH_MESSAGE,
                recovery_action="restart",
                detail=exc_type.__name__,
            )
            formatted = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
            report = redact(formatted)
            try:
                on_crash(info, report)
            except Exception:
                logger.exception("Crash callback raised an exception")
        finally:
            with guard_lock:
                in_progress = False

    def _sys_hook(
        exc_type: Type[BaseException],
        exc_value: BaseException,
        exc_tb: Optional[TracebackType],
    ) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            prev_sys_hook(exc_type, exc_value, exc_tb)
            return
        _handle_exception(exc_type, exc_value, exc_tb)

    def _thread_hook(args: threading.ExceptHookArgs) -> None:
        if issubclass(args.exc_type, KeyboardInterrupt):
            prev_thread_hook(args)
            return
        if args.exc_value is None:
            return
        _handle_exception(args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook

    def _uninstall() -> None:
        nonlocal installed
        if not installed:
            return
        installed = False
        sys.excepthook = prev_sys_hook
        threading.excepthook = prev_thread_hook

    return _uninstall
