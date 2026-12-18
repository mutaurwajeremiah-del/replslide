"""Session timeline model for Live Coding Time-Travel & Session Replay (P3-22). Qt-free.

The timeline is a JSON-lines log (``.pw/session_timeline.jsonl``). One line is one event:

* ``{"k":"session","id":…,"started":…}``: a recording session starts (t = 0)
* ``{"k":"snap","t":…,"f":file,"x":text}``: the full text of a file (base for deltas)
* ``{"k":"d","t":…,"f":file,"p":pos,"r":removed_len,"i":inserted}``: an edit
* ``{"k":"m","t":…,"kind":…,"label":…}``: a marker (slide, run, build, whiteboard,
  checkpoint, chapter, pause, resume)

``t`` is seconds since that session started. Replaying a file's snapshot plus its deltas
reproduces the buffer exactly. Reading is tolerant: corrupt or truncated lines (a crash
mid-write leaves at most a torn last line) are skipped and counted.
"""
from __future__ import annotations

import difflib
import json
import math
from bisect import bisect_right
from dataclasses import dataclass, field
from typing import Iterable, Optional, Sequence, Tuple, Union

SCHEMA = 1
CHAPTER_KINDS = ("slide", "run", "build", "chapter", "checkpoint")


@dataclass(frozen=True)
class SessionStart:
    session: str
    started: str  # ISO wall-clock time
    t: float = 0.0


@dataclass(frozen=True)
class Snap:
    t: float
    file: str
    text: str


@dataclass(frozen=True)
class Delta:
    t: float
    file: str
    pos: int
    removed: int
    inserted: str


@dataclass(frozen=True)
class Marker:
    t: float
    kind: str
    label: str


Event = Union[SessionStart, Snap, Delta, Marker]


# ---------------------------------------------------------------- deltas

def compute_delta(old: str, new: str) -> Optional[Tuple[int, int, str]]:
    """Smallest single replace turning ``old`` into ``new``: (pos, removed_len, inserted).
    None when equal. Common prefix/suffix scan; O(n) in C-level slicing for typical edits."""
    if old == new:
        return None
    n_old, n_new = len(old), len(new)
    lo, hi = 0, min(n_old, n_new)
    # binary search for the common prefix (fast on long buffers)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if old[:mid] == new[:mid]:
            lo = mid
        else:
            hi = mid - 1
    pre = lo
    lo, hi = 0, min(n_old, n_new) - pre
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if old[n_old - mid:] == new[n_new - mid:]:
            lo = mid
        else:
            hi = mid - 1
    suf = lo
    return pre, n_old - pre - suf, new[pre:n_new - suf]


def apply_delta(text: str, pos: int, removed: int, inserted: str) -> str:
    if pos < 0 or removed < 0 or pos + removed > len(text):
        raise ValueError("delta does not fit the text")
    return text[:pos] + inserted + text[pos + removed:]


# ---------------------------------------------------------------- encoding

def encode(ev: Event) -> str:
    if isinstance(ev, SessionStart):
        d = {"k": "session", "v": SCHEMA, "id": ev.session, "started": ev.started, "t": 0}
    elif isinstance(ev, Snap):
        d = {"k": "snap", "t": round(ev.t, 3), "f": ev.file, "x": ev.text}
    elif isinstance(ev, Delta):
        d = {"k": "d", "t": round(ev.t, 3), "f": ev.file, "p": ev.pos, "r": ev.removed, "i": ev.inserted}
    elif isinstance(ev, Marker):
        d = {"k": "m", "t": round(ev.t, 3), "kind": ev.kind, "label": ev.label}
    else:  # pragma: no cover - type guard
        raise TypeError(ev)
    return json.dumps(d, ensure_ascii=False, separators=(",", ":"))


def decode(obj: dict) -> Optional[Event]:
    k = obj.get("k")
    t = float(obj.get("t", 0))
    if not math.isfinite(t) or t < 0.0:
        raise ValueError("event time is not a finite, non-negative number")
    if k == "session":
        return SessionStart(str(obj["id"]), str(obj.get("started", "")))
    if k == "snap":
        return Snap(t, str(obj["f"]), str(obj["x"]))
    if k == "d":
        return Delta(t, str(obj["f"]), int(obj["p"]), int(obj["r"]), str(obj["i"]))
    if k == "m":
        return Marker(t, str(obj["kind"]), str(obj.get("label", "")))
    return None


@dataclass
class Session:
    id: str
    started: str
    events: list = field(default_factory=list)

    # -- queries
    @property
    def duration(self) -> float:
        return max((e.t for e in self.events), default=0.0)

    def files(self) -> list[str]:
        seen: list[str] = []
        for e in self.events:
            f = getattr(e, "file", None)
            if f and f not in seen:
                seen.append(f)
        return seen

    def times(self, file: Optional[str] = None) -> list[float]:
        """Distinct times at which something happened (to ``file`` when given)."""
        out = sorted({e.t for e in self.events if file is None or getattr(e, "file", None) == file
                      or isinstance(e, Marker)})
        return out

    def text_at(self, file: str, t: float) -> Optional[str]:
        """The file's text after every event at or before ``t``. None if not yet seen."""
        text: Optional[str] = None
        for e in self.events:
            if e.t > t:
                break
            if isinstance(e, Snap) and e.file == file:
                text = e.text
            elif isinstance(e, Delta) and e.file == file and text is not None:
                try:
                    text = apply_delta(text, e.pos, e.removed, e.inserted)
                except ValueError:
                    break  # a damaged delta: stop at the last good state
        return text

    def final_text(self, file: str) -> Optional[str]:
        return self.text_at(file, float("inf"))

    def markers(self, kinds: Sequence[str] = ()) -> list[Marker]:
        return [e for e in self.events if isinstance(e, Marker) and (not kinds or e.kind in kinds)]

    def chapters(self) -> list[Marker]:
        return self.markers(CHAPTER_KINDS)

    def search_chapters(self, query: str) -> list[Marker]:
        q = query.strip().lower()
        return [c for c in self.chapters() if not q or q in c.label.lower() or q in c.kind]

    def chapter_before(self, t: float) -> Optional[Marker]:
        ch = self.chapters()
        i = bisect_right([c.t for c in ch], t)
        return ch[i - 1] if i else None


def parse_lines(lines: Iterable[str]) -> Tuple[list[Session], int]:
    """Sessions in file order, plus the number of unreadable lines skipped. Events before
    any session header go into an implicit session so nothing is lost."""
    sessions: list[Session] = []
    bad = 0
    for raw in lines:
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
            ev = decode(obj) if isinstance(obj, dict) else None
        except (ValueError, KeyError, TypeError, RecursionError):
            ev = None
        if ev is None:
            bad += 1
            continue
        if isinstance(ev, SessionStart):
            sessions.append(Session(ev.session, ev.started))
            continue
        if not sessions:
            sessions.append(Session("unknown", ""))
        sessions[-1].events.append(ev)
    for s in sessions:
        s.events.sort(key=lambda e: e.t)  # stable: same-t events keep file order
    return sessions, bad


def jsonl_lines(text: str) -> list[str]:
    """Split a JSONL file on newlines only. str.splitlines() also splits on U+2028,
    U+2029, NEL, VT and FF, which json.dumps(ensure_ascii=False) leaves inside strings."""
    return [line.rstrip("\r") for line in text.split("\n")]


def parse_text(text: str) -> Tuple[list[Session], int]:
    return parse_lines(jsonl_lines(text))


def without_session(lines: Iterable[str], session_id: str) -> list[str]:
    """Lines with one session removed (for "Delete this session's recording")."""
    out: list[str] = []
    # Events before any header belong to the implicit "unknown" session (see parse_lines).
    skipping = session_id == "unknown"
    for raw in lines:
        s = raw.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except (ValueError, RecursionError):
            if not skipping:
                out.append(s)
            continue
        if isinstance(obj, dict) and obj.get("k") == "session":
            skipping = obj.get("id") == session_id
        if not skipping:
            out.append(s)
    return out


def unified_diff(old: str, new: str, *, old_label: str = "then", new_label: str = "now") -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), old_label, new_label))


def fmt_t(t: float) -> str:
    t = max(0, int(t))
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
