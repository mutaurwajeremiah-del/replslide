"""Pause & Predict (Build File 3.1.13, evidence in 2.6). Qt-free.

Students predict the output before the lecturer runs the code (Crouch et al. 2004): vote,
optionally discuss with a neighbour and vote again (Smith et al. 2009), then the lecturer
reveals the distribution, runs the cue, and ReplSlide says which option the output matches.

Counts come from phones (Classroom Share polls) plus an optional show-of-hands count per
option, so the reveal still works with no phones in the room. Only aggregate counts are kept.
"""
from __future__ import annotations

import json
import logging
import re
import string
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

_log = logging.getLogger(__name__)

_PUNCT = re.compile(r"[\[\](){},;]")


def letters(n: int) -> list[str]:
    return list(string.ascii_uppercase[: max(0, n)])


def normalise_output(text: str) -> str:
    """Compare program output and an option without caring about spacing, case, commas or
    brackets: "[1, 2,3]" and "1 2 3" read the same to a student."""
    return " ".join(_PUNCT.sub(" ", str(text or "")).lower().split())


def match_output(output: str, options: Sequence[str]) -> Optional[int]:
    """Index of the option the program output matches: the whole output first, else its
    last non-empty line (a program that prints progress, then the answer). None if none."""
    norm_opts = [normalise_output(o) for o in options]
    whole = normalise_output(output)
    if whole:
        for i, o in enumerate(norm_opts):
            if o and o == whole:
                return i
    lines = [ln for ln in str(output or "").splitlines() if ln.strip()]
    if lines:
        last = normalise_output(lines[-1])
        for i, o in enumerate(norm_opts):
            if o and o == last:
                return i
    return None


@dataclass
class PredictRound:
    question: str
    options: tuple[str, ...]
    explanation: str = ""
    phase: str = "vote1"  # vote1 -> (vote2) -> revealed
    revealed: bool = False
    vote1: Optional[tuple[int, ...]] = None
    vote2: Optional[tuple[int, ...]] = None
    matched: Optional[int] = None
    output_checked: bool = False
    _phones: tuple[int, ...] = field(default=(), repr=False)
    _hands: tuple[int, ...] = field(default=(), repr=False)

    def __post_init__(self) -> None:
        q = " ".join(str(self.question).split())
        if not q:
            raise ValueError("Pause and predict needs a question.")
        opts = tuple(o.strip() for o in self.options if o and o.strip())
        if len(opts) < 2 or len({o.lower() for o in opts}) != len(opts):
            raise ValueError("Pause and predict needs at least two different options.")
        self.question = q[:300]
        self.options = opts[:8]
        zero = tuple(0 for _ in self.options)
        self._phones, self._hands = zero, zero

    # -- counting
    def set_counts(self, phones: Sequence[int]) -> None:
        """Phone votes for the current vote, in option order (from the live poll)."""
        self._phones = self._checked(phones)
        self._store()

    def set_hands(self, hands: Sequence[int]) -> None:
        """Show-of-hands count per option, typed by the lecturer (no phones needed)."""
        self._hands = self._checked(hands)
        self._store()

    def _checked(self, counts: Sequence[int]) -> tuple[int, ...]:
        vals = tuple(int(c) for c in counts)
        if len(vals) != len(self.options) or any(c < 0 for c in vals):
            raise ValueError("One count per option, none below zero.")
        return vals

    def current_counts(self) -> tuple[int, ...]:
        return tuple(a + b for a, b in zip(self._phones, self._hands))

    def total(self) -> int:
        return sum(self.current_counts())

    def _store(self) -> None:
        if self.phase == "vote1":
            self.vote1 = self.current_counts()
        elif self.phase == "vote2":
            self.vote2 = self.current_counts()

    # -- flow
    def start_revote(self) -> None:
        """"Discuss with your neighbour, then vote again": vote 1 is kept for comparison."""
        if self.phase != "vote1":
            return
        self.vote1 = self.current_counts()
        zero = tuple(0 for _ in self.options)
        self._phones, self._hands = zero, zero
        self.phase = "vote2"
        self.vote2 = zero

    def reveal(self, on: bool = True) -> None:
        self.revealed = bool(on)
        if self.revealed:
            self._store()
            self.phase = "revealed"

    def shown_counts(self) -> tuple[int, ...]:
        """What goes on the projector after Reveal: the latest vote."""
        return self.vote2 if self.vote2 is not None else (self.vote1 or self.current_counts())

    def record_output(self, output: str) -> Optional[int]:
        self.matched = match_output(output, self.options)
        self.output_checked = True
        return self.matched

    def match_text(self) -> str:
        if not self.output_checked:
            return ""
        if self.matched is None:
            return "The output matches none of the options."
        return f"Output matches {letters(len(self.options))[self.matched]}"

    def record(self, when: str) -> dict:
        """Saved with the session for later review: totals only, no devices or names."""
        return {
            "when": when, "kind": "pause_predict", "question": self.question, "options": list(self.options),
            "vote1": list(self.vote1 or ()), "vote2": list(self.vote2) if self.vote2 is not None else None,
            "matched": letters(len(self.options))[self.matched] if self.matched is not None else None,
        }


@dataclass(frozen=True)
class PredictQuestion:
    id: str
    question: str
    options: tuple[str, ...]
    correct_option: str = ""
    explanation: str = ""


def load_questions(path: Path) -> tuple[PredictQuestion, ...]:
    """Multiple-choice predict questions from an AI Studio ``polls/conceptest_poll.json``."""
    try:
        rows = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        if Path(path).exists():
            _log.warning("Pause & Predict questions not read from %s: %s", path, exc)
        return ()
    out = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or str(row.get("kind", "predict")) != "predict":
            continue
        q = " ".join(str(row.get("question", "")).split())
        opts = tuple(str(o).strip() for o in row.get("options") or () if str(o).strip())
        if not q or len(opts) < 2:
            continue
        out.append(PredictQuestion(str(row.get("id", "")), q, opts, str(row.get("correct_option", "")),
                                   str(row.get("explanation", ""))))
    return tuple(out)
