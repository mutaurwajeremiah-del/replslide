"""Math Ink pipeline (P2-9): ink → normalise → recogniser → ranked, de-duplicated candidates.

Qt-free. Recognisers are pluggable (``domain.math_ink.Recogniser``); the first available
one is used. Recogniser failures never escape: they come back as a ``RecognitionResult``
error so the review UI can offer the equation-editor fallback.
"""
from __future__ import annotations

import logging
import math
from typing import Iterable, List, Optional, Tuple

from domain.math_ink import Candidate, Ink, NullRecogniser, RecognitionResult, Recogniser

_log = logging.getLogger(__name__)
MAX_CANDIDATES = 5
MAX_POINTS = 20_000  # a whole busy board is not one formula


class MathInkService:
    def __init__(self, recognisers: Optional[Iterable[Recogniser]] = None) -> None:
        self._recognisers: List[Recogniser] = list(recognisers or [NullRecogniser()])

    def register(self, recogniser: Recogniser, *, first: bool = True) -> None:
        if first:
            self._recognisers.insert(0, recogniser)
        else:
            self._recognisers.append(recogniser)

    def active(self) -> Optional[Recogniser]:
        for r in self._recognisers:
            try:
                if r.availability()[0]:
                    return r
            except Exception:  # a broken plug-in must not hide the others
                _log.warning("math ink recogniser %r availability check failed", getattr(r, "name", r), exc_info=True)
        return None

    def status(self) -> Tuple[bool, str]:
        """(available, message). The message names the recogniser or explains why none."""
        r = self.active()
        if r is not None:
            return True, f"Recogniser: {r.name}"
        for rec in self._recognisers:
            try:
                ok, reason = rec.availability()
            except Exception:
                continue
            if not ok and reason:
                return False, reason
        return False, "No handwriting recogniser is available."

    def recognise(self, ink: Ink) -> RecognitionResult:
        if ink.is_empty():
            return RecognitionResult(error="Write something first.")
        if ink.point_count > MAX_POINTS:
            return RecognitionResult(error="That's too much ink for one formula. Clear and write just the formula.")
        r = self.active()
        if r is None:
            return RecognitionResult(error=self.status()[1])
        try:
            raw = list(r.recognise(ink.normalised()))
        except Exception as exc:
            _log.warning("math ink recogniser %r failed", r.name, exc_info=True)
            return RecognitionResult(error=f"Recognition failed: {exc}", recogniser=r.name)
        ranked = rank_candidates(raw)
        if not ranked:
            return RecognitionResult(error="Nothing recognised. Try writing larger, or use the Equation Editor.", recogniser=r.name)
        return RecognitionResult(ranked, recogniser=r.name)


def rank_candidates(raw) -> tuple:
    """Shared by Math Ink (P2-9) and formula image import (P3-27): trim, clamp confidence
    to 0..1, keep the best score per LaTeX string, sort best first, keep the top 5."""
    best: dict[str, float] = {}
    for c in raw:
        tex = (getattr(c, "latex", "") or "").strip()
        if tex:
            try:
                conf = float(c.confidence)
            except (TypeError, ValueError, OverflowError):
                continue
            if not math.isfinite(conf):
                continue
            conf = min(1.0, max(0.0, conf))
            best[tex] = max(conf, best.get(tex, 0.0))
    ranked = sorted(best.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_CANDIDATES]
    return tuple(Candidate(t, c) for t, c in ranked)
