from __future__ import annotations

# NOTE: Snapshot filenames encode hex-escaped unsafe characters (e.g., _x2f_ for '/') so corrupt index.json can be losslessly rebuilt from .snap filenames.
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
from typing import Callable, Optional

from contracts.errors import PersistenceError
from contracts.ports import Clock
from core.atomicio import atomic_write_text

logger = logging.getLogger(__name__)

_SNAP_NAME_RE = re.compile(r"^(?P<safe>.+)__(?P<utc>\d{8}T\d{6}Z)__(?P<seq>\d+)\.snap$")
_HEX_TOKEN_RE = re.compile(r"_x([0-9a-fA-F]{2})_")


def _encode_rel_path(rel_path: str) -> str:
    """Encode rel_path into a filesystem-safe token that can be decoded if index.json is corrupt."""
    norm = rel_path.replace("\\", "/")
    out: list[str] = []
    for ch in norm:
        if ch.isalnum() or ch in ("-", "."):
            out.append(ch)
        else:
            out.append(f"_x{ord(ch):02x}_")
    return "".join(out) or "_empty_"


def _decode_rel_path(safe_name: str) -> str:
    """Decode a safe snapshot filename prefix back to its original rel_path."""
    if safe_name == "_empty_":
        return ""
    return _HEX_TOKEN_RE.sub(lambda m: chr(int(m.group(1), 16)), safe_name)


def _compact_to_iso(compact_utc: str) -> str:
    """Convert YYYYMMDDTHHMMSSZ compact timestamp to YYYY-MM-DDTHH:MM:SSZ."""
    try:
        dt = datetime.strptime(compact_utc, "%Y%m%dT%H%M%SZ")
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return compact_utc


def _parse_utc_timestamp(ts: str) -> Optional[float]:
    """Parse ISO UTC timestamp YYYY-MM-DDTHH:MM:SSZ to POSIX epoch seconds."""
    try:
        dt = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


@dataclass(frozen=True)
class JournalEntry:
    """Metadata for a single recovery snapshot stored in .pw/journal."""

    project_id: str
    rel_path: str
    timestamp_utc: str
    sha256: str
    snapshot_file: str
    app_version: str
    size_bytes: int


@dataclass(frozen=True)
class RecoveryCandidate:
    """A journaled file whose latest snapshot warrants user recovery attention."""

    rel_path: str
    entry: JournalEntry
    reason: str  # "journal_newer_than_file" | "file_newer_than_snapshot" | "file_missing" | "stale_lock"


class RecoveryJournal:
    """Crash-recovery snapshot store rooted at <project>/.pw/journal."""

    def __init__(
        self,
        dir: Path,
        project_id: str,
        clock: Clock,
        *,
        app_version: str = "dev",
        max_snapshots_per_file: int = 20,
        max_total_bytes: int = 50 * 1024 * 1024,
    ) -> None:
        """Initialize the recovery journal and load or rebuild its index."""
        self._dir = Path(dir)
        self._index_path = self._dir / "index.json"
        self._project_id = project_id
        self._clock = clock
        self._app_version = app_version
        self._max_per_file = max(1, max_snapshots_per_file)
        self._max_total_bytes = max(1, max_total_bytes)
        self._entries: list[JournalEntry] = []
        self._seq: int = 0
        self._load_or_rebuild_index()

    def _entry_to_dict(self, e: JournalEntry) -> dict[str, object]:
        """Serialize a JournalEntry to a JSON-compatible dictionary."""
        return {
            "project_id": e.project_id,
            "rel_path": e.rel_path,
            "timestamp_utc": e.timestamp_utc,
            "sha256": e.sha256,
            "snapshot_file": e.snapshot_file,
            "app_version": e.app_version,
            "size_bytes": e.size_bytes,
        }

    def _entry_from_dict(self, d: dict[str, object]) -> JournalEntry:
        """Deserialize a JournalEntry from a dictionary."""
        return JournalEntry(
            project_id=str(d["project_id"]),
            rel_path=str(d["rel_path"]),
            timestamp_utc=str(d["timestamp_utc"]),
            sha256=str(d["sha256"]),
            snapshot_file=str(d["snapshot_file"]),
            app_version=str(d.get("app_version", self._app_version)),
            size_bytes=int(d["size_bytes"]),  # type: ignore[arg-type]
        )

    def _load_or_rebuild_index(self) -> None:
        """Load index.json if valid; if corrupt, log a warning and rebuild from .snap files."""
        if not self._dir.exists():
            self._entries = []
            self._seq = 0
            return

        if self._index_path.is_file():
            try:
                raw = json.loads(self._index_path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict) or not isinstance(raw.get("entries"), list):
                    raise ValueError("Invalid journal index structure")
                loaded: list[JournalEntry] = []
                max_seq = 0
                for item in raw["entries"]:
                    if not isinstance(item, dict):
                        raise ValueError("Invalid journal entry")
                    entry = self._entry_from_dict(item)
                    if (self._dir / entry.snapshot_file).is_file():
                        loaded.append(entry)
                        m = _SNAP_NAME_RE.match(entry.snapshot_file)
                        if m:
                            max_seq = max(max_seq, int(m.group("seq")))
                self._entries = loaded
                self._seq = max_seq
                return
            except Exception as exc:
                logger.warning("Corrupt journal index.json (%s); rebuilding from snapshot files.", exc)

        self._rebuild_from_snap_files()

    def _rebuild_from_snap_files(self) -> None:
        """Scan .snap files in self._dir to reconstruct index entries in chronological order."""
        rebuilt: list[tuple[int, str, JournalEntry]] = []
        max_seq = 0
        if self._dir.is_dir():
            for snap_path in sorted(self._dir.glob("*.snap")):
                m = _SNAP_NAME_RE.match(snap_path.name)
                if not m:
                    continue
                try:
                    data = snap_path.read_bytes()
                except OSError:
                    continue
                safe_prefix = m.group("safe")
                utc_compact = m.group("utc")
                seq_num = int(m.group("seq"))
                max_seq = max(max_seq, seq_num)
                rel_path = _decode_rel_path(safe_prefix)
                digest = hashlib.sha256(data).hexdigest()
                entry = JournalEntry(
                    project_id=self._project_id,
                    rel_path=rel_path,
                    timestamp_utc=_compact_to_iso(utc_compact),
                    sha256=digest,
                    snapshot_file=snap_path.name,
                    app_version=self._app_version,
                    size_bytes=len(data),
                )
                rebuilt.append((seq_num, utc_compact, entry))

        # Sequence numbers only ever grow, so they order edits correctly even when the
        # wall clock stepped backwards between two snapshots (NTP fix, wrong BIOS clock).
        rebuilt.sort(key=lambda item: (item[0], item[1]))
        self._entries = [item[2] for item in rebuilt]
        self._seq = max_seq
        if self._entries or self._index_path.is_file():
            self._write_index()

    def _write_index(self) -> None:
        """Atomically persist index.json."""
        self._dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "project_id": self._project_id,
            "entries": [self._entry_to_dict(e) for e in self._entries],
        }
        atomic_write_text(self._index_path, json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def snapshot(self, rel_path: str, text: str) -> JournalEntry:
        """Write a UTF-8 recovery snapshot for rel_path unless identical to the latest snapshot."""
        self._load_or_rebuild_index()
        encoded = text.encode("utf-8")
        digest = hashlib.sha256(encoded).hexdigest()

        current_latest = self.latest(rel_path)
        if current_latest is not None and current_latest.sha256 == digest:
            return current_latest

        project_root = self._dir.parent.parent  # <root>/.pw/journal
        if not self._dir.is_dir() and not project_root.is_dir():
            # The project folder was moved or deleted while open: don't rebuild it (HPB-006).
            raise PersistenceError(
                "PROJECT_FOLDER_MISSING",
                "Couldn't keep a recovery copy: the project folder was moved, renamed or "
                "deleted while it was open. Your changes are still in the editor.",
                recovery_action="retry",
                detail=str(project_root),
            )
        self._dir.mkdir(parents=True, exist_ok=True)
        now = self._clock.utc_now()
        iso_utc = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        compact_utc = now.strftime("%Y%m%dT%H%M%SZ")
        self._seq += 1
        safe_name = _encode_rel_path(rel_path)
        snap_filename = f"{safe_name}__{compact_utc}__{self._seq:04d}.snap"
        snap_path = self._dir / snap_filename

        atomic_write_text(snap_path, text, encoding="utf-8")
        entry = JournalEntry(
            project_id=self._project_id,
            rel_path=rel_path,
            timestamp_utc=iso_utc,
            sha256=digest,
            snapshot_file=snap_filename,
            app_version=self._app_version,
            size_bytes=len(encoded),
        )
        self._entries.append(entry)
        self.prune()
        self._write_index()
        return entry

    def entries(self, rel_path: str) -> list[JournalEntry]:
        """Return all snapshots for rel_path ordered from oldest to newest."""
        self._load_or_rebuild_index()
        return [e for e in self._entries if e.rel_path == rel_path]

    def latest(self, rel_path: str) -> Optional[JournalEntry]:
        """Return the most recent JournalEntry for rel_path, or None if none exist."""
        file_entries = self.entries(rel_path)
        return file_entries[-1] if file_entries else None

    def read_snapshot(self, entry: JournalEntry) -> str:
        """Read the UTF-8 text of the snapshot file referenced by entry."""
        snap_path = self._dir / entry.snapshot_file
        try:
            return snap_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise PersistenceError(
                "SNAPSHOT_MISSING",
                f"Could not read recovery snapshot for {entry.rel_path}.",
                recovery_action="discard",
                detail=str(exc),
                cause=exc,
            ) from exc

    def _is_disk_newer(self, entry: JournalEntry, disk_mtime: Optional[float]) -> bool:
        """Return True when disk_mtime is strictly newer than the snapshot."""
        if disk_mtime is None:
            return False
        snap_mtime: Optional[float] = None
        try:
            snap_mtime = (self._dir / entry.snapshot_file).stat().st_mtime
        except OSError:
            snap_mtime = None
        entry_ts = _parse_utc_timestamp(entry.timestamp_utc)
        if snap_mtime is not None and entry_ts is not None:
            if abs(snap_mtime - entry_ts) < 5.0:
                return disk_mtime > snap_mtime
            if abs(disk_mtime - entry_ts) < abs(disk_mtime - snap_mtime):
                return disk_mtime > entry_ts
            return disk_mtime > snap_mtime
        if snap_mtime is not None:
            return disk_mtime > snap_mtime
        if entry_ts is not None:
            return disk_mtime > entry_ts
        return False

    def pending(
        self,
        read_current_sha: Callable[[str], Optional[str]],
        *,
        stale_lock: bool = False,
        read_current_mtime: Optional[Callable[[str], Optional[float]]] = None,
    ) -> list[RecoveryCandidate]:
        """Return recovery candidates where latest snapshot differs from disk, file is missing, or stale_lock is True."""
        self._load_or_rebuild_index()
        latest_by_path: dict[str, JournalEntry] = {}
        for e in self._entries:
            latest_by_path[e.rel_path] = e

        candidates: list[RecoveryCandidate] = []
        for rel_path, latest_entry in latest_by_path.items():
            disk_sha = read_current_sha(rel_path)
            if disk_sha is None:
                candidates.append(
                    RecoveryCandidate(
                        rel_path=rel_path,
                        entry=latest_entry,
                        reason="file_missing",
                    )
                )
            elif disk_sha != latest_entry.sha256:
                disk_mtime = (
                    read_current_mtime(rel_path) if read_current_mtime is not None else None
                )
                reason = (
                    "file_newer_than_snapshot"
                    if self._is_disk_newer(latest_entry, disk_mtime)
                    else "journal_newer_than_file"
                )
                candidates.append(
                    RecoveryCandidate(
                        rel_path=rel_path,
                        entry=latest_entry,
                        reason=reason,
                    )
                )
            elif stale_lock:
                candidates.append(
                    RecoveryCandidate(
                        rel_path=rel_path,
                        entry=latest_entry,
                        reason="stale_lock",
                    )
                )
        return candidates

    def _delete_entry_file(self, entry: JournalEntry) -> None:
        """Remove a snapshot file from disk without raising if already gone."""
        try:
            (self._dir / entry.snapshot_file).unlink(missing_ok=True)
        except OSError:
            pass

    def confirm_saved(self, rel_path: str, saved_sha256: str) -> None:
        """Delete all snapshots for rel_path only if the latest snapshot's sha256 matches saved_sha256."""
        self._load_or_rebuild_index()
        latest_entry = self.latest(rel_path)
        if latest_entry is None or latest_entry.sha256 != saved_sha256:
            return

        remaining: list[JournalEntry] = []
        for e in self._entries:
            if e.rel_path == rel_path:
                self._delete_entry_file(e)
            else:
                remaining.append(e)
        self._entries = remaining
        self._write_index()

    def discard(self, rel_path: Optional[str] = None) -> None:
        """Explicitly discard snapshots and index entries for one file or all files."""
        self._load_or_rebuild_index()
        if rel_path is None:
            for e in self._entries:
                self._delete_entry_file(e)
            self._entries = []
        else:
            remaining: list[JournalEntry] = []
            for e in self._entries:
                if e.rel_path == rel_path:
                    self._delete_entry_file(e)
                else:
                    remaining.append(e)
            self._entries = remaining
        if self._dir.exists():
            self._write_index()

    def prune(self) -> None:
        """Enforce per-file snapshot count cap and global total byte cap, evicting oldest first."""
        by_file: dict[str, list[JournalEntry]] = {}
        for e in self._entries:
            by_file.setdefault(e.rel_path, []).append(e)

        to_remove: set[str] = set()
        for rel_path, file_list in by_file.items():
            if len(file_list) > self._max_per_file:
                excess = len(file_list) - self._max_per_file
                for old_entry in file_list[:excess]:
                    to_remove.add(old_entry.snapshot_file)
                    self._delete_entry_file(old_entry)

        kept = [e for e in self._entries if e.snapshot_file not in to_remove]

        total_bytes = sum(e.size_bytes for e in kept)
        while total_bytes > self._max_total_bytes and len(kept) > 0:
            oldest = kept.pop(0)
            total_bytes -= oldest.size_bytes
            self._delete_entry_file(oldest)

        if len(kept) != len(self._entries):
            self._entries = kept
            if self._dir.exists():
                self._write_index()
        else:
            self._entries = kept
