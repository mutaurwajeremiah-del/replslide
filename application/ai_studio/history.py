"""Snapshots for undo: the lesson's state and the exact bytes of the files it had written."""
from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.atomicio import atomic_write_bytes, atomic_write_text

KEEP = 30  # an assistant editing over MCP makes one version per tool call
Snapshot = Tuple[str, Dict[str, Any], Dict[str, bytes]]  # label, state, path -> bytes


def digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def keep_copy(path: Path) -> Path:
    """Copy a file beside itself as "name (your edits).ext" before it is written over."""
    n = 1
    while True:
        tag = " (your edits)" if n == 1 else f" (your edits {n})"
        dest = path.with_name(f"{path.stem}{tag}{path.suffix}")
        if not dest.exists():
            break
        if dest.read_bytes() == path.read_bytes():
            return dest
        n += 1
    atomic_write_bytes(dest, path.read_bytes())
    return dest


class History:
    """The last few versions, on disk when there is a project folder, else in memory."""

    def __init__(self, folder: Optional[Path] = None) -> None:
        self._folder = Path(folder) if folder is not None else None
        self._held: List[Snapshot] = []
        self._marks: List[str] = []

    def _entries(self) -> List[Path]:
        if self._folder is None or not self._folder.is_dir():
            return []
        return sorted(p for p in self._folder.iterdir() if p.name.isdigit() and (p / "entry.json").is_file())

    def push(self, label: str, state: Dict[str, Any], files: Dict[str, bytes]) -> None:
        mark = uuid.uuid4().hex
        if self._folder is None:
            self._held = [*self._held, (label, state, dict(files))][-KEEP:]
            self._marks = [*self._marks, mark][-KEEP:]
            return
        entries = self._entries()
        target = self._folder / f"{int(entries[-1].name) + 1 if entries else 1:05d}"
        target.mkdir(parents=True, exist_ok=True)
        listed = []
        for i, (path, data) in enumerate(sorted(files.items())):
            atomic_write_bytes(target / f"f{i}", data)
            listed.append({"path": path, "blob": f"f{i}"})
        atomic_write_text(target / "entry.json", json.dumps({"label": label, "mark": mark, "state": state, "files": listed}, ensure_ascii=False))
        for old in self._entries()[:-KEEP]:
            shutil.rmtree(old, ignore_errors=True)  # our own snapshots only

    def mark(self) -> str:
        """Names the newest version, so a card can tell whether Undo would still take back its change."""
        if self._folder is None:
            return self._marks[-1] if self._marks else ""
        entries = self._entries()
        if not entries:
            return ""
        return str(json.loads((entries[-1] / "entry.json").read_text(encoding="utf-8")).get("mark", ""))

    def label(self) -> str:
        """What the next undo would take back ("" when there is nothing)."""
        if self._folder is None:
            return self._held[-1][0] if self._held else ""
        entries = self._entries()
        if not entries:
            return ""
        return str(json.loads((entries[-1] / "entry.json").read_text(encoding="utf-8")).get("label", ""))

    def peek(self) -> Optional[Snapshot]:
        """The newest version, still kept until ``drop``."""
        if self._folder is None:
            return self._held[-1] if self._held else None
        entries = self._entries()
        if not entries:
            return None
        entry = entries[-1]
        data = json.loads((entry / "entry.json").read_text(encoding="utf-8"))
        files = {f["path"]: (entry / f["blob"]).read_bytes() for f in data.get("files", [])}
        return str(data.get("label", "")), data.get("state", {}), files

    def drop(self) -> None:
        """Forget the newest version."""
        if self._folder is None:
            if self._held:
                self._held.pop()
                self._marks.pop()
            return
        entries = self._entries()
        if entries:
            shutil.rmtree(entries[-1], ignore_errors=True)  # our own snapshot only
