"""Append-only JSON-lines store for the session timeline (P3-22).

Each batch is written with a single ``write()`` on a file opened in append mode, then
flushed and fsync'd, so a crash can tear at most the last line (the reader skips it).
Rewrites (deleting one session) go through ``core.atomicio.atomic_write_text``.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Sequence

from core.atomicio import atomic_write_text

MAX_TIMELINE_BYTES = 200 * 1024 * 1024


class JsonlTimelineStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def append_lines(self, lines: Sequence[str]) -> int:
        if not lines:
            return 0
        payload = "".join(line.replace("\n", " ") + "\n" for line in lines).encode("utf-8")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # a torn previous tail must not glue onto our first line
        needs_nl = False
        try:
            if self.path.stat().st_size > 0:
                with open(self.path, "rb") as fh:
                    fh.seek(-1, os.SEEK_END)
                    needs_nl = fh.read(1) != b"\n"
        except FileNotFoundError:
            pass
        with open(self.path, "ab") as fh:
            fh.write((b"\n" if needs_nl else b"") + payload)
            fh.flush()
            os.fsync(fh.fileno())
        return len(lines)

    def read_text(self) -> str:
        try:
            if self.path.stat().st_size > MAX_TIMELINE_BYTES:
                raise ValueError("The session timeline is too large to open.")
            return self.path.read_bytes().decode("utf-8", errors="replace")
        except FileNotFoundError:
            return ""

    def rewrite(self, lines: Sequence[str]) -> None:
        if lines:
            atomic_write_text(self.path, "".join(line + "\n" for line in lines))
        else:
            self.delete()

    def delete(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass

    def size(self) -> int:
        try:
            return self.path.stat().st_size
        except FileNotFoundError:
            return 0
