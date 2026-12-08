from __future__ import annotations

import collections
import contextvars
import logging
import logging.handlers
import re
import sys
from pathlib import Path
from typing import Optional

from contracts.errors import ValidationError

operation_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "pw_operation_id", default="-"
)
project_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "pw_project_id", default="-"
)

_LOG_FORMAT: str = "%(asctime)s %(levelname)s %(name)s op=%(op_id)s project=%(project_id)s %(message)s"
_SECRET_RE: re.Pattern[str] = re.compile(
    r"(token|password|secret|api[_-]?key)\s*[=:]\s*\S+",
    re.IGNORECASE,
)
_LEVEL_MAP: dict[str, int] = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "WARN": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}


class ContextFilter(logging.Filter):
    """Logging filter that injects operation and project IDs from ContextVars."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Attach op_id and project_id attributes to the log record."""
        record.op_id = operation_id_var.get()
        record.project_id = project_id_var.get()
        return True


def _resolve_level(level: str) -> int:
    resolved = _LEVEL_MAP.get(level.strip().upper())
    if resolved is None:
        raise ValidationError(
            "INVALID_LOG_LEVEL",
            f"The log level '{level}' is not supported.",
        )
    return resolved


def configure_logging(
    log_dir: Path,
    *,
    level: str = "info",
    max_bytes: int = 2 * 1024 * 1024,
    backups: int = 5,
    also_console: bool = False,
) -> Path:
    """Configure rotating UTF-8 file logging on the root logger idempotently."""
    numeric_level = _resolve_level(level)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "app.log"

    root = logging.getLogger()
    # Tag managed handlers on the handler object itself to avoid module-level mutable globals.
    for existing in list(root.handlers):
        if getattr(existing, "_pw_managed", False):
            root.removeHandler(existing)
            existing.close()

    formatter = logging.Formatter(_LOG_FORMAT)
    ctx_filter = ContextFilter()

    file_handler = logging.handlers.RotatingFileHandler(
        log_path,
        maxBytes=max_bytes,
        backupCount=backups,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(ctx_filter)
    file_handler.setLevel(numeric_level)
    setattr(file_handler, "_pw_managed", True)
    root.addHandler(file_handler)

    if also_console:
        console_handler = logging.StreamHandler(sys.stderr)
        console_handler.setFormatter(formatter)
        console_handler.addFilter(ctx_filter)
        console_handler.setLevel(numeric_level)
        setattr(console_handler, "_pw_managed", True)
        root.addHandler(console_handler)

    root.setLevel(numeric_level)
    return log_path


def set_log_level(level: str) -> None:
    """Update the root logger and managed handler levels case-insensitively."""
    numeric_level = _resolve_level(level)
    root = logging.getLogger()
    root.setLevel(numeric_level)
    for handler in root.handlers:
        if getattr(handler, "_pw_managed", False):
            handler.setLevel(numeric_level)


def redact(text: str, *, user_profile: Optional[str] = None) -> str:
    """Redact user profile paths and secret-like key/value pairs from text."""
    result = text
    profile = str(Path.home()) if user_profile is None else user_profile
    cleaned_profile = profile.rstrip("/\\")
    if cleaned_profile:
        # Match both forward- and backslash-separated variants case-insensitively.
        parts = [re.escape(part) for part in re.split(r"[/\\]+", cleaned_profile) if part]
        prefix = r"[/\\]+" if cleaned_profile.startswith(("/", "\\")) else ""
        if parts:
            pattern = re.compile(prefix + r"[/\\]+".join(parts), re.IGNORECASE)
            result = pattern.sub("%USERPROFILE%", result)

    result = _SECRET_RE.sub(r"\1=<redacted>", result)
    return result


def tail_log(path: Path, n: int = 200) -> list[str]:
    """Return up to the last n lines of a log file, or an empty list if missing."""
    if n <= 0 or not path.exists():
        return []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            recent = collections.deque(handle, maxlen=n)
    except OSError:
        return []
    return [line.rstrip("\r\n") for line in recent]
