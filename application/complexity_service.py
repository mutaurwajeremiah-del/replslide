"""Empirical Complexity Studio (P2-10). Qt-free orchestration over BenchmarkService.

For each N it generates an input, runs one benchmark round over all chosen
implementations (so builds, correctness checks and timing rules are the Benchmark
service's own), collects medians, then fits complexity models per implementation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

from domain.complexity import Crossover, FitResult, crossovers, fit_models, make_input, to_csv

#: run_round(n, input_bytes) -> {implementation path: median ns or None}
RoundRunner = Callable[[int, bytes], dict[str, Optional[int]]]


@dataclass(frozen=True)
class StudySpec:
    implementations: tuple[str, ...]
    sizes: tuple[int, ...]
    input_kind: str = "count_then_values"
    seed: int = 42


@dataclass
class StudyResult:
    sizes: list[int]
    series: dict[str, list[Optional[float]]]
    fits: dict[str, FitResult] = field(default_factory=dict)
    crossovers: list[Crossover] = field(default_factory=list)
    cancelled: bool = False
    notes: list[str] = field(default_factory=list)

    def csv(self) -> str:
        return to_csv(self.sizes, self.series, self.fits)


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
    result = StudyResult(sizes=[], series={p: [] for p in spec.implementations})
    for i, n in enumerate(ns):
        if cancelled():
            result.cancelled = True
            break
        on_progress(i, len(ns), n)
        medians = run_round(n, make_input(n, spec.input_kind, seed=spec.seed))
        result.sizes.append(n)
        for p in spec.implementations:
            v = medians.get(p)
            result.series[p].append(float(v) if v is not None else None)
    on_progress(len(result.sizes), len(ns), 0)
    for p, ts in result.series.items():
        pts = [(n, t) for n, t in zip(result.sizes, ts) if t is not None]
        if len(pts) >= 3:
            result.fits[p] = fit_models([n for n, _ in pts], [t for _, t in pts])
        else:
            result.notes.append(f"{p}: not enough successful runs to fit a curve")
    result.crossovers = crossovers(result.sizes, result.series)
    return result
