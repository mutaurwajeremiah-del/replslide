"""Why PowerPoint couldn't open a deck, in plain words (Build File 3.1.10).

Checks run in the Build File's order, because the first one that applies is usually the
cause, whatever HRESULT PowerPoint returned:

1. Blocked by Mark of the Web (a downloaded or emailed deck: ``Zone.Identifier`` stream).
2. Relative or missing path.
3. Path with non-ASCII characters or longer than 260 characters.
4. Online-only in OneDrive, or open in another PowerPoint window (``~$`` owner file).
5. PowerPoint missing or needing repair (type library errors).

Then the HRESULT itself. Passing errors (the file being written or synced right now) get
one quiet retry. Unblocking is offered, never done without the lecturer's click.
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from contracts.enums import ErrorClass
from contracts.errors import AppError, ErrorInfo

logger = logging.getLogger(__name__)

FILE_ATTRIBUTE_OFFLINE = 0x00001000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x00040000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x00400000
_ONLINE_ONLY = FILE_ATTRIBUTE_OFFLINE | FILE_ATTRIBUTE_RECALL_ON_OPEN | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
MAX_PATH = 260

E_FILE_CORRUPT = 0x80070570  # "The file or directory is corrupted and unreadable"
E_SHARING_VIOLATION = 0x80070020
E_LOCK_VIOLATION = 0x80070021
#: Errors that usually pass within a second (sync or another writer); retried once.
PASSING = frozenset({E_FILE_CORRUPT, E_SHARING_VIOLATION, E_LOCK_VIOLATION})

FALLBACK_NOTE = " ReplSlide shows slide pictures or the outline meanwhile."

#: HRESULT -> (code, plain message, recovery action)
_BY_HRESULT: dict[int, tuple[str, str, Optional[str]]] = {
    E_FILE_CORRUPT: ("DECK_UNREADABLE",
                     "Windows couldn't read this deck just now. This often happens while OneDrive is still "
                     "syncing it. Wait a moment, then open it again.", "retry"),
    0x80070002: ("DECK_NOT_FOUND", "The deck was not found. It may have been moved or renamed.", "choose_another_file"),
    0x80070003: ("DECK_NOT_FOUND", "The deck was not found. Its folder may have been moved or renamed.", "choose_another_file"),
    0x80070005: ("DECK_ACCESS_DENIED", "Windows did not give permission to read this deck. "
                 "Copy it into your project folder and open the copy.", "choose_another_file"),
    E_SHARING_VIOLATION: ("DECK_IN_USE", "The deck is open in another program. Close it there, then open it again.", "retry"),
    E_LOCK_VIOLATION: ("DECK_IN_USE", "The deck is open in another program. Close it there, then open it again.", "retry"),
    0x800700CE: ("DECK_PATH_UNREADABLE", "The deck's folder path is too long for PowerPoint. "
                 "Move the deck to a shorter folder, such as Documents.", "choose_another_file"),
    0x8007016A: ("DECK_ONLINE_ONLY", "The deck is only in OneDrive, not on this PC, and OneDrive isn't running. "
                 "Start OneDrive or choose \"Always keep on this device\".", "retry"),
    0x80070185: ("DECK_ONLINE_ONLY", "OneDrive couldn't bring the deck onto this PC. "
                 "Check the connection, or choose \"Always keep on this device\".", "retry"),
    0x8002801D: ("POWERPOINT_NEEDS_REPAIR", "PowerPoint's automation parts are not registered. "
                 "Run Office repair (Settings > Apps > Microsoft 365 > Modify > Quick Repair).", None),
    0x80029C4A: ("POWERPOINT_NEEDS_REPAIR", "PowerPoint's automation parts could not be loaded. "
                 "Run Office repair (Settings > Apps > Microsoft 365 > Modify > Quick Repair).", None),
}


@dataclass(frozen=True)
class FileFacts:
    path: str
    absolute: bool
    exists: bool
    blocked: bool  # Mark of the Web
    online_only: bool  # OneDrive placeholder, not on this PC
    in_use: bool  # another PowerPoint window has it (owner file "~$name")


def _attributes(path: Path) -> int:
    try:
        return int(getattr(os.stat(path), "st_file_attributes", 0))
    except OSError:
        return 0


def _zone_id(path: Path) -> int:
    """ZoneId from the Zone.Identifier stream (3 = Internet, 4 = Restricted); 0 if none."""
    try:
        with open(str(path) + ":Zone.Identifier", "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read(4096)
    except OSError:
        return 0
    for line in text.splitlines():
        key, _, value = line.partition("=")
        if key.strip().lower() == "zoneid":
            try:
                return int(value.strip())
            except ValueError:
                return 3
    return 3  # a stream without a ZoneId still makes Office treat the file as downloaded


def file_facts(path: Path, *, attributes: Callable[[Path], int] = _attributes) -> FileFacts:
    p = Path(path)
    exists = p.is_file()
    owner = p.with_name("~$" + p.name[2:]) if len(p.name) > 2 else None
    in_use = exists and any(q is not None and q.is_file() for q in (owner, p.with_name("~$" + p.name)))
    return FileFacts(
        path=str(p), absolute=p.is_absolute(), exists=exists,
        blocked=exists and _zone_id(p) >= 3,
        online_only=exists and bool(attributes(p) & _ONLINE_ONLY),
        in_use=in_use,
    )


def unblock(path: Path) -> bool:
    """Remove the Mark of the Web (Properties > Unblock). Only on the lecturer's click."""
    try:
        os.remove(str(path) + ":Zone.Identifier")
    except OSError:
        return False
    logger.info("Unblocked %s (removed its Zone.Identifier).", path)
    return True


def inner_hresult(exc: BaseException) -> Optional[int]:
    """The code PowerPoint gave, not the IDispatch wrapper (DISP_E_EXCEPTION)."""
    args = getattr(exc, "args", ()) or ()
    if len(args) >= 3 and isinstance(args[2], tuple) and len(args[2]) >= 6:
        scode = args[2][5]
        if isinstance(scode, int) and scode:
            return scode & 0xFFFFFFFF
    if args and isinstance(args[0], int) and not isinstance(args[0], bool):
        return args[0] & 0xFFFFFFFF
    return None


def _info(code: str, message: str, action: Optional[str], detail: str) -> ErrorInfo:
    return ErrorInfo(ErrorClass.COM_BACKEND, code, message, action, detail)


def diagnose_open_failure(facts: FileFacts, hresult: Optional[int]) -> ErrorInfo:
    hr_text = f"0x{hresult:08X}" if hresult is not None else "none"
    detail = f"open_deck \"{facts.path}\": HRESULT {hr_text}"
    name = Path(facts.path).name
    if facts.blocked:
        return _info("DECK_BLOCKED", f"Windows blocked \"{name}\" because it came from the internet or email. "
                     "Unblock it if you trust where it came from." + FALLBACK_NOTE, "unblock", detail)
    if not facts.absolute:
        return _info("DECK_PATH_RELATIVE", "ReplSlide passed PowerPoint an incomplete path for this deck. "
                     "Open it again from the Explorer." + FALLBACK_NOTE, "retry", detail)
    if not facts.exists:
        return _info("DECK_NOT_FOUND", "The deck was not found. It may have been moved or renamed.",
                     "choose_another_file", detail)
    if len(facts.path) >= MAX_PATH or not facts.path.isascii():
        why = "too long" if len(facts.path) >= MAX_PATH else "has letters PowerPoint can't open by automation"
        return _info("DECK_PATH_UNREADABLE", f"The deck's folder path {why}. "
                     "Move the deck to a shorter, plain folder such as Documents." + FALLBACK_NOTE,
                     "choose_another_file", detail)
    if facts.online_only:
        return _info("DECK_ONLINE_ONLY", "The deck is only in OneDrive, not on this PC yet. Right-click it, choose "
                     "\"Always keep on this device\", then open it again." + FALLBACK_NOTE, "retry", detail)
    if facts.in_use and hresult in (E_FILE_CORRUPT, E_SHARING_VIOLATION, E_LOCK_VIOLATION, None):
        return _info("DECK_IN_USE", "The deck is open in another PowerPoint window. Close it there, "
                     "then open it again." + FALLBACK_NOTE, "retry", detail)
    if hresult in _BY_HRESULT:
        code, message, action = _BY_HRESULT[hresult]
        note = FALLBACK_NOTE if code not in ("DECK_NOT_FOUND",) else ""
        return _info(code, message + note, action, detail)
    return _info("DECK_OPEN_FAILED", "PowerPoint couldn't open this deck." + FALLBACK_NOTE, "retry", detail)


def open_with_retry(open_fn: Callable[[Path], Any], path: Path, *,
                    sleep: Callable[[float], None] = time.sleep, wait_s: float = 1.0) -> Any:
    """Call ``open_fn(path)``; retry once on a passing error; raise a diagnosed AppError."""
    try:
        return open_fn(path)
    except AppError:
        raise
    except Exception as first:
        hr = inner_hresult(first)
        if hr is None:
            raise
        if hr in PASSING:
            logger.info("PowerPoint could not open %s yet (HRESULT 0x%08X); retrying once.", path, hr)
            sleep(wait_s)
            try:
                return open_fn(path)
            except AppError:
                raise
            except Exception as second:
                first, hr = second, (inner_hresult(second) or hr)
        info = diagnose_open_failure(file_facts(path), hr)
        logger.warning("Deck not opened: %s (%s) - %s", info.code, info.detail, first)
        raise _OpenError(info) from first


class _OpenError(AppError):
    error_class = ErrorClass.COM_BACKEND

    def __init__(self, info: ErrorInfo) -> None:
        super().__init__(info.code, info.safe_message, info.recovery_action, info.detail)
