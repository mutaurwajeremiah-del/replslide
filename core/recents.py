from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from contracts.ports import Clock
from core.atomicio import atomic_write_text
from core.pathsafe import normalize_for_compare

_SCHEMA_VERSION: int = 1


@dataclass(frozen=True)
class RecentEntry:
    """Single recent-project record displayed in the start screen and File menu."""

    path: str
    name: str
    last_opened_utc: str
    missing: bool = False


class RecentProjects:
    """Persisted recent-project list stored beside settings.json without touching project files."""

    def __init__(
        self,
        path: Path,
        clock: Clock,
        *,
        max_len: Callable[[], int] = lambda: 10,
        exists: Callable[[str], bool] = lambda p: Path(p).exists(),
    ) -> None:
        """Initialize the recent-project list backed by path and an injected clock."""
        self._path = path
        self._clock = clock
        self._max_len = max_len
        self._exists = exists
        self._items: list[RecentEntry] = []

    def load(self) -> None:
        """Load recent entries from disk, falling back to an empty list if missing or corrupt."""
        self._items = []
        if not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError):
            return
        if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
            return

        loaded: list[RecentEntry] = []
        for item in raw["items"]:
            if not isinstance(item, dict):
                continue
            item_path = item.get("path")
            item_name = item.get("name")
            opened = item.get("last_opened_utc")
            if isinstance(item_path, str) and isinstance(item_name, str) and isinstance(opened, str):
                loaded.append(
                    RecentEntry(path=item_path, name=item_name, last_opened_utc=opened)
                )
        self._items = loaded

    def add(self, path: str, name: str) -> None:
        """Insert or promote a project to the front of the list and persist it."""
        norm = normalize_for_compare(path)
        remaining = [e for e in self._items if normalize_for_compare(e.path) != norm]
        entry = RecentEntry(
            path=path,
            name=name,
            last_opened_utc=self._clock.utc_now().isoformat(),
        )
        limit = max(0, self._max_len())
        self._items = [entry, *remaining][:limit]
        self._save()

    def remove(self, path: str) -> None:
        """Remove a project from the recent list without touching any files on disk."""
        norm = normalize_for_compare(path)
        self._items = [e for e in self._items if normalize_for_compare(e.path) != norm]
        self._save()

    def entries(self) -> list[RecentEntry]:
        """Return recent entries with the missing flag recomputed via exists()."""
        return [
            RecentEntry(
                path=e.path,
                name=e.name,
                last_opened_utc=e.last_opened_utc,
                missing=not self._exists(e.path),
            )
            for e in self._items
        ]

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": _SCHEMA_VERSION,
            "items": [
                {
                    "path": e.path,
                    "name": e.name,
                    "last_opened_utc": e.last_opened_utc,
                }
                for e in self._items
            ],
        }
        atomic_write_text(self._path, json.dumps(payload, indent=2) + "\n")
