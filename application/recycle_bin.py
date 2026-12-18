"""Safer delete with Undo (Build File 3.2.7).

A deleted project file goes to the Windows Recycle Bin. When Windows refuses (a network
drive, some OneDrive states) it goes to the project's own trash folder instead, so nothing
is ever deleted for good by one click. Undo puts the file back, and never over a new file
that took its name. The Recycle Bin call is injected (the UI passes ``QFile.moveToTrash``).
"""
from __future__ import annotations

import logging
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from contracts.errors import ValidationError

logger = logging.getLogger(__name__)

UNDO_SECONDS = 10
PROJECT_TRASH = Path(".pw") / "trash"


class TrashError(ValidationError):
    pass


@dataclass(frozen=True)
class Trashed:
    root: Path
    rel: str
    original: Path
    where: Optional[Path]  # in the Recycle Bin or project trash; None if Windows did not say
    in_os_bin: bool
    data: bytes = field(repr=False, default=b"")  # a copy for Undo when ``where`` is unknown


class RecycleBin:
    def __init__(self, os_trash: Callable[[Path], Optional[str]],
                 now: Callable[[], str] = lambda: time.strftime("%Y%m%d-%H%M%S")) -> None:
        """``os_trash(path)`` returns where the file went ("" if not known), or None if
        Windows would not move it."""
        self._os_trash = os_trash
        self._now = now

    def move(self, root: Path, rel: str) -> Trashed:
        root = Path(root).resolve()
        target = (root / rel).resolve()
        if root not in target.parents:
            raise TrashError("TRASH_OUTSIDE_PROJECT", "Only files inside the project can be deleted here.")
        if not target.is_file():
            raise TrashError("TRASH_MISSING", f"'{target.name}' is no longer there.")
        data = target.read_bytes()
        rel_posix = target.relative_to(root).as_posix()
        try:
            went = self._os_trash(target)
        except Exception:
            logger.warning("Recycle Bin call failed for %s", target, exc_info=True)
            went = "" if not target.exists() else None  # it may have moved the file anyway
        if went is not None and not target.exists():
            return Trashed(root, rel_posix, target, Path(went) if went else None, True, data)
        stamp = self._now()
        dest = root / PROJECT_TRASH / stamp / rel_posix
        n = 1
        while dest.exists() or dest.is_symlink():  # two deletes in one second keep both copies
            n += 1
            dest = root / PROJECT_TRASH / f"{stamp}-{n}" / rel_posix
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(target), str(dest))
        except OSError as exc:  # .pw or .pw/trash is a file, read-only, or held by OneDrive
            logger.warning("Project trash refused %s: %s", rel_posix, exc)
            raise TrashError("TRASH_BLOCKED", f"'{target.name}' was not deleted: neither the Recycle Bin nor "
                             "the project's .pw/trash folder would take it. The file is still there.") from exc
        logger.info("Moved %s to the project trash (%s): the Recycle Bin did not take it.", rel_posix, dest)
        return Trashed(root, rel_posix, target, dest, False, data)

    def undo(self, item: Trashed) -> Path:
        if item.original.exists():
            raise TrashError("TRASH_NAME_TAKEN", f"A new '{item.original.name}' is there now; "
                             "it was kept. The deleted copy is still in the Recycle Bin.")
        item.original.parent.mkdir(parents=True, exist_ok=True)
        if item.where is not None and item.where.is_file():
            shutil.move(str(item.where), str(item.original))
        else:
            item.original.write_bytes(item.data)
        return item.original
