"""One colour per code file, the same everywhere: graphs, legends and the projector caption.

A file keeps its colour for the whole lesson because colours are given out in the order of
the project's runnable files (sorted), not in the order a chart happens to list them.
"""
from __future__ import annotations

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
    """Colour lookup bound to the open project's file list."""

    def __init__(self, project_files: Callable[[], Iterable[str]]) -> None:
        self._files = project_files

    def hex(self, path: Optional[str]) -> str:
        if not path:
            return palette_hex(0)
        try:
            files = list(self._files())
        except Exception:
            files = []
        return palette_hex(color_index(path, files))

    def color(self, path: Optional[str]) -> QColor:
        return QColor(self.hex(path))

    def gradient_hex(self, path: Optional[str]) -> tuple[str, str]:
        if not path:
            return palette_gradient_hex(0)
        try:
            files = list(self._files())
        except Exception:
            files = []
        return palette_gradient_hex(color_index(path, files))

    def gradient(self, path: Optional[str]) -> tuple[QColor, QColor]:
        start, end = self.gradient_hex(path)
        return QColor(start), QColor(end)
