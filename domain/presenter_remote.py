"""Presenter Remote: the rules for pairing a presenter's phone and accepting its commands.

Qt-free and I/O-free. The phone gets presenter rights only through its own one-time pairing
challenge plus the lecturer's approval on the laptop; the audience PIN and viewer tokens
never grant them. Everything lives in memory and is forgotten when sharing stops.
"""
from __future__ import annotations

import hmac
import re
import secrets
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional, Tuple

CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L: easy to read aloud and type
CODE_LEN = 6
CHALLENGE_TTL_S = 120.0
MAX_CODE_ATTEMPTS = 5
APPROVAL_TTL_S = 90.0
SESSION_TTL_S = 6 * 3600.0
ACTIONS = frozenset({"next", "previous", "goto"})
_COMMAND_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_DEVICE_SAFE = re.compile(r"[^A-Za-z0-9 ._()/;:,+-]")

REMOTE_GET_ROUTES = frozenset({"/remote", "/remote/state", "/remote/slides", "/remote/thumb"})
REMOTE_POST_ROUTES = frozenset({"/remote/pair", "/remote/pair/status", "/remote/command", "/remote/bye"})


def _eq(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def new_code(rng: Callable[[int], int] = secrets.randbelow) -> str:
    return "".join(CODE_ALPHABET[rng(len(CODE_ALPHABET))] for _ in range(CODE_LEN))


def normalise_code(text: object) -> str:
    s = str(text or "").upper().replace(" ", "").replace("-", "")
    return s if len(s) == CODE_LEN and all(c in CODE_ALPHABET for c in s) else ""


def device_label(user_agent: str) -> str:
    """A short, harmless description of the phone for the approval prompt (never stored)."""
    ua = user_agent or ""
    for name in ("Android", "iPhone", "iPad", "Windows", "Mac OS", "Linux"):
        if name in ua:
            browser = next((b for b in ("Edg", "Firefox", "Chrome", "Safari") if b in ua), "browser")
            return f"{'Edge' if browser == 'Edg' else browser} on {name}"
    return _DEVICE_SAFE.sub("", ua)[:40] or "Unknown device"


@dataclass
class Challenge:
    code: str
    key: str  # long secret carried by the QR code (URL fragment, never sent to logs)
    created: float
    attempts: int = 0
    used: bool = False

    def expired(self, now: float) -> bool:
        return now - self.created > CHALLENGE_TTL_S


@dataclass
class PendingPair:
    pair_id: str
    device: str
    created: float
    approved: bool = False
    rejected: bool = False
    token: str = ""
    delivered: bool = False


@dataclass
class PresenterSession:
    token: str
    session_id: str
    device: str
    created: float

    def expired(self, now: float) -> bool:
        return now - self.created > SESSION_TTL_S


@dataclass(frozen=True)
class Command:
    command_id: str
    action: str
    slide: int = 0
    expected_revision: Optional[int] = None


def parse_command(body: object, slide_count: int) -> Tuple[Optional[Command], str]:
    """Validate a command body strictly. Returns (command, "") or (None, error code)."""
    if not isinstance(body, dict):
        return None, "invalid_action"
    cid = body.get("command_id")
    if not isinstance(cid, str) or not _COMMAND_ID.match(cid):
        return None, "invalid_action"
    action = body.get("action")
    if action not in ACTIONS:
        return None, "invalid_action"
    rev = body.get("expected_revision")
    if rev is not None and (not isinstance(rev, int) or isinstance(rev, bool) or rev < 0):
        return None, "invalid_action"
    slide = 0
    if action == "goto":
        slide = body.get("slide")
        if not isinstance(slide, int) or isinstance(slide, bool) or not 1 <= slide <= max(0, slide_count):
            return None, "invalid_slide"
    return Command(cid, str(action), int(slide), rev), ""


class CommandLog:
    """Bounded memory of recent command ids, so a repeated id never runs twice."""

    def __init__(self, limit: int = 256, ttl_s: float = 120.0) -> None:
        self._items: "OrderedDict[str, Tuple[float, dict]]" = OrderedDict()
        self._limit = limit
        self._ttl = ttl_s
        self._lock = threading.Lock()

    def claim(self, command_id: str, now: float) -> Optional[dict]:
        """None if the id is new (and is now reserved); else the earlier result."""
        with self._lock:
            for k in [k for k, (t, _r) in self._items.items() if now - t > self._ttl]:
                self._items.pop(k, None)
            if command_id in self._items:
                return dict(self._items[command_id][1])
            self._items[command_id] = (now, {"command_id": command_id, "status": "command_pending"})
            while len(self._items) > self._limit:
                self._items.popitem(last=False)
            return None

    def settle(self, command_id: str, result: dict, now: float) -> None:
        with self._lock:
            if command_id in self._items:
                self._items[command_id] = (now, dict(result))

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


@dataclass
class PairingBook:
    """Challenge -> approval -> one presenter session (MVP: one phone at a time)."""

    challenge: Optional[Challenge] = None
    pending: Optional[PendingPair] = None
    session: Optional[PresenterSession] = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    # -- host side (UI thread) --------------------------------------------------
    def begin(self, now: float) -> Challenge:
        with self._lock:
            self.challenge = Challenge(new_code(), secrets.token_urlsafe(18), now)
            self.pending = None
            return self.challenge

    def approve(self, now: float) -> Optional[PresenterSession]:
        with self._lock:
            p = self.pending
            if p is None or p.rejected or p.approved or now - p.created > APPROVAL_TTL_S:
                return None
            token = secrets.token_urlsafe(32)
            self.session = PresenterSession(token, secrets.token_urlsafe(9), p.device, now)
            p.approved, p.token = True, token
            if self.challenge is not None:
                self.challenge.used = True
            return self.session

    def reject(self) -> None:
        with self._lock:
            if self.pending is not None:
                self.pending.rejected = True
            self.challenge = None

    def revoke(self) -> None:
        with self._lock:
            self.session = None
            self.pending = None
            self.challenge = None

    # -- phone side (server threads) -----------------------------------------
    def end(self, session: PresenterSession) -> None:
        """The phone disconnects itself; only that session ends."""
        with self._lock:
            if self.session is session:
                self.session = None

    def submit(self, *, code: str = "", key: str = "", device: str, now: float) -> Tuple[str, str]:
        """Phone presents the code or QR key. Returns (status, pair_id)."""
        with self._lock:
            ch = self.challenge
            if ch is None or ch.used or ch.expired(now):
                return "expired", ""
            if ch.attempts >= MAX_CODE_ATTEMPTS:
                return "locked", ""
            ok = (bool(key) and _eq(ch.key, key)) or (bool(code) and _eq(ch.code, normalise_code(code)))
            if not ok:
                ch.attempts += 1
                return ("locked" if ch.attempts >= MAX_CODE_ATTEMPTS else "wrong_code"), ""
            if self.pending is not None and not self.pending.rejected and not self.pending.approved:
                return "busy", ""  # another phone is already waiting for approval
            ch.used = True  # one-time: the code cannot be used by a second phone
            self.pending = PendingPair(secrets.token_urlsafe(18), device, now)
            return "waiting", self.pending.pair_id

    def poll(self, pair_id: str, now: float) -> Tuple[str, str, str]:
        """(status, token, session_id). The token is handed out exactly once."""
        with self._lock:
            p = self.pending
            if p is None or not pair_id or not _eq(p.pair_id, pair_id):
                return "expired", "", ""
            if p.rejected:
                return "rejected", "", ""
            if p.approved and self.session is not None:
                if p.delivered:
                    return "expired", "", ""
                p.delivered = True
                return "approved", p.token, self.session.session_id
            if now - p.created > APPROVAL_TTL_S:
                return "expired", "", ""
            return "waiting", "", ""

    def authorise(self, token: Optional[str], now: float) -> Optional[PresenterSession]:
        if not token or not isinstance(token, str):
            return None
        with self._lock:
            s = self.session
            if s is None or s.expired(now) or not _eq(s.token, token):
                return None
            return s

    def status(self, now: float) -> Dict[str, object]:
        with self._lock:
            ch, p, s = self.challenge, self.pending, self.session
            return {
                "challenge": bool(ch and not ch.used and not ch.expired(now)),
                "seconds_left": max(0, int(CHALLENGE_TTL_S - (now - ch.created))) if ch else 0,
                "pending_device": p.device if p is not None and not p.approved and not p.rejected
                and now - p.created <= APPROVAL_TTL_S else "",
                "connected_device": s.device if s is not None and not s.expired(now) else "",
            }
