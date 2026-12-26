"""A record of the calls made to a model: when, to whom, how big and how it ended.

Never the text that was sent or received, and never a key.
"""
from __future__ import annotations

import json
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.atomicio import atomic_write_text

KEEP = 500


class CallLog:
    """On disk when there is a project folder, else for this run only."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self._path = Path(path) if path is not None else None
        self._held: deque = deque(maxlen=KEEP)

    def add(self, *, kind: str, provider: str, model: str, seconds: float, outcome: str, input_tokens: int = 0, output_tokens: int = 0) -> None:
        entry = {
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "kind": kind, "provider": provider, "model": model,
            "seconds": round(seconds, 1), "input_tokens": int(input_tokens), "output_tokens": int(output_tokens), "outcome": outcome,
        }
        if self._path is None:
            self._held.append(entry)
            return
        try:
            kept = self.read()[-(KEEP - 1):]
            atomic_write_text(self._path, "".join(json.dumps(e) + "\n" for e in [*kept, entry]))
        except OSError:
            pass  # a record that cannot be written must not fail the lesson

    def read(self) -> List[Dict[str, Any]]:
        if self._path is None:
            return list(self._held)
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            return []
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out
