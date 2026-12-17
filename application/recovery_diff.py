"""Crash recovery shows what would change before restoring (Build File 3.2.6)."""
from __future__ import annotations

import difflib
from typing import Optional

MAX_DIFF_LINES = 400


def recovery_diff(rel_path: str, disk_text: Optional[str], recovered_text: str) -> str:
    """A unified diff from the file on disk to the recovered copy, in plain words when there
    is nothing to compare; long diffs are cut with a note."""
    if disk_text is not None and disk_text == recovered_text:
        return "The recovered copy is the same as the file on disk."
    old = (disk_text or "").splitlines(keepends=True)
    new = recovered_text.splitlines(keepends=True)
    lines = [ln.rstrip("\r\n") for ln in difflib.unified_diff(
        old, new, fromfile=f"{rel_path} (on disk)", tofile=f"{rel_path} (recovered)", n=2)]
    if disk_text is None:
        lines = ["The file is no longer on disk. Restoring creates it with:"] + lines[2:]
    if len(lines) > MAX_DIFF_LINES:
        rest = len(lines) - MAX_DIFF_LINES
        lines = lines[:MAX_DIFF_LINES] + [f"… {rest} more lines not shown"]
    return "\n".join(lines)
