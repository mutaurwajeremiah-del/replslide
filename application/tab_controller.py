# NOTE: close() of an unknown path is a no-op; activate/set_dirty/move of an unknown path raise ValidationError; read-only queries on unknown paths answer False.
from __future__ import annotations

from pathlib import PureWindowsPath
from typing import List, Optional, Set

from contracts.errors import ValidationError


def _basename(path: str) -> str:
    # PureWindowsPath understands both "/" and "\\", so names look right whichever OS built the path.
    return PureWindowsPath(path).name or path


class TabController:  # pure state for editor file tabs (no Qt)
    """Tab order, most-recently-used history, dirty flags and overflow for the editor."""

    def __init__(self) -> None:
        self._order: List[str] = []  # visual order
        self._mru: List[str] = []  # most recently used first; _mru[0] is the active tab
        self._dirty: Set[str] = set()
        self._read_only: Set[str] = set()
        self._walk_pos: Optional[int] = None  # position in _mru during an uncommitted Ctrl+Tab walk

    def open(self, path: str, *, read_only: bool = False, activate: bool = True) -> None:
        """Open a tab; an already-open path is only activated."""
        if path in self._order:
            if activate:
                self.activate(path)
            return
        self._order.append(path)
        if read_only:
            self._read_only.add(path)
        self._walk_pos = None
        if activate or not self._mru:
            self._mru.insert(0, path)  # a lone tab is always the active one
        else:
            self._mru.append(path)  # opened in the background: least recently used

    def close(self, path: str) -> Optional[str]:
        """Close a tab and return the path that becomes active (None when none are left)."""
        if path in self._order:
            self._order.remove(path)
            self._mru.remove(path)
            self._dirty.discard(path)
            self._read_only.discard(path)
            self._walk_pos = None
        return self.active

    def activate(self, path: str) -> None:
        """Make a tab the active one and the most recently used."""
        self._require(path)
        self._mru.remove(path)
        self._mru.insert(0, path)
        self._walk_pos = None

    def set_dirty(self, path: str, dirty: bool) -> None:
        """Record whether a tab has unsaved changes."""
        self._require(path)
        if dirty:
            self._dirty.add(path)
        else:
            self._dirty.discard(path)

    def is_dirty(self, path: str) -> bool:
        """True when the tab has unsaved changes."""
        return path in self._dirty

    def is_read_only(self, path: str) -> bool:
        """True when the tab was opened read-only."""
        return path in self._read_only

    @property
    def active(self) -> Optional[str]:
        """The active tab's path, or None when no tab is open."""
        return self._mru[0] if self._mru else None

    @property
    def order(self) -> "list[str]":
        """Tab paths in visual order."""
        return list(self._order)

    def move(self, path: str, new_index: int) -> None:
        """Reorder a tab visually (the index is clamped); MRU order is unaffected."""
        self._require(path)
        self._order.remove(path)
        index = max(0, min(int(new_index), len(self._order)))
        self._order.insert(index, path)

    def mru_next(self) -> Optional[str]:
        """Ctrl+Tab target: one step further back in recent use; not committed until commit_mru()."""
        return self._walk(1)

    def mru_prev(self) -> Optional[str]:
        """Ctrl+Shift+Tab target: one step the other way round the recent-use cycle."""
        return self._walk(-1)

    def commit_mru(self) -> None:
        """Finish a Ctrl+Tab walk by activating the tab it landed on."""
        if self._walk_pos is not None:
            self.activate(self._mru[self._walk_pos])  # activate also ends the walk

    def overflow(self, visible_count: int) -> "list[str]":
        """Paths that do not fit in `visible_count` slots; the active tab always keeps a visible slot."""
        count = max(0, int(visible_count))
        if count >= len(self._order):
            return []
        shown = list(self._order)
        active = self.active
        if active is not None and count > 0:
            index = shown.index(active)
            if index >= count:
                # Swap rather than shift, so the other visible tabs keep their places.
                shown[index], shown[count - 1] = shown[count - 1], shown[index]
        return shown[count:]

    def needs_save_prompt(self, path: str) -> bool:
        """True when closing the tab would lose edits (dirty and writable)."""
        return path in self._dirty and path not in self._read_only

    def accessible_name(self, path: str) -> str:
        """Screen-reader name, e.g. 'main.c, unsaved changes' or 'sort_ref.c, read-only reference'."""
        parts = [_basename(path)]
        if path in self._read_only:
            parts.append("read-only reference")
        if path in self._dirty:
            parts.append("unsaved changes")
        return ", ".join(parts)

    def _walk(self, step: int) -> Optional[str]:
        if not self._mru:
            return None
        if len(self._mru) == 1:
            return self._mru[0]
        pos = 0 if self._walk_pos is None else self._walk_pos
        self._walk_pos = (pos + step) % len(self._mru)
        return self._mru[self._walk_pos]

    def _require(self, path: str) -> None:
        if path not in self._order:
            raise ValidationError("UNKNOWN_TAB", f"The tab {_basename(path)} is not open.")
