"""Pause & Predict service (Build File 3.1.13): one prediction round at a time, on top of the
Classroom Share poll (phones) plus a show-of-hands count (no phones needed).

The lecturer sees counts privately; students' phones see none until Reveal (``public_view``).
"Vote again" ends the phone poll (forgetting device tokens) and starts a fresh one, so vote 1
and vote 2 are both kept as totals only. Ending the round appends one aggregate record to
``.pw/predict_results.jsonl`` when anything was counted.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, Sequence

from application.polls import PollService, PollViewState
from domain.predict import PredictRound, letters
from contracts.errors import AppError
from core.atomicio import atomic_write_bytes

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class PredictViewState:
    active: bool = False
    question: str = ""
    options: tuple[str, ...] = ()
    letters: tuple[str, ...] = ()
    explanation: str = ""
    phase: str = ""  # vote1 | vote2 | revealed
    revealed: bool = False
    counts: tuple[int, ...] = ()  # the current vote, private to the lecturer
    total: int = 0
    vote1: Optional[tuple[int, ...]] = None
    vote2: Optional[tuple[int, ...]] = None
    shown: tuple[int, ...] = ()  # what the projector shows after Reveal
    phones: bool = False  # Classroom Share is on, phones can vote
    students: int = 0  # phones that joined (session tokens, not identities)
    matched: Optional[int] = None
    match_text: str = ""
    saved_to: str = ""


class PredictService:
    def __init__(self, polls: PollService, share, publish: Callable[[object], None],
                 results_path: Callable[[], Optional[Path]],
                 now_iso: Callable[[], str] = lambda: datetime.now().astimezone().isoformat(timespec="minutes")) -> None:
        self._polls = polls
        self._share = share
        self._publish = publish
        self._path = results_path
        self._now = now_iso
        self.round: Optional[PredictRound] = None
        self._poll_id = ""
        # rounds a held file refused, by results file: written with that project's next save, never another's
        self._unsaved: dict[Path, list[bytes]] = {}
        self.last_save_error = ""  # plain words when the last end() could not save its totals

    # -- lecturer
    def start(self, question: str, options: Sequence[str], explanation: str = "") -> PredictViewState:
        rnd = PredictRound(question, tuple(options), explanation=" ".join(str(explanation or "").split()))
        self.end(save=False)
        self.round = rnd
        self._open_phone_poll()
        return self._announce()

    def _open_phone_poll(self) -> None:
        self._poll_id = ""
        if self.round is None or not self._share.active:
            return
        try:
            poll = self._polls.start(self.round.question, "predict", self.round.options)
        except Exception:
            _log.warning("Pause & Predict: phone poll not started; counting hands only", exc_info=True)
            return
        self._poll_id = poll.id

    def revote(self) -> None:
        """"Discuss with your neighbour, then vote again"."""
        if self.round is None or self.round.phase != "vote1":
            return
        self.round.start_revote()
        if self._poll_id:
            self._polls.end()  # forgets the devices that voted the first time
            self._open_phone_poll()
        self._announce()

    def set_hands(self, counts: Sequence[int]) -> None:
        if self.round is not None:
            self.round.set_hands(counts)
            self._announce()

    def reveal(self, on: bool = True) -> None:
        if self.round is None:
            return
        self.round.reveal(on)
        if self._poll_id and self._polls.poll is not None:
            self._polls.close()  # no late votes once the answer is out
            self._polls.reveal(on)
        self._announce()

    def record_output(self, output: str) -> Optional[int]:
        if self.round is None:
            return None
        m = self.round.record_output(output)
        self._announce()
        return m

    def end(self, save: bool = True) -> Optional[Path]:
        rnd, self.round = self.round, None
        if rnd is None:
            return None
        if self._poll_id and self._polls.poll is not None and self._polls.poll.id == self._poll_id:
            self._polls.end()
        self._poll_id = ""
        self.last_save_error = ""
        path = None
        if save:
            try:
                path = self._save(rnd)
            except (OSError, AppError) as exc:  # OneDrive, an antivirus scan or a read-only file
                _log.warning("Pause & Predict totals not saved yet: %s", exc)
                self.last_save_error = str(exc)
        self._publish(PredictViewState(saved_to=str(path or "")))
        return path

    def _save(self, rnd: PredictRound) -> Optional[Path]:
        if not any(rnd.vote1 or ()) and not any(rnd.vote2 or ()):
            return None  # never store invented or empty numbers
        path = self._path()
        if path is None:
            return None
        line = json.dumps(rnd.record(self._now()), ensure_ascii=False) + "\n"
        # "replace": a lone surrogate pasted into a question becomes "?" instead of breaking every save
        pending = self._unsaved.setdefault(path, [])
        pending.append(line.encode("utf-8", errors="replace"))
        # bytes, not text: an earlier file that is not UTF-8 is kept exactly as it was
        old = path.read_bytes() if path.is_file() else b""
        if old and not old.endswith(b"\n"):
            old += b"\n"
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(path, old + b"".join(pending))
        del self._unsaved[path]
        return path

    # -- phones (the poll publishes on the GUI thread)
    def on_poll(self, st: PollViewState) -> None:
        if self.round is None or not self._poll_id:
            return
        r = st.results
        if r is None or r.poll_id != self._poll_id:
            if r is None and self._polls.poll is None:
                self._poll_id = ""  # sharing stopped: carry on with hands
                self._announce()
            return
        self.round.set_counts(tuple(n for _label, n in r.counts))
        self._announce()

    # -- view
    def view_state(self) -> PredictViewState:
        rnd = self.round
        if rnd is None:
            return PredictViewState()
        share = self._share.view_state()
        return PredictViewState(
            active=True, question=rnd.question, options=rnd.options, letters=tuple(letters(len(rnd.options))),
            explanation=rnd.explanation, phase=rnd.phase, revealed=rnd.revealed,
            counts=rnd.current_counts(), total=rnd.total(), vote1=rnd.vote1, vote2=rnd.vote2,
            shown=rnd.shown_counts() if rnd.revealed else (),
            phones=bool(share.active and self._poll_id), students=int(share.devices if share.active else 0),
            matched=rnd.matched, match_text=rnd.match_text(),
        )

    def _announce(self) -> PredictViewState:
        st = self.view_state()
        self._publish(st)
        return st
