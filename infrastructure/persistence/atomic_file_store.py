from __future__ import annotations

# NOTE: Invalid UTF-8 bytes in read_text raise FileCorruptionError("FILE_CORRUPT"), triggering .bak fallback in read_text_or_backup.
from pathlib import Path, PurePath
from typing import Optional

from contracts.errors import FileCorruptionError, PersistenceError, ValidationError
from core.atomicio import atomic_write_bytes, atomic_write_text, read_bytes_limited, read_text_limited
from core.pathsafe import resolve_inside


class AtomicFileStore:
    """Project-rooted atomic text file store with last-known-good backup support."""

    def __init__(self, root: Path, *, backup_suffix: str = ".bak", backup_dir: Optional[str] = None) -> None:
        """Initialize the store rooted at root with optional backup subfolder (e.g. '.pw/backups')."""
        self._root = Path(root)
        self._backup_suffix = backup_suffix
        self._backup_dir = backup_dir

    def _backup_path(self, target: Path, rel: Optional[str] = None) -> Path:
        """Return the companion backup path for a resolved target file."""
        if self._backup_dir and rel is not None:
            rel_norm = rel.replace("\\", "/").lstrip("/")
            bak = self._root / self._backup_dir / rel_norm
            return bak.with_name(bak.name + self._backup_suffix)
        return target.with_name(target.name + self._backup_suffix)

    def write_text(self, rel: str, text: str, *, keep_backup: bool = True) -> Path:
        """Write text atomically to rel inside root, saving previous non-empty content to .bak first."""
        target = resolve_inside(self._root, rel)
        if not self._root.is_dir():
            # Never recreate the project folder itself: if it was moved, renamed or deleted
            # while open, a save would otherwise rebuild an empty ghost folder (HPB-006).
            raise PersistenceError(
                "PROJECT_FOLDER_MISSING",
                f"Couldn't save {PurePath(rel).name}: the project folder was moved, renamed or "
                "deleted while it was open. Your changes are still in the editor; put the "
                "folder back, or copy your work somewhere safe.",
                recovery_action="retry",
                detail=str(self._root),
            )
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if keep_backup and target.is_file():
                existing = target.read_bytes()
                if len(existing) > 0:
                    bak = self._backup_path(target, rel)
                    bak.parent.mkdir(parents=True, exist_ok=True)
                    atomic_write_bytes(bak, existing)
            atomic_write_text(target, text, encoding="utf-8")
        except (FileCorruptionError, PersistenceError, ValidationError):
            raise
        except PermissionError as exc:
            raise PersistenceError(
                "WRITE_FAILED",
                f"Couldn't save {PurePath(rel).name}: the file is read-only, or another program "
                "has it open. Your changes are still in the editor.",
                recovery_action="retry",
                detail=str(exc),
                cause=exc,
            ) from exc
        except OSError as exc:
            raise PersistenceError(
                "WRITE_FAILED",
                f"Couldn't save {PurePath(rel).name} ({exc.strerror or 'the disk refused the write'}). "
                "Your changes are still in the editor.",
                recovery_action="retry",
                detail=str(exc),
                cause=exc,
            ) from exc
        return target

    def _read_path(self, path: Path, display_name: str, max_bytes: int) -> str:
        """Read UTF-8 text from path using read_text_limited, translating OS/decode errors."""
        if not path.is_file():
            raise PersistenceError(
                "FILE_MISSING",
                f"The file {display_name} does not exist.",
                recovery_action="choose_another_file",
            )
        try:
            return read_text_limited(path, max_bytes=max_bytes, encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise FileCorruptionError(
                "FILE_CORRUPT",
                f"The file {display_name} contains unreadable text encoding.",
                recovery_action="choose_another_file",
                detail=str(exc),
                cause=exc,
            ) from exc
        except (FileCorruptionError, PersistenceError, ValidationError):
            raise
        except OSError as exc:
            raise PersistenceError(
                "READ_FAILED",
                f"Could not read {display_name}.",
                recovery_action="retry",
                detail=str(exc),
                cause=exc,
            ) from exc

    def read_text(self, rel: str, *, max_bytes: int = 10 * 1024 * 1024) -> str:
        """Read UTF-8 text from rel inside root up to max_bytes."""
        target = resolve_inside(self._root, rel)
        return self._read_path(target, rel, max_bytes)

    def read_text_or_backup(self, rel: str, *, max_bytes: int = 10 * 1024 * 1024) -> tuple[str, bool]:
        """Read text from rel, falling back to its .bak file on corruption or missing primary file."""
        target = resolve_inside(self._root, rel)
        try:
            return self._read_path(target, rel, max_bytes), False
        except (FileCorruptionError, PersistenceError) as primary_err:
            if isinstance(primary_err, PersistenceError) and primary_err.info.code != "FILE_MISSING":
                raise
            bak = self._backup_path(target, rel)
            try:
                return self._read_path(bak, rel + self._backup_suffix, max_bytes), True
            except (FileCorruptionError, PersistenceError, ValidationError):
                legacy_bak = self._backup_path(target)
                if legacy_bak != bak:
                    try:
                        return self._read_path(legacy_bak, rel + self._backup_suffix, max_bytes), True
                    except (FileCorruptionError, PersistenceError, ValidationError):
                        pass
                raise primary_err

    def exists(self, rel: str) -> bool:
        """Return True if rel resolves inside root and exists as a file."""
        target = resolve_inside(self._root, rel)
        return target.is_file()
