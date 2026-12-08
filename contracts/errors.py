"""Error model (Part B 13). Expected failures raise an AppError subclass.

`safe_message` is shown to the user (plain, no blame, names the object).
`detail` is developer-only and is redacted in diagnostic reports.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from contracts.enums import ErrorClass


@dataclass(frozen=True)
class ErrorInfo:
    error_class: ErrorClass
    code: str  # stable machine code, e.g. "COM_BACKEND_GONE"
    safe_message: str
    recovery_action: Optional[str] = None  # e.g. "retry", "choose_another_file", "restart"
    detail: Optional[str] = None


class AppError(Exception):
    """Base for expected, user-reportable failures."""

    error_class: ErrorClass = ErrorClass.INTERNAL

    def __init__(
        self,
        code: str,
        safe_message: str,
        recovery_action: Optional[str] = None,
        detail: Optional[str] = None,
        *,
        cause: Optional[BaseException] = None,
    ) -> None:
        super().__init__(safe_message)
        self.info = ErrorInfo(self.error_class, code, safe_message, recovery_action, detail)
        if cause is not None:
            self.__cause__ = cause

    def __str__(self) -> str:
        return self.info.safe_message


class ValidationError(AppError):
    error_class = ErrorClass.VALIDATION


class MissingDependencyError(AppError):
    error_class = ErrorClass.MISSING_DEPENDENCY


class PermissionDeniedError(AppError):
    error_class = ErrorClass.PERMISSION


class FileCorruptionError(AppError):
    error_class = ErrorClass.FILE_CORRUPTION


class ComBackendError(AppError):
    error_class = ErrorClass.COM_BACKEND


class ProcessExecutionError(AppError):
    error_class = ErrorClass.PROCESS_EXECUTION


class TimeoutOrCancelError(AppError):
    error_class = ErrorClass.TIMEOUT_CANCEL


class PersistenceError(AppError):
    error_class = ErrorClass.PERSISTENCE


class InternalError(AppError):
    error_class = ErrorClass.INTERNAL
