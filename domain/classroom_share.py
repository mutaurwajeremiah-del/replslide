"""Local-LAN Classroom Companion (P3-24): what may be shared, and the access rules. Qt-free.

Only the lecturer's *shared snapshot* is ever served: slide position and title, the code of
the active file, notes the lecturer explicitly marked for sharing, equations from those
notes, and benchmark results. Nothing about students is stored: a device gets a random
session token after entering the PIN, and that token is forgotten when sharing stops.
"""
from __future__ import annotations

import hmac
import re
import secrets
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Callable, Deque, Dict, Optional, Tuple
from urllib.parse import unquote

SHARE_OPEN = "<!-- share -->"
SHARE_CLOSE = "<!-- /share -->"
MAX_CODE_CHARS = 200_000
MAX_NOTES_CHARS = 50_000
MAX_EQUATIONS = 50
NOTES_SHORTENED = "(Notes shortened: only the first 50,000 characters are shared.)"
CODE_SHORTENED = "… (Code shortened: only the first 200,000 characters are shared.)"


@dataclass(frozen=True)
class ShareOptions:
    code: bool = True
    slide: bool = True
    notes: bool = False  # off by default: only sections marked <!-- share --> are ever sent
    benchmarks: bool = True
    board: bool = True  # the whiteboard / image while the lecturer shows it


@dataclass(frozen=True)
class ShareSnapshot:
    version: int = 0
    deck: str = ""
    slide_index: int = 0
    slide_count: int = 0
    slide_title: str = ""
    file: str = ""
    language: str = ""
    code: str = ""
    notes: str = ""
    equations: Tuple[str, ...] = ()
    benchmarks: Tuple[Tuple[str, str, str], ...] = ()  # (implementation, input size, median)
    extra: dict = field(default_factory=dict)  # room for P3-25 polls (no student data)
    # What the lecturer is presenting right now. ``view`` is the main surface ("slides",
    # "code", "whiteboard", "image" or ""), ``second`` one shown beside it ("" when none).
    view: str = ""
    second: str = ""
    code_line: int = 0  # 1-based caret line in the shared code, 0 when unknown
    frames: dict = field(default_factory=dict)  # frame name -> version (images under /frame/<name>)

    def to_public_dict(self) -> dict:
        d = asdict(self)
        d["equations"] = list(self.equations)
        d["benchmarks"] = [list(b) for b in self.benchmarks]
        return d


def shared_notes(markdown: str) -> str:
    """Only the parts between ``<!-- share -->`` and ``<!-- /share -->``. An unclosed marker
    shares nothing after it (fail closed)."""
    out, pos = [], 0
    while True:
        a = markdown.find(SHARE_OPEN, pos)
        if a < 0:
            break
        b = markdown.find(SHARE_CLOSE, a + len(SHARE_OPEN))
        if b < 0:
            break
        out.append(markdown[a + len(SHARE_OPEN):b].strip("\n"))
        pos = b + len(SHARE_CLOSE)
    joined = "\n\n".join(p for p in out if p.strip())
    if len(joined) > MAX_NOTES_CHARS:
        # Say so on the class page instead of stopping mid-sentence with no hint (HP-014).
        joined = joined[: MAX_NOTES_CHARS - len(NOTES_SHORTENED) - 2].rstrip() + "\n\n" + NOTES_SHORTENED
    return joined


def shared_code(text: str) -> str:
    """The code a class sees, with a closing line when it had to be shortened (HP-014)."""
    if len(text) <= MAX_CODE_CHARS:
        return text
    return text[: MAX_CODE_CHARS - len(CODE_SHORTENED) - 1] + "\n" + CODE_SHORTENED


# Inline maths follows the Pandoc rule: no space just inside either "$", and the closing "$"
# is not followed by a digit, so "costs $5 and $6" stays prose (HP-006).
_EQ = re.compile(r"\$\$(.+?)\$\$|(?<![\\$])\$(?=[^\s$])([^$\n]*?[^\s$\\])\$(?!\d)", re.S)


def all_equations_in(text: str) -> Tuple[str, ...]:
    return tuple((m.group(1) or m.group(2)).strip() for m in _EQ.finditer(text))


def equations_in(text: str) -> Tuple[str, ...]:
    return all_equations_in(text)[:MAX_EQUATIONS]


def equations_note(text: str) -> str:
    """A line for the notes when the equation list had to be cut (HP-014), else ''."""
    total = len(all_equations_in(text))
    if total <= MAX_EQUATIONS:
        return ""
    return f"(The equation list shows the first {MAX_EQUATIONS} of {total} equations.)"


def fmt_ns(ns: Optional[int]) -> str:
    if ns is None:
        return "—"
    for unit, div in (("s", 1e9), ("ms", 1e6), ("µs", 1e3)):
        if ns >= div:
            return f"{ns / div:.3g} {unit}"
    return f"{ns} ns"


# ---------------------------------------------------------------- access

def new_pin(rng: Callable[[int], int] = secrets.randbelow) -> str:
    return f"{rng(1_000_000):06d}"


def pin_matches(expected: str, given: str) -> bool:
    given = (given or "").strip()
    return len(given) == 6 and given.isdigit() and hmac.compare_digest(expected.encode(), given.encode())


class TokenRegistry:
    """Random per-device session tokens. Held in memory only; cleared when sharing stops."""

    def __init__(self, limit: int = 500) -> None:
        self._tokens: Dict[str, float] = {}
        self._limit = limit
        self._lock = threading.Lock()  # the HTTP server handles each request on its own thread

    def issue(self, now: float) -> str:
        tok = secrets.token_urlsafe(24)
        with self._lock:
            if len(self._tokens) >= self._limit:  # oldest out: no unbounded growth
                oldest = min(self._tokens, key=self._tokens.get)
                self._tokens.pop(oldest, None)
            self._tokens[tok] = now
        return tok

    def valid(self, token: Optional[str]) -> bool:
        if not token or not isinstance(token, str):
            return False
        with self._lock:
            known = list(self._tokens)
        return any(hmac.compare_digest(token.encode("utf-8"), t.encode("utf-8")) for t in known)

    def clear(self) -> None:
        with self._lock:
            self._tokens.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._tokens)


class RateLimiter:
    """Sliding-window limit per client address (kept only in memory, only while sharing)."""

    def __init__(self, max_events: int, window_s: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.max_events = max_events
        self.window_s = window_s
        self._clock = clock
        self._hits: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()  # called from the server's per-request threads

    def allow(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] > self.window_s:
                q.popleft()
            if len(q) >= self.max_events:
                return False
            q.append(now)
            if len(self._hits) > 2000:  # forget clients with no hit inside the window
                for k in [k for k, v in self._hits.items() if not v or now - v[-1] > self.window_s]:
                    self._hits.pop(k, None)
            return True

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


FRAME_NAMES = ("slide", "board")
MAX_FRAME_BYTES = 2_000_000
SURFACES = frozenset({"", "slides", "code", "whiteboard", "image"})


class FrameStore:
    """Latest JPEG of each shared surface ("slide": the Stage with ink; "board": the
    whiteboard or image). Written on the UI thread, read on server threads."""

    def __init__(self) -> None:
        self._frames: Dict[str, Tuple[int, bytes]] = {}
        self._lock = threading.Lock()

    def put(self, name: str, data: bytes) -> int:
        if name not in FRAME_NAMES:
            raise ValueError(f"unknown frame {name!r}")
        if not data or len(data) > MAX_FRAME_BYTES:
            raise ValueError("frame is empty or too large")
        with self._lock:
            version = self._frames.get(name, (0, b""))[0] + 1
            self._frames[name] = (version, bytes(data))
        return version

    def get(self, name: str) -> Optional[Tuple[int, bytes]]:
        with self._lock:
            return self._frames.get(name)

    def drop(self, name: str) -> None:
        with self._lock:
            self._frames.pop(name, None)

    def versions(self) -> Dict[str, int]:
        with self._lock:
            return {k: v[0] for k, v in self._frames.items()}

    def clear(self) -> None:
        with self._lock:
            self._frames.clear()


ROUTES = {("GET", "/"), ("GET", "/state"), ("POST", "/auth"), ("GET", "/favicon.ico")} | {
    ("GET", f"/frame/{name}") for name in FRAME_NAMES
}


def route_for(method: str, raw_path: str, extra: frozenset = frozenset()) -> Optional[str]:
    """Only fixed routes exist; anything else (incl. traversal and encoded tricks) is None."""
    path = raw_path.split("?", 1)[0].split("#", 1)[0]
    decoded = unquote(unquote(path))
    if "\\" in decoded or ".." in decoded or "\x00" in decoded or "//" in decoded:
        return None
    if decoded != path:  # encoded characters in a fixed route are never needed
        return None
    return path if (method, path) in ROUTES or (method, path) in extra else None
