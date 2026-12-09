"""Tests for Math Ink Stage 5 recognition, geometry preservation, and telemetry."""
from __future__ import annotations

from application.math_ink_stage5_service import MathInkStage5Pipeline, create_stage5_math_ink_service
from domain.math_ink import Ink
from domain.math_ink_corpus import build_evaluation_corpus
from domain.math_ink_stage5 import GeometricMathRecogniser, StrokeGeometryCorrector


def test_stage5_recogniser_covers_all_corpus_categories_and_abstains_on_ambiguous() -> None:
    corpus = build_evaluation_corpus()
    cats = {s.category for s in corpus}
    assert {
        "digits",
        "latin_variables",
        "operators",
        "delimiters",
        "fractions",
        "superscripts_subscripts",
        "roots_radicals",
        "greek",
        "equality_inequality",
        "multi_line",
        "stress_crossings_slow",
        "ambiguous_incomplete",
    } <= cats

    rec = GeometricMathRecogniser()
    correct = 0
    for sample in corpus:
        detail = rec.recognise_detailed(sample.ink)
        if sample.expect_abstain:
            assert detail.abstained, f"Expected abstain on {sample.id}"
            correct += 1
        else:
            assert detail.candidates, f"No candidates on {sample.id}"
            if detail.candidates[0].latex == sample.expected_latex:
                correct += 1
    assert correct / len(corpus) >= 0.90


def test_stage5_geometry_corrector_preserves_boundaries_bounds_and_reversibility() -> None:
    # Jittered horizontal fraction bar + two digits
    jittered = Ink.from_points(
        [
            [(50.0, 20.0), (50.0, 60.0)],
            [(10.0, 90.0), (35.0, 93.0), (60.0, 88.0), (85.0, 92.0), (110.0, 90.0)],
            [(35.0, 120.0), (65.0, 118.0), (40.0, 160.0), (70.0, 160.0)],
        ]
    )
    corrector = StrokeGeometryCorrector(abstain_confidence=0.45, max_displacement_ratio=0.06)

    # 1. Applied on high confidence
    res = corrector.correct(jittered, confidence=0.9, keep_original=False)
    assert res.applied and not res.retained_original
    assert res.raw_ink == jittered
    assert len(res.corrected_ink.strokes) == len(jittered.strokes)
    for orig_s, new_s in zip(jittered.strokes, res.corrected_ink.strokes):
        assert len(orig_s.points) == len(new_s.points)
        assert orig_s.points[0] == new_s.points[0]
        assert orig_s.points[-1] == new_s.points[-1]
    assert res.max_deviation <= 0.06 + 1e-9

    # 2. Abstained on low confidence (does not silently alter low-confidence strokes)
    low_res = corrector.correct(jittered, confidence=0.2, keep_original=False)
    assert not low_res.applied and low_res.retained_original
    assert low_res.corrected_ink == jittered

    # 3. User option to retain original handwriting
    keep_res = corrector.correct(jittered, confidence=0.95, keep_original=True)
    assert not keep_res.applied and keep_res.retained_original
    assert keep_res.corrected_ink == jittered


def test_stage5_pipeline_and_service_factory_integration() -> None:
    corpus = build_evaluation_corpus()
    frac = next(s for s in corpus if s.id == "frac_1_2")
    pipe = MathInkStage5Pipeline()
    out = pipe.process(frac.ink, measure_memory=True)
    assert out.recognition.ok
    assert out.recognition.candidates[0].latex == "\\frac{1}{2}"
    assert out.latex_issues == ()
    assert out.latency_ms >= 0.0
    assert out.peak_memory_kb >= 0.0

    svc = create_stage5_math_ink_service()
    ok, msg = svc.status()
    assert ok and "stage5" in msg
    svc_res = svc.recognise(frac.ink)
    assert svc_res.ok and svc_res.candidates[0].latex == "\\frac{1}{2}"
