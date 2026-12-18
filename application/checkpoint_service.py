from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from contracts.errors import ValidationError
from contracts.ports import Clock
from contracts.view_states import RunSummary, ToolchainInfo
from core.atomicio import atomic_write_text
from infrastructure.persistence.journal import RecoveryJournal


@dataclass(frozen=True)
class CheckpointEntry:
    """Immutable metadata for a named classroom code checkpoint."""

    id: str
    rel_path: str
    label: str
    created_utc: str
    sha256: str
    line_count: int


@dataclass(frozen=True)
class RunHistoryEntry:
    """Immutable summary of a completed program execution or build."""

    run_id: str
    timestamp_utc: str
    source_file: str
    command_preview: str
    elapsed_s: float
    summary: RunSummary
    toolchain: ToolchainInfo


class CheckpointService:
    """Manage named code checkpoints in .pw/checkpoints/ and bounded run history."""

    def __init__(self, clock: Clock, *, max_run_history: int = 25) -> None:
        self._clock = clock
        self._max_run_history = max(1, int(max_run_history))
        self._run_history: list[RunHistoryEntry] = []

    def _dir(self, project_root: Path) -> Path:
        return project_root / ".pw" / "checkpoints"

    def _index_path(self, project_root: Path) -> Path:
        return self._dir(project_root) / "index.json"

    def _load_entries(self, project_root: Path) -> list[CheckpointEntry]:
        idx_path = self._index_path(project_root)
        if not idx_path.is_file():
            return []
        try:
            raw = json.loads(idx_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError):
            return []
        if not isinstance(raw, list):
            return []
        out: list[CheckpointEntry] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            raw_cid = item.get("id")
            raw_rel = item.get("rel_path")
            raw_lbl = item.get("label")
            if not (isinstance(raw_cid, str) and isinstance(raw_rel, str) and isinstance(raw_lbl, str)):
                continue
            cid = raw_cid.strip()
            rel = raw_rel.strip()
            lbl = raw_lbl.strip()
            if not (cid and rel and lbl):
                continue
            raw_lc = item.get("line_count", 0)
            if isinstance(raw_lc, bool):
                continue
            try:
                line_count = max(0, int(raw_lc))
            except (TypeError, ValueError, OverflowError):
                continue
            out.append(
                CheckpointEntry(
                    id=cid,
                    rel_path=rel,
                    label=lbl,
                    created_utc=str(item.get("created_utc") or ""),
                    sha256=str(item.get("sha256") or ""),
                    line_count=line_count,
                )
            )
        return out

    def _save_entries(self, project_root: Path, entries: list[CheckpointEntry]) -> None:
        cp_dir = self._dir(project_root)
        cp_dir.mkdir(parents=True, exist_ok=True)
        payload = [
            {
                "id": e.id,
                "rel_path": e.rel_path,
                "label": e.label,
                "created_utc": e.created_utc,
                "sha256": e.sha256,
                "line_count": e.line_count,
            }
            for e in entries
        ]
        atomic_write_text(self._index_path(project_root), json.dumps(payload, indent=2) + "\n")

    def create(
        self,
        project_root: Path,
        *,
        rel_path: str,
        label: str,
        content: str,
    ) -> CheckpointEntry:
        """Atomically save a named code checkpoint for rel_path."""
        clean_label = label.strip()
        if not clean_label:
            raise ValidationError("EMPTY_CHECKPOINT_LABEL", "Enter a name for the checkpoint.")
        if not rel_path.strip():
            raise ValidationError("NO_ACTIVE_FILE", "Open a code file before creating a checkpoint.")

        cp_dir = self._dir(project_root)
        cp_dir.mkdir(parents=True, exist_ok=True)
        cid = uuid.uuid4().hex[:12]
        snap_path = cp_dir / f"{cid}.snap"
        atomic_write_text(snap_path, content)

        entry = CheckpointEntry(
            id=cid,
            rel_path=rel_path,
            label=clean_label,
            created_utc=self._clock.utc_now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
            line_count=max(1, len(content.splitlines())) if content else 0,
        )
        entries = self._load_entries(project_root)
        entries.append(entry)
        self._save_entries(project_root, entries)
        return entry

    def list_checkpoints(
        self,
        project_root: Optional[Path],
        *,
        rel_path: Optional[str] = None,
    ) -> Tuple[CheckpointEntry, ...]:
        """Return checkpoints in newest-first order, optionally filtered to rel_path."""
        if project_root is None:
            return ()
        entries = self._load_entries(project_root)
        if rel_path is not None:
            entries = [e for e in entries if e.rel_path == rel_path]
        return tuple(reversed(entries))

    def restore(
        self,
        project_root: Path,
        checkpoint_id: str,
        *,
        current_content: str,
        journal: Optional[RecoveryJournal] = None,
    ) -> Tuple[CheckpointEntry, str]:
        """Snapshot current_content to journal first, then return (entry, restored_text)."""
        entries = self._load_entries(project_root)
        entry = next((e for e in entries if e.id == checkpoint_id), None)
        if entry is None:
            raise ValidationError("CHECKPOINT_NOT_FOUND", "The selected checkpoint was not found.")
        snap_path = self._dir(project_root) / f"{entry.id}.snap"
        if not snap_path.is_file():
            raise ValidationError(
                "CHECKPOINT_MISSING_DATA",
                f"Snapshot file for checkpoint '{entry.label}' is missing.",
            )
        try:
            restored_text = snap_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            # A killed save, a full disk or a sync client can leave a half-written file.
            raise ValidationError(
                "CHECKPOINT_UNREADABLE",
                f"The checkpoint '{entry.label}' is damaged and can't be restored. "
                "Your file and your other checkpoints are unchanged.",
                detail=str(exc),
            ) from exc
        if journal is not None:
            journal.snapshot(entry.rel_path, current_content)
        return entry, restored_text

    def delete(self, project_root: Path, checkpoint_id: str) -> bool:
        """Delete a named checkpoint and its snapshot file."""
        entries = self._load_entries(project_root)
        kept = [e for e in entries if e.id != checkpoint_id]
        if len(kept) == len(entries):
            return False
        snap_path = self._dir(project_root) / f"{checkpoint_id}.snap"
        try:
            if snap_path.is_file():
                snap_path.unlink()
        except OSError:
            pass
        self._save_entries(project_root, kept)
        return True

    def record_run(self, entry: RunHistoryEntry) -> None:
        """Record a completed run into the bounded in-memory run history."""
        self._run_history.append(entry)
        if len(self._run_history) > self._max_run_history:
            del self._run_history[: len(self._run_history) - self._max_run_history]

    def run_history(self) -> Tuple[RunHistoryEntry, ...]:
        """Return run history entries in newest-first order."""
        return tuple(reversed(self._run_history))

    def clear_run_history(self) -> None:
        """Clear recorded run history."""
        self._run_history.clear()
