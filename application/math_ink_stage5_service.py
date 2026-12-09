"""Application orchestration for Math Ink Stage 5 (recognition + bounded geometry correction + telemetry)."""
from __future__ import annotations

import time
import tracemalloc
from dataclasses import dataclass
from typing import Optional

from application.math_ink_service import MathInkService, rank_candidates
from domain.math_ink import Ink, RecognitionResult, latex_problems
from domain.math_ink_stage5 import (
    GeometricMathRecogniser,
    GeometryCorrectionResult,
    Stage5RecognitionDetail,
    StrokeGeometryCorrector,
)


@dataclass(frozen=True)
class MathInkStage5Result:
    recognition: RecognitionResult
    detail: Stage5RecognitionDetail
    geometry: GeometryCorrectionResult
    latex_issues: tuple[str, ...]
    latency_ms: float
    peak_memory_kb: float


class MathInkStage5Pipeline:
    """Coordinates Stage 4 normalization, Stage 5A recognition, Stage 5B geometry cleanup, and Stage 6 checks."""

    def __init__(
        self,
        recogniser: Optional[GeometricMathRecogniser] = None,
        corrector: Optional[StrokeGeometryCorrector] = None,
    ) -> None:
        self.recogniser = recogniser or GeometricMathRecogniser()
        self.corrector = corrector or StrokeGeometryCorrector()

    def process(
        self,
        raw_ink: Ink,
        *,
        keep_original: bool = False,
        measure_memory: bool = True,
    ) -> MathInkStage5Result:
        if measure_memory and not tracemalloc.is_tracing():
            tracemalloc.start()
            started_trace = True
        else:
            started_trace = False

        if tracemalloc.is_tracing():
            tracemalloc.reset_peak()

        t0 = time.perf_counter()
        detail = self.recogniser.recognise_detailed(raw_ink)
        ranked = rank_candidates(detail.candidates)
        best_conf = ranked[0].confidence if ranked else 0.0
        rec_res = RecognitionResult(
            candidates=ranked,
            error=detail.reason if (not ranked or detail.abstained) else "",
            recogniser=self.recogniser.name,
        )
        geom = self.corrector.correct(raw_ink, confidence=best_conf, keep_original=keep_original)
        issues = tuple(latex_problems(ranked[0].latex)) if ranked else ()
        dt_ms = (time.perf_counter() - t0) * 1000.0

        peak_kb = 0.0
        if tracemalloc.is_tracing():
            _, peak = tracemalloc.get_traced_memory()
            peak_kb = round(peak / 1024.0, 2)
            if started_trace:
                tracemalloc.stop()

        return MathInkStage5Result(
            recognition=rec_res,
            detail=detail,
            geometry=geom,
            latex_issues=issues,
            latency_ms=round(dt_ms, 3),
            peak_memory_kb=peak_kb,
        )


def create_stage5_math_ink_service() -> MathInkService:
    """Create a MathInkService pre-registered with the offline Stage 5 GeometricMathRecogniser."""
    svc = MathInkService()
    svc.register(GeometricMathRecogniser(), first=True)
    return svc
