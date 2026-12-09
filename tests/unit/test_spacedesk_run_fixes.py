"""Defects found in the 2026-12-09 Spacedesk live run (Complexity Studio verdicts)."""
from __future__ import annotations

from application.complexity_service import StudySpec, run_study
from domain.complexity import fit_models, overhead_dominated, sizes

NS8 = sizes(100, 3000, 8)
# Python bubble sort, N = 100..3000: ~50 ms of start-up with a few ms of jitter hides the
# growth below N ~ 1000, so only the top three sizes carry the algorithm.
STARTUP_QUADRATIC = [0.0521, 0.0575, 0.0547, 0.0599, 0.0519, 0.1285, 0.2592, 0.6779]
# Compiled bubble sort at the same sizes: almost all of it is process start-up.
FLAT_C = [0.050, 0.052, 0.049, 0.051, 0.050, 0.055, 0.070, 0.095]


def test_startup_bound_quadratic_is_not_a_decisive_cubic() -> None:
    fit = fit_models(NS8, STARTUP_QUADRATIC)
    assert fit.verdict == "O(n²) or O(n³)"
    assert not fit.decisive
    assert fit.best.model == "n²"  # Occam: the simpler of the two comes first
    assert fit.fragile_with == "n³"
    assert fit.runner_up is not None and fit.runner_up.model == "n³"


def test_clean_curves_keep_a_decisive_verdict() -> None:
    for power, name in ((1, "n"), (2, "n²"), (3, "n³")):
        ts = [0.05 + 0.6 * (n / 3000) ** power for n in NS8]
        fit = fit_models(NS8, ts)
        assert fit.decisive and fit.fragile_with is None, (name, fit.verdict)
        assert fit.verdict == f"O({name})"


def test_stability_check_needs_five_sizes() -> None:
    fit = fit_models([100, 1000, 10_000, 100_000], [1.0, 10.0, 100.0, 1000.0])
    assert fit.fragile_with is None and fit.verdict == "O(n)"


def test_study_notes_explain_a_fragile_verdict() -> None:
    table = dict(zip(NS8, STARTUP_QUADRATIC))
    res = run_study(StudySpec(("bubble_sort.py",), tuple(NS8)), lambda n, _data: {"bubble_sort.py": table[n]})
    notes = [n for n in res.notes if n.startswith("bubble_sort.py")]
    assert len(notes) == 1
    assert "leaving out a single size" in notes[0] and "O(n²) or O(n³)" in notes[0]
    assert "about equally" not in notes[0]


def test_flat_series_gets_only_the_barely_grows_note() -> None:
    assert overhead_dominated(NS8, FLAT_C)
    table = dict(zip(NS8, FLAT_C))
    res = run_study(StudySpec(("bubble_sort.c",), tuple(NS8)), lambda n, _data: {"bubble_sort.c": table[n]})
    fit = res.fits["bubble_sort.c"]
    assert fit.flat and fit.decisive
    assert fit.verdict == "O(1)"
    notes = [n for n in res.notes if n.startswith("bubble_sort.c")]
    assert len(notes) == 1 and "barely grows" in notes[0]
