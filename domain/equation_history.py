"""Equation history & provenance (P4-32). Qt-free.

Every equation inserted into Notes (from the Equation Editor, Math Ink or a picture) gets a
record that links its source (the ink strokes or the cropped picture), the recogniser's
candidates and confidence, the lecturer's edits, and the final LaTeX. The Notes text carries
an invisible link ``<!-- eq:ID -->`` right after the equation, so a formula on a slide's
notes can always be traced back to where it came from.
"""
from __future__ import annotations

import json
import math
import re
import secrets
from dataclasses import asdict, dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

SOURCES = {"editor": "Equation Editor", "ink": "Math Ink (handwriting)", "image": "Picture", "typed": "Typed"}
MAX_EDITS = 20
_MARK = re.compile(r"<!-- eq:([0-9a-f]{8,16}) -->")


@dataclass(frozen=True)
class EquationRecord:
    id: str
    created: str  # ISO time
    source: str  # editor | ink | image | typed
    final_latex: str
    display: bool = False
    recogniser: str = ""
    confidence: Optional[float] = None  # of the picked candidate, when recognised
    candidates: Tuple[Tuple[str, float], ...] = ()
    edits: Tuple[Tuple[str, str], ...] = ()  # (what, latex) in order: candidate, edited, built
    asset: str = ""  # file name in .pw/equations/ (ink JSON or PNG), "" when none

    def to_json(self) -> str:
        d = asdict(self)
        d["candidates"] = [list(c) for c in self.candidates]
        d["edits"] = [list(e) for e in self.edits]
        return json.dumps(d, ensure_ascii=False)

    @staticmethod
    def from_json(line: str) -> Optional["EquationRecord"]:
        try:
            d = json.loads(line)
            if not isinstance(d, dict) or d.get("source") not in SOURCES or not _valid_id(str(d.get("id", ""))):
                return None
            asset = str(d.get("asset", ""))
            if asset and not re.fullmatch(r"[0-9a-f]{8,16}\.(ink\.json|png)", asset):
                asset = ""  # never follow a path from a file
            conf = _confidence(d.get("confidence"))
            cands = tuple(
                (str(a), c) for a, b in d.get("candidates", []) if (c := _confidence(b)) is not None
            )
            return EquationRecord(
                str(d["id"]), str(d.get("created", "")), str(d["source"]), str(d.get("final_latex", "")),
                bool(d.get("display")), str(d.get("recogniser", "")),
                conf,
                cands,
                tuple((str(a), str(b)) for a, b in d.get("edits", [])), asset)
        except (ValueError, TypeError, KeyError, RecursionError):
            return None


def _confidence(v) -> Optional[float]:
    """0..1, or None for anything else (bool, NaN, Infinity, strings) read from the file."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return min(1.0, max(0.0, f)) if math.isfinite(f) else None


def _valid_id(i: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-f]{8,16}", i))


def new_id() -> str:
    return secrets.token_hex(5)


def link_marker(eq_id: str) -> str:
    return f"<!-- eq:{eq_id} -->"


def linked_ids(notes: str) -> List[str]:
    return _MARK.findall(notes or "")


def marker_position(notes: str, eq_id: str) -> int:
    """Offset of the equation's link in the notes, or -1 (e.g. the lecturer deleted it)."""
    return (notes or "").find(link_marker(eq_id))


def edit_trail(candidate: Optional[str], final: str, typed: Sequence[str] = ()) -> Tuple[Tuple[str, str], ...]:
    """The provenance chain: the recogniser's pick, distinct intermediate edits, the final."""
    out: List[Tuple[str, str]] = []
    if candidate:
        out.append(("recognised", candidate))
    for t in typed:
        t = t.strip()
        if t and (not out or out[-1][1] != t) and t != final:
            out.append(("edited", t))
    if not out or out[-1][1] != final:
        out.append(("final", final))
    return tuple(out[-MAX_EDITS:])


def parse_history(lines: Iterable[str]) -> Tuple[List[EquationRecord], int]:
    recs: Dict[str, EquationRecord] = {}
    bad = 0
    for ln in lines:
        if not ln.strip():
            continue
        r = EquationRecord.from_json(ln)
        if r is None:
            bad += 1
        else:
            recs[r.id] = r  # last write wins
    return list(recs.values()), bad


def search(records: Sequence[EquationRecord], query: str) -> List[EquationRecord]:
    q = query.strip().lower()
    return [r for r in records if not q or q in r.final_latex.lower() or q in SOURCES[r.source].lower()
            or q in r.recogniser.lower()]
