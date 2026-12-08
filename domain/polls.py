"""Understanding checks / "Predict the Output" polls (P3-25). Qt-free.

Students answer anonymously through the Classroom Share page. One answer per device per poll,
keyed by that device's random session token (never a fingerprint). Only aggregate counts
leave this module; tokens are discarded when the poll ends. Answers that arrive after the
poll closes are refused.
"""
from __future__ import annotations

import secrets
import threading
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple

KINDS = {"predict": "Predict the output", "first_minute": "First-minute check", "exit_ticket": "Exit ticket"}
MAX_OPTIONS = 8
MAX_ANSWER_CHARS = 80
MAX_SHORT_BUCKETS = 12


class PollError(ValueError):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def normalise_short(text: str) -> str:
    return " ".join(str(text).strip().lower().split())[:MAX_ANSWER_CHARS]


@dataclass(frozen=True)
class PollResults:
    poll_id: str
    kind: str
    question: str
    options: Tuple[str, ...]  # empty for short-answer polls
    counts: Tuple[Tuple[str, int], ...]  # (label, count), options order or most common first
    total: int
    open: bool
    revealed: bool


@dataclass
class Poll:
    question: str
    kind: str = "predict"
    options: Tuple[str, ...] = ()  # () = short answer
    id: str = field(default_factory=lambda: secrets.token_hex(4))
    open: bool = True
    revealed: bool = False
    _votes: Dict[str, str] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown poll kind {self.kind!r}")
        q = " ".join(self.question.split())
        if not q:
            raise ValueError("A poll needs a question.")
        self.question = q[:300]
        opts = tuple(o.strip()[:MAX_ANSWER_CHARS] for o in self.options if o and o.strip())
        if len(opts) == 1:
            raise ValueError("Multiple choice needs at least two options.")
        if len(set(o.lower() for o in opts)) != len(opts):
            raise ValueError("Options must be different.")
        self.options = opts[:MAX_OPTIONS]

    @property
    def multiple_choice(self) -> bool:
        return bool(self.options)

    def vote(self, token: str, answer) -> None:
        """Raises PollError(409/400/…) instead of silently changing anything."""
        if not token:
            raise PollError(401, "Join with the PIN first.")
        with self._lock:
            if not self.open:
                raise PollError(409, "This poll has closed.")
            if token in self._votes:
                raise PollError(409, "You have already answered this poll.")
            if self.multiple_choice:
                # Strict: an int (not bool/float) or a string of ASCII digits.
                if isinstance(answer, bool) or not (
                    isinstance(answer, int)
                    or (isinstance(answer, str) and answer.strip().isascii() and answer.strip().isdigit())
                ):
                    raise PollError(400, "Pick one of the options.")
                i = int(answer)
                if not 0 <= i < len(self.options):
                    raise PollError(400, "Pick one of the options.")
                value = self.options[i]
            else:
                if answer is not None and not isinstance(answer, str):
                    raise PollError(400, "Type an answer first.")
                value = normalise_short(answer or "")
                if not value:
                    raise PollError(400, "Type an answer first.")
            self._votes[token] = value

    def has_voted(self, token: str) -> bool:
        with self._lock:
            return token in self._votes

    def close(self) -> None:
        with self._lock:
            self.open = False

    def reveal(self, on: bool = True) -> None:
        with self._lock:
            self.revealed = bool(on)

    def results(self) -> PollResults:
        with self._lock:
            values = list(self._votes.values())
            is_open = self.open
        c = Counter(values)
        if self.multiple_choice:
            counts = tuple((o, c.get(o, 0)) for o in self.options)
        else:
            top = c.most_common(MAX_SHORT_BUCKETS)
            rest = len(values) - sum(n for _, n in top)
            counts = tuple(top) + ((("(other answers)", rest),) if rest else ())
        return PollResults(self.id, self.kind, self.question, self.options, counts, len(values), is_open, self.revealed)

    def forget_devices(self) -> None:
        """Keep only aggregate counts: drop the per-device tokens."""
        with self._lock:
            kept = list(self._votes.values())
            self._votes = {f"x{i}": v for i, v in enumerate(kept)}


def public_view(poll: Optional[Poll], token: str = "") -> dict:
    """What the student page may see: the question; counts only after the lecturer reveals."""
    if poll is None:
        return {}
    r = poll.results()
    d = {"id": r.poll_id, "kind": KINDS[r.kind], "question": r.question, "options": list(r.options),
         "open": r.open, "revealed": r.revealed}
    if r.revealed:
        d["counts"] = [list(x) for x in r.counts]
        d["total"] = r.total
    return d


def results_record(r: PollResults, when: str) -> dict:
    """The optional saved form: aggregate only, no tokens, no identities."""
    return {"when": when, "kind": r.kind, "question": r.question, "options": list(r.options),
            "counts": [list(x) for x in r.counts], "total": r.total}
