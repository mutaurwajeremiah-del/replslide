"""Empirical Complexity Studio (P2-10). Qt-free orchestration over BenchmarkService.

For each N it generates an input, runs one benchmark round over all chosen
implementations (so builds, correctness checks and timing rules are the Benchmark
service's own), collects medians, then fits complexity models per implementation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence, Union

from domain.complexity import (
    Crossover,
    FitResult,
    crossovers,
    fit_models,
    make_input,
    overhead_dominated,
    quartiles,
    to_csv,
)

#: run_round(n, input_bytes) -> {implementation path: median ns or None}, or
#: {path: (median ns or None, peak memory bytes or None[, every run's ns])} when memory (and
#: the single runs, for error bars) were measured too.
RoundValue = Union[Optional[int], tuple]
RoundRunner = Callable[[int, bytes], dict[str, RoundValue]]

#: Peak memory that changes by less than this factor over the whole range is the language
#: runtime's own footprint (an interpreter, the C library), not the algorithm's.
MEMORY_FLAT_RATIO = 1.25


@dataclass(frozen=True)
class StudySpec:
    implementations: tuple[str, ...]
    sizes: tuple[int, ...]
    input_kind: str = "count_then_values"
    seed: int = 42
    repetitions: int = 5  # timed runs per size: the median is plotted, the middle half is the error bar


@dataclass
class StudyResult:
    sizes: list[int]
    series: dict[str, list[Optional[float]]]
    fits: dict[str, FitResult] = field(default_factory=dict)
    crossovers: list[Crossover] = field(default_factory=list)
    cancelled: bool = False
    notes: list[str] = field(default_factory=list)
    # Peak memory (bytes) per size, and its fit; a file whose memory hardly changes is in
    # memory_flat instead of memory_fits.
    memory: dict[str, list[Optional[float]]] = field(default_factory=dict)
    memory_fits: dict[str, FitResult] = field(default_factory=dict)
    memory_flat: set[str] = field(default_factory=set)
    # 25th to 75th percentile of the repeated runs at each size (None: a single run).
    spread: dict[str, list[Optional[tuple[float, float]]]] = field(default_factory=dict)

    def csv(self) -> str:
        spread = {p: s for p, s in self.spread.items() if any(q is not None for q in s)}
        return to_csv(self.sizes, self.series, self.fits, spread)


def run_study(
    spec: StudySpec,
    run_round: RoundRunner,
    *,
    on_progress: Callable[[int, int, int], None] = lambda _i, _total, _n: None,
    cancelled: Callable[[], bool] = lambda: False,
) -> StudyResult:
    if len(spec.implementations) < 1:
        raise ValueError("Pick at least one implementation.")
    ns = sorted(set(int(n) for n in spec.sizes if int(n) > 0))
    result = StudyResult(
        sizes=[],
        series={p: [] for p in spec.implementations},
        memory={p: [] for p in spec.implementations},
        spread={p: [] for p in spec.implementations},
    )
    for i, n in enumerate(ns):
        if cancelled():
            result.cancelled = True
            break
        on_progress(i, len(ns), n)
        medians = run_round(n, make_input(n, spec.input_kind, seed=spec.seed))
        result.sizes.append(n)
        for p in spec.implementations:
            v = medians.get(p)
            peak = None
            runs: tuple = ()
            if isinstance(v, tuple):
                v, peak, *rest = v
                runs = tuple(rest[0]) if rest and rest[0] else ()
            result.series[p].append(float(v) if v is not None else None)
            result.memory[p].append(float(peak) if peak else None)
            result.spread[p].append(quartiles(runs) if v is not None else None)
    on_progress(len(result.sizes), len(ns), 0)
    # Curves that are mostly start-up cost: no growing model's fit says anything about them.
    swamped = [p for p, ts in result.series.items() if overhead_dominated(result.sizes, ts)]
    for p, ts in result.series.items():
        pts = [(n, t) for n, t in zip(result.sizes, ts) if t is not None]
        if len(pts) >= 3:
            fit = result.fits[p] = fit_models([n for n, _ in pts], [t for _, t in pts])
            if p in swamped:
                # Reported flat, with the "barely grows" note below and no tie note: a tie
                # between O(1) and O(n³) on a start-up-bound curve is noise, not a finding.
                result.fits[p] = fit.as_flat()
            elif fit.fragile_with is not None and fit.runner_up is not None:
                result.notes.append(
                    f"{p}: {fit.verdict}: leaving out a single size flips the verdict, so these "
                    "sizes can't tell them apart (start-up time hides the growth at small N). "
                    "Widen the N range or add runs per size."
                )
            elif not fit.decisive and fit.runner_up is not None:
                result.notes.append(
                    f"{p}: {fit.verdict} fit about equally well here "
                    f"({fit.support_of(fit.best.model):.0%} / {fit.support_of(fit.runner_up.model):.0%} support), "
                    "so these sizes can't tell them apart. Widen the N range or add runs per size."
                )
        else:
            result.notes.append(f"{p}: not enough successful runs to fit a curve")
    for p, ms in result.memory.items():
        pts = [(n, m) for n, m in zip(result.sizes, ms) if m]
        if len(pts) < 3:
            continue
        lo, hi = min(m for _n, m in pts), max(m for _n, m in pts)
        if hi < lo * MEMORY_FLAT_RATIO:
            result.memory_flat.add(p)
        else:
            result.memory_fits[p] = fit_models([n for n, _ in pts], [m for _, m in pts])
    for p in swamped:
        result.notes.append(
            f"{p}: runtime barely grows with N (start-up and input reading dominate), so its "
            "fitted curve is not meaningful. Use larger N, or time the algorithm inside the program."
        )
    # Crossovers between curves that are mostly fixed cost are noise, not a real overtaking point.
    result.crossovers = [
        c for c in crossovers(result.sizes, result.series)
        if c.faster_before not in swamped and c.faster_after not in swamped
    ]
    return result
