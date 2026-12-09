"""Rights-cleared synthetic mathematical handwriting corpus covering Spec §7.8."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Tuple

from domain.math_ink import Ink, Point
from domain.math_ink_stage5 import _TEMPLATES_RAW


@dataclass(frozen=True)
class CorpusSample:
    id: str
    category: str
    expected_latex: str
    ink: Ink
    expect_abstain: bool = False


def _scale_shift(pts: Tuple[Point, ...], ox: float, oy: float, w: float, h: float, jitter: float = 0.0) -> List[Point]:
    out: List[Point] = []
    for idx, (x, y) in enumerate(pts):
        jx = jitter * math.sin(idx * 1.7)
        jy = jitter * math.cos(idx * 1.3)
        out.append((ox + x * w + jx, oy + y * h + jy))
    return out


def _tmpl(sym: str) -> List[Tuple[Point, ...]]:
    for name, stks, _ in _TEMPLATES_RAW:
        if name == sym:
            return stks
    raise KeyError(sym)


def _cat_for(sym: str) -> str:
    if sym.isdigit():
        return "digits"
    if sym in ("x", "y", "z", "a", "b", "c", "n", "i"):
        return "latin_variables"
    if sym in ("+", "-", "\\times"):
        return "operators"
    if sym in ("(", ")", "[", "]", "\\{", "\\}"):
        return "delimiters"
    if sym in ("\\alpha", "\\beta", "\\lambda", "\\pi", "\\theta", "\\Sigma"):
        return "greek"
    if sym in ("=", "\\neq", "<", ">", "\\le", "\\ge"):
        return "equality_inequality"
    return "roots_radicals"


def build_evaluation_corpus() -> List[CorpusSample]:
    """Generate rights-cleared synthetic math ink samples across all 11 Spec §7.8 categories."""
    samples: List[CorpusSample] = []

    # 1-7: Single symbols from templates with slight realistic jitter
    single_syms = [
        "0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
        "x", "y", "a", "n",
        "+", "-", "\\times",
        "(", ")", "[", "]", "\\{", "\\}",
        "\\alpha", "\\beta", "\\lambda", "\\pi", "\\theta", "\\Sigma",
        "=", "\\neq", "<", ">", "\\le", "\\ge",
    ]
    for idx, sym in enumerate(single_syms):
        stks = [_scale_shift(s, 40.0, 40.0, 120.0, 140.0, jitter=1.5) for s in _tmpl(sym)]
        samples.append(CorpusSample(f"sym_{idx}_{sym}", _cat_for(sym), sym, Ink.from_points(stks)))

    # 8: Fractions: \frac{1}{2}, \frac{x}{y}
    frac_stks = (
        [_scale_shift(s, 95.0, 20.0, 50.0, 70.0) for s in _tmpl("1")]
        + [[(40.0, 115.0), (200.0, 115.0)]]
        + [_scale_shift(s, 95.0, 140.0, 50.0, 70.0) for s in _tmpl("2")]
    )
    samples.append(CorpusSample("frac_1_2", "fractions", "\\frac{1}{2}", Ink.from_points(frac_stks)))

    # 9: Superscripts and subscripts: x^{2}, a_{i}
    sup_stks = (
        [_scale_shift(s, 40.0, 60.0, 90.0, 110.0) for s in _tmpl("x")]
        + [_scale_shift(s, 145.0, 25.0, 45.0, 55.0) for s in _tmpl("2")]
    )
    samples.append(CorpusSample("sup_x2", "superscripts_subscripts", "x^{2}", Ink.from_points(sup_stks)))

    sub_stks = (
        [_scale_shift(s, 40.0, 40.0, 90.0, 110.0) for s in _tmpl("a")]
        + [_scale_shift(s, 145.0, 115.0, 35.0, 50.0) for s in _tmpl("i")]
    )
    samples.append(CorpusSample("sub_ai", "superscripts_subscripts", "a_{i}", Ink.from_points(sub_stks)))

    # 10: Radical: \sqrt{x}
    rad_stks = (
        [_scale_shift(s, 30.0, 40.0, 160.0, 120.0) for s in _tmpl("\\sqrt")]
        + [_scale_shift(s, 110.0, 75.0, 60.0, 70.0) for s in _tmpl("x")]
    )
    samples.append(CorpusSample("rad_x", "roots_radicals", "\\sqrt{x}", Ink.from_points(rad_stks)))

    # 11: Multi-line expression: x=1 \\ y=2
    ml_stks = (
        [_scale_shift(s, 40.0, 20.0, 50.0, 60.0) for s in _tmpl("x")]
        + [_scale_shift(s, 110.0, 20.0, 50.0, 60.0) for s in _tmpl("=")]
        + [_scale_shift(s, 180.0, 20.0, 40.0, 60.0) for s in _tmpl("1")]
        + [_scale_shift(s, 40.0, 190.0, 50.0, 60.0) for s in _tmpl("y")]
        + [_scale_shift(s, 110.0, 190.0, 50.0, 60.0) for s in _tmpl("=")]
        + [_scale_shift(s, 180.0, 190.0, 50.0, 60.0) for s in _tmpl("2")]
    )
    samples.append(CorpusSample("multiline_xy", "multi_line", "x=1 \\\\ y=2", Ink.from_points(ml_stks)))

    # 12: Stress cases: crossings (+), retracing (dense 60-pt stroke), slow stroke, ambiguous tiny dot
    dense_plus = [
        [(20.0 + i * 2.0, 90.0 + math.sin(i) * 1.5) for i in range(60)],
        [(80.0 + math.cos(i) * 1.5, 30.0 + i * 2.0) for i in range(60)],
    ]
    samples.append(CorpusSample("stress_dense_plus", "stress_crossings_slow", "+", Ink.from_points(dense_plus)))

    ambiguous_dot = Ink.from_points([[(50.0, 50.0), (50.01, 50.01)]])
    samples.append(CorpusSample("ambiguous_dot", "ambiguous_incomplete", ".", ambiguous_dot, expect_abstain=True))

    return samples
