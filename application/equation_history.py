"""Equation history store (P4-32): ``.pw/equations/history.jsonl`` plus one asset per equation
(``<id>.ink.json`` for strokes, ``<id>.png`` for a cropped picture). Qt-free; writes are atomic."""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from core.atomicio import atomic_write_bytes, atomic_write_text
from domain.equation_history import EquationRecord, edit_trail, new_id, parse_history, search

_log = logging.getLogger(__name__)
MAX_ASSET_BYTES = 8 * 1024 * 1024


class EquationHistoryService:
    def __init__(self, root: Callable[[], Optional[Path]], enabled: Callable[[], bool] = lambda: True,
                 now_iso: Callable[[], str] = lambda: datetime.now().astimezone().isoformat(timespec="seconds")) -> None:
        self._root = root
        self._enabled = enabled
        self._now = now_iso

    def _dir(self) -> Optional[Path]:
        r = self._root()
        return None if r is None else r / ".pw" / "equations"

    @property
    def enabled(self) -> bool:
        return bool(self._enabled()) and self._dir() is not None

    def records(self) -> List[EquationRecord]:
        d = self._dir()
        if d is None or not (d / "history.jsonl").is_file():
            return []
        text = (d / "history.jsonl").read_text(encoding="utf-8", errors="replace")
        recs, _bad = parse_history(text.split("\n"))  # JSONL: not splitlines() (U+2028 in LaTeX)
        return sorted(recs, key=lambda r: r.created, reverse=True)

    def find(self, query: str = "") -> List[EquationRecord]:
        return search(self.records(), query)

    def get(self, eq_id: str) -> Optional[EquationRecord]:
        return next((r for r in self.records() if r.id == eq_id), None)

    def asset_path(self, rec: EquationRecord) -> Optional[Path]:
        d = self._dir()
        if d is None or not rec.asset:
            return None
        p = d / rec.asset
        return p if p.is_file() else None

    def ink_strokes(self, rec: EquationRecord) -> List[List[Tuple[float, float]]]:
        p = self.asset_path(rec)
        if p is None or not rec.asset.endswith(".ink.json"):
            return []
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            return [[(float(x), float(y)) for x, y in s] for s in raw.get("strokes", [])]
        except (ValueError, TypeError):
            return []

    def record(
        self,
        source: str,
        final_latex: str,
        *,
        display: bool = False,
        recogniser: str = "",
        candidates: Sequence[Tuple[str, float]] = (),
        picked: Optional[str] = None,
        typed: Sequence[str] = (),
        ink: Optional[Sequence[Sequence[Tuple[float, float]]]] = None,
        png: Optional[bytes] = None,
    ) -> Optional[EquationRecord]:
        """Save one inserted equation with its provenance. Returns None when history is off."""
        if not self.enabled or not final_latex.strip():
            return None
        d = self._dir()
        d.mkdir(parents=True, exist_ok=True)
        eq_id = new_id()
        asset = ""
        if ink:
            asset = f"{eq_id}.ink.json"
            atomic_write_text(d / asset, json.dumps({"strokes": [[[round(x, 1), round(y, 1)] for x, y in s] for s in ink]}))
        elif png and len(png) <= MAX_ASSET_BYTES:
            asset = f"{eq_id}.png"
            atomic_write_bytes(d / asset, png)
        conf = next((c for t, c in candidates if t == picked), None) if picked else None
        rec = EquationRecord(eq_id, self._now(), source, final_latex.strip(), display, recogniser, conf,
                             tuple((t, float(c)) for t, c in candidates)[:5], edit_trail(picked, final_latex.strip(), typed),
                             asset)
        self._append(rec.to_json())
        return rec

    def delete(self, eq_id: str) -> bool:
        d = self._dir()
        if d is None:
            return False
        recs = [r for r in self.records() if r.id != eq_id]
        gone = self.get(eq_id)
        if gone is None:
            return False
        atomic_write_text(d / "history.jsonl", "".join(r.to_json() + "\n" for r in sorted(recs, key=lambda r: r.created)))
        if gone.asset:
            try:
                (d / gone.asset).unlink()
            except FileNotFoundError:
                pass
        return True

    def _append(self, line: str) -> None:
        p = self._dir() / "history.jsonl"
        # Bytes, so one damaged (non-UTF-8) line never blocks new records or gets rewritten.
        old = p.read_bytes() if p.is_file() else b""
        if old and not old.endswith(b"\n"):
            old += b"\n"
        atomic_write_bytes(p, old + (line + "\n").encode("utf-8"))
