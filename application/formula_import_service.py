"""Formula image import pipeline (P3-27): crop → clean → recogniser → ranked candidates.
Qt-free. Same release gate as Math Ink: the default recogniser is a stub."""
from __future__ import annotations

import logging
from typing import Iterable, List, Optional, Tuple

from application.math_ink_service import rank_candidates
from domain.formula_image import FormulaImage, FormulaRecognizer, NullFormulaRecognizer, clean_formula
from domain.math_ink import RecognitionResult

_log = logging.getLogger(__name__)


class FormulaImportService:
    def __init__(self, recognisers: Optional[Iterable[FormulaRecognizer]] = None) -> None:
        self._recognisers: List[FormulaRecognizer] = list(recognisers or [NullFormulaRecognizer()])

    def register(self, recogniser: FormulaRecognizer) -> None:
        self._recognisers.insert(0, recogniser)

    def active(self) -> Optional[FormulaRecognizer]:
        for r in self._recognisers:
            try:
                if r.availability()[0]:
                    return r
            except Exception:
                _log.warning("formula recogniser availability failed", exc_info=True)
        return None

    def status(self) -> Tuple[bool, str]:
        r = self.active()
        if r is not None:
            return True, f"Recogniser: {r.name}"
        for rec in self._recognisers:
            try:
                ok, why = rec.availability()
            except Exception:
                continue
            if not ok and why:
                return False, why
        return False, "No formula recogniser is available."

    @staticmethod
    def prepare(image: FormulaImage) -> FormulaImage:
        return clean_formula(image)

    def recognise(self, image: FormulaImage) -> RecognitionResult:
        try:
            clean = self.prepare(image)
        except ValueError as exc:
            return RecognitionResult(error=str(exc))
        r = self.active()
        if r is None:
            return RecognitionResult(error=self.status()[1])
        try:
            raw = list(r.recognise_image(clean))
        except Exception as exc:
            _log.warning("formula recogniser %r failed", r.name, exc_info=True)
            return RecognitionResult(error=f"Recognition failed: {exc}", recogniser=r.name)
        ranked = rank_candidates(raw)
        if not ranked:
            return RecognitionResult(error="Nothing recognised. Select the formula more tightly, or use the Equation Editor.",
                                     recogniser=r.name)
        return RecognitionResult(ranked, recogniser=r.name)
