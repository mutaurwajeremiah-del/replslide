"""One colour per code file, the same everywhere: graphs, legends and the projector caption.

A file keeps its colour for the whole lesson because colours are given out in the order of
the project's runnable files (sorted), not in the order a chart happens to list them.
"""
from __future__ import annotations

import random
import zlib
from pathlib import PurePath
from typing import Callable, Iterable, Mapping, Optional

from PySide6.QtGui import QColor

# The colours are theme tokens "file-1" … "file-8" (design/design_tokens.json): Okabe-Ito
# hues first, apart for common colour blindness, darker on the light theme so that every one
# reads on white.
PALETTE_SIZE = 8
PALETTE: tuple[str, ...] = tuple(f"file-{i}" for i in range(1, PALETTE_SIZE + 1))
PALETTE_END: tuple[str, ...] = tuple(f"file-{i}-end" for i in range(1, PALETTE_SIZE + 1))
_PHI = 0.6180339887498949


def _theme_is_dark(colors: Optional[Mapping[str, str]] = None) -> bool:
    if colors is None:
        from ui import chrome

        colors = chrome.current_colors()
    bg = QColor(str((colors or {}).get("bg") or ""))
    if not bg.isValid():
        return True
    return bg.lightnessF() < 0.5


def _distinct_hsl_hex(slot: int, *, dark: bool, hue_offset: float = 0.0, hue_delta: float = 0.0) -> str:
    hue = (hue_offset + slot * _PHI + hue_delta) % 1.0
    sat = 0.78 if dark else 0.74
    light = 0.66 if dark else 0.42
    return QColor.fromHslF(hue, sat, light).name()


def palette_hex(index: int, colors: Optional[Mapping[str, str]] = None) -> str:
    """The current theme's colour for palette slot ``index``."""
    if colors is None:
        from ui import chrome

        colors = chrome.current_colors()
    return colors.get(PALETTE[index % PALETTE_SIZE]) or colors.get("accent", "")


def palette_gradient_hex(index: int, colors: Optional[Mapping[str, str]] = None) -> tuple[str, str]:
    """Return ``(start_hex, end_hex)`` for palette slot ``index``."""
    if colors is None:
        from ui import chrome

        colors = chrome.current_colors()
    slot = index % PALETTE_SIZE
    start = colors.get(PALETTE[slot]) or colors.get("accent", "")
    end = colors.get(PALETTE_END[slot]) or start
    return start, end


def _key(path: str) -> str:
    return PurePath(str(path).replace("\\", "/")).as_posix().lower()


def color_index(path: str, project_files: Iterable[str]) -> int:
    """Index into PALETTE for ``path``: its place among the project's files, else a hash."""
    ordered = sorted({_key(p) for p in project_files})
    key = _key(path)
    if key in ordered:
        return ordered.index(key) % len(PALETTE)
    # Listed relative to src/ (benchmark ids) or another folder: match the path's tail.
    tails = [p for p in ordered if p.endswith("/" + key)]
    if len(tails) == 1:
        return ordered.index(tails[0]) % len(PALETTE)
    # Not a project file (or listed under another relative path): match on the file name.
    names = [PurePath(p).name for p in ordered]
    name = PurePath(key).name
    if names.count(name) == 1:
        return names.index(name) % len(PALETTE)
    return zlib.crc32(key.encode("utf-8")) % len(PALETTE)


class FileColors:
    """Unique, persistent per-file colour lookup bound to the open project."""

    def __init__(self, project_files: Callable[[], Iterable[str]], *, seed: Optional[int] = None) -> None:
        self._files = project_files
        self._assigned: dict[str, int] = {}
        self._first_slots: list[int] = list(range(PALETTE_SIZE))
        self._hue_offset: float = 0.0
        self.reset(seed=seed)

    def reset(self, *, seed: Optional[int] = None) -> None:
        """Clear file assignments and pick a fresh random slot order for a new project."""
        rng = random.Random(seed)
        slots = list(range(PALETTE_SIZE))
        rng.shuffle(slots)
        self._first_slots = slots
        self._hue_offset = rng.random()
        self._assigned = {}

    def _slot_for(self, path: str) -> int:
        try:
            current_files = sorted({_key(p) for p in self._files() if p})
        except Exception:
            current_files = []
        for fkey in current_files:
            if fkey not in self._assigned:
                self._assigned[fkey] = len(self._assigned)

        key = _key(path)
        if key in self._assigned:
            return self._assigned[key]
        tails = [p for p in self._assigned if p.endswith("/" + key)]
        if len(tails) == 1:
            return self._assigned[tails[0]]
        names = [(p, PurePath(p).name) for p in self._assigned]
        name = PurePath(key).name
        name_hits = [p for p, n in names if n == name]
        if len(name_hits) == 1:
            return self._assigned[name_hits[0]]

        slot = len(self._assigned)
        self._assigned[key] = slot
        return slot

    def hex(self, path: Optional[str]) -> str:
        from ui import chrome

        colors = chrome.current_colors()
        is_dark = _theme_is_dark(colors)
        if not path:
            slot = self._first_slots[0]
            return palette_hex(slot, colors) or _distinct_hsl_hex(slot, dark=is_dark, hue_offset=self._hue_offset)
        slot = self._slot_for(path)
        if slot < PALETTE_SIZE:
            p_slot = self._first_slots[slot]
            val = palette_hex(p_slot, colors)
            if val:
                return val
        return _distinct_hsl_hex(slot, dark=is_dark, hue_offset=self._hue_offset)

    def color(self, path: Optional[str]) -> QColor:
        return QColor(self.hex(path))

    def gradient_hex(self, path: Optional[str]) -> tuple[str, str]:
        from ui import chrome

        colors = chrome.current_colors()
        is_dark = _theme_is_dark(colors)
        if not path:
            p_slot = self._first_slots[0]
            s, e = palette_gradient_hex(p_slot, colors)
            if s:
                return s, e
            s = _distinct_hsl_hex(p_slot, dark=is_dark, hue_offset=self._hue_offset)
            e = _distinct_hsl_hex(p_slot, dark=is_dark, hue_offset=self._hue_offset, hue_delta=0.05)
            return s, e
        slot = self._slot_for(path)
        if slot < PALETTE_SIZE:
            p_slot = self._first_slots[slot]
            s, e = palette_gradient_hex(p_slot, colors)
            if s:
                return s, e
        s = _distinct_hsl_hex(slot, dark=is_dark, hue_offset=self._hue_offset)
        e = _distinct_hsl_hex(slot, dark=is_dark, hue_offset=self._hue_offset, hue_delta=0.05)
        return s, e

    def gradient(self, path: Optional[str]) -> tuple[QColor, QColor]:
        start, end = self.gradient_hex(path)
        return QColor(start), QColor(end)
