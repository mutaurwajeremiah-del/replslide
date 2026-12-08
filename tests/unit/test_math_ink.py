"""P2-9 Math Ink: ink model, normalisation, candidate ranking and the licence-gated default."""
from __future__ import annotations

import math
from dataclasses import dataclass

import pytest

from application.math_ink_service import MAX_CANDIDATES, MAX_POINTS, MathInkService
from domain.math_ink import (
    Candidate,
    Ink,
    NullRecogniser,
    Recogniser,
    confidence_band,
    ink_from_whiteboard,
    latex_problems,
)
from domain.whiteboard import ShapeItem, Stroke


@dataclass
class FakeRecogniser:
    name: str = "fake"
    out: tuple = ()
    ok: bool = True
    boom: bool = False
    seen: list = None

    def availability(self):
        return self.ok, "" if self.ok else "fake off"

    def recognise(self, ink):
        if self.boom:
            raise ValueError("model crashed")
        if self.seen is not None:
            self.seen.append(ink)
        return self.out


def line(x0, y0, x1, y1, n=5):
    return [(x0 + (x1 - x0) * i / (n - 1), y0 + (y1 - y0) * i / (n - 1)) for i in range(n)]


def test_ink_from_points_drops_empty_strokes_and_counts():
    ink = Ink.from_points([line(0, 0, 10, 0), [], line(0, 5, 0, 15)])
    assert len(ink.strokes) == 2 and ink.point_count == 10
    assert ink.bbox() == (0, 0, 10, 15)
    assert Ink().is_empty() and Ink().bbox() is None


def test_normalised_fits_unit_box_keeps_aspect_and_resamples_evenly():
    ink = Ink.from_points([[(100, 200), (300, 200)], [(100, 250), (100, 300)]])
    n = ink.normalised(spacing=0.1)
    x0, y0, x1, y1 = n.bbox()
    assert (x0, y0) == (0, 0) and math.isclose(x1, 1.0) and math.isclose(y1, 0.5)
    first = n.strokes[0].points
    gaps = [math.dist(a, b) for a, b in zip(first, first[1:])]
    assert len(first) == 11 and all(math.isclose(g, 0.1, abs_tol=1e-9) for g in gaps)


def test_normalising_a_dot_does_not_divide_by_zero():
    n = Ink.from_points([[(5, 5)]]).normalised()
    assert n.strokes[0].points == ((0.0, 0.0),)


def test_ink_from_whiteboard_uses_only_pen_strokes():
    items = [
        Stroke("a", [(0, 0), (1, 1)]),
        Stroke("b", [(2, 2), (3, 3)], highlighter=True),
        ShapeItem("c", "rect", (0, 0), (5, 5)),
    ]
    ink = ink_from_whiteboard(items)
    assert len(ink.strokes) == 1 and ink.strokes[0].points == ((0.0, 0.0), (1.0, 1.0))


@pytest.mark.parametrize("c,band", [(0.95, "high"), (0.8, "high"), (0.6, "medium"), (0.49, "low"), (0, "low")])
def test_confidence_bands(c, band):
    assert confidence_band(c) == band and Candidate("x", c).band == band


def test_default_service_is_licence_gated_and_explains_why():
    svc = MathInkService()
    ok, msg = svc.status()
    assert not ok and "licence" in msg and "Equation Editor" in msg
    res = svc.recognise(Ink.from_points([line(0, 0, 1, 1)]))
    assert not res.ok and "licence" in res.error
    assert isinstance(NullRecogniser(), Recogniser)


def test_empty_and_oversized_ink_are_rejected_before_the_model():
    seen = []
    svc = MathInkService([FakeRecogniser(out=(Candidate("x", 1),), seen=seen)])
    assert "Write something" in svc.recognise(Ink()).error
    big = Ink.from_points([[(i, i) for i in range(MAX_POINTS + 1)]])
    assert "too much ink" in svc.recognise(big).error
    assert seen == []


def test_candidates_ranked_deduplicated_clamped_and_capped():
    out = tuple(Candidate(f"x_{i}", i / 10) for i in range(8)) + (
        Candidate("x_7", 0.2), Candidate("  ", 0.99), Candidate("y", 1.7),
    )
    seen = []
    res = MathInkService([FakeRecogniser(out=out, seen=seen)]).recognise(Ink.from_points([line(0, 0, 40, 20)]))
    assert res.ok and res.recogniser == "fake"
    texts = [c.latex for c in res.candidates]
    assert texts[0] == "y" and res.candidates[0].confidence == 1.0
    assert len(texts) == MAX_CANDIDATES and len(set(texts)) == len(texts) and "x_7" in texts
    assert max(seen[0].bbox()) <= 1.0  # recogniser receives normalised ink


def test_first_available_recogniser_wins_and_register_prepends():
    svc = MathInkService([FakeRecogniser(name="off", ok=False), FakeRecogniser(name="on", out=(Candidate("a", .9),))])
    assert svc.active().name == "on" and svc.status() == (True, "Recogniser: on")
    svc.register(FakeRecogniser(name="better", out=(Candidate("b", .9),)))
    assert svc.recognise(Ink.from_points([line(0, 0, 1, 1)])).candidates[0].latex == "b"


def test_recogniser_crash_is_contained():
    res = MathInkService([FakeRecogniser(boom=True)]).recognise(Ink.from_points([line(0, 0, 1, 1)]))
    assert not res.ok and "model crashed" in res.error


def test_no_candidates_suggests_the_editor():
    res = MathInkService([FakeRecogniser(out=())]).recognise(Ink.from_points([line(0, 0, 1, 1)]))
    assert "Equation Editor" in res.error


@pytest.mark.parametrize(
    "tex,needle",
    [("\\frac{a}{b", "Braces"), ("a}", "Braces"), ("\\left(a", "\\left"), ("x\\", "backslash"), ("$x$", "$ signs")],
)
def test_latex_problems(tex, needle):
    assert any(needle in p for p in latex_problems(tex))


def test_latex_problems_clean():
    assert latex_problems("\\frac{1}{2}+\\left(x\\right)^{2}") == []
