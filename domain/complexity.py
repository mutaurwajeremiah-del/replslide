"""Empirical Complexity Studio maths (P2-10). Pure and deterministic.

Fits measured runtime t(N) to 1, log n, n, n log n, n², n³ with least squares
(t ≈ a·f(n) + b, a ≥ 0, weighted by relative error), reports R² for each, picks the best, finds crossover points
between implementations, and formats CSV.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Callable, Mapping, Optional, Sequence

MODELS: tuple[tuple[str, Callable[[float], float]], ...] = (
    ("1", lambda n: 1.0),
    ("log n", lambda n: math.log2(max(n, 1.0))),
    ("n", lambda n: n),
    ("n log n", lambda n: n * math.log2(max(n, 2.0))),
    ("n²", lambda n: n * n),
    ("n³", lambda n: n * n * n),
)
MODEL_ORDER = {name: i for i, (name, _f) in enumerate(MODELS)}
#: A simpler model wins if its relative error is within this factor of the best (Occam).
SIMPLER_WITHIN = 0.15
#: Below this coefficient of variation the curve is treated as flat: O(1).
FLAT_CV = 0.10


@dataclass(frozen=True)
class ModelFit:
    model: str
    a: float
    b: float
    r2: float
    rel_error: float = 0.0  # RMS of (predicted - measured) / measured

    def predict(self, n: float) -> float:
        f = dict(MODELS)[self.model]
        return self.a * f(n) + self.b


@dataclass(frozen=True)
class FitResult:
    best: ModelFit
    fits: tuple[ModelFit, ...]  # in MODELS order

    @property
    def label(self) -> str:
        return f"O({self.best.model})"


def _linear_fit(xs: Sequence[float], ys: Sequence[float]) -> tuple[float, float]:
    """Least squares on *relative* error (weights 1/y²): timings span decades, so a plain
    fit would be decided by the largest N alone and couldn't tell n from n log n."""
    # ys arrive normalised to max 1.0 (see fit_models); the floor keeps 1/y² finite.
    ws = [1.0 / (max(y, 1e-9) ** 2) if y > 0 else 1.0 for y in ys]
    sw = sum(ws)
    mx = sum(w * x for w, x in zip(ws, xs)) / sw
    my = sum(w * y for w, y in zip(ws, ys)) / sw
    sxx = sum(w * (x - mx) ** 2 for w, x in zip(ws, xs))
    if sxx == 0:
        return 0.0, my
    a = sum(w * (x - mx) * (y - my) for w, x, y in zip(ws, xs, ys)) / sxx
    if a < 0:  # runtime can't shrink as N grows: clamp to a flat fit
        return 0.0, sum(ys) / len(ys)
    return a, my - a * mx


def _rel_rmse(ys: Sequence[float], preds: Sequence[float]) -> float:
    terms = [((p - y) / y) ** 2 for y, p in zip(ys, preds) if y > 0]
    return math.sqrt(sum(terms) / len(terms)) if terms else float("inf")


def _r2(ys: Sequence[float], preds: Sequence[float]) -> float:
    my = sum(ys) / len(ys)
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - p) ** 2 for y, p in zip(ys, preds))
    if ss_tot == 0:
        return 1.0 if ss_res == 0 else 0.0
    return max(0.0, 1.0 - ss_res / ss_tot)


def fit_models(ns: Sequence[float], ts: Sequence[float]) -> FitResult:
    """Fit every model; needs at least 3 points with N > 0."""
    pts = [(float(n), float(t)) for n, t in zip(ns, ts) if n > 0 and t is not None and math.isfinite(t)]
    if len(pts) < 3:
        raise ValueError("At least three (N, time) points are needed to fit a complexity model.")
    xs_n = [p[0] for p in pts]
    raw = [p[1] for p in pts]
    top = max(abs(y) for y in raw)
    if top <= 0:  # every timing is zero: flat, and exactly predicted
        flat = ModelFit("1", 0.0, 0.0, 1.0, 0.0)
        return FitResult(flat, tuple(ModelFit(name, 0.0, 0.0, 1.0, 0.0) for name, _f in MODELS))
    # Fit on timings scaled to max 1.0: relative error and R² don't change, and sub-normal or
    # enormous timings can no longer overflow / divide by zero inside the weighted fit.
    ys = [y / top for y in raw]
    fits: list[ModelFit] = []
    for name, f in MODELS:
        if name == "1":
            mean = sum(ys) / len(ys)
            fits.append(ModelFit(name, 0.0, mean * top, 0.0, _rel_rmse(ys, [mean] * len(ys))))
            continue
        try:
            xs = [float(f(n)) for n in xs_n]
        except OverflowError:
            continue
        if not all(math.isfinite(x) for x in xs):
            continue
        a, b = _linear_fit(xs, ys)
        preds = [a * x + b for x in xs]
        fits.append(ModelFit(name, a * top, b * top, _r2(ys, preds), _rel_rmse(ys, preds)))
    mean = sum(ys) / len(ys)
    sd = math.sqrt(sum((y - mean) ** 2 for y in ys) / len(ys))
    if mean > 0 and sd / mean < FLAT_CV:
        # A flat curve: report the constant model's own fit. R² of a constant is 0 by
        # definition, so it is not dressed up as a goodness-of-fit (it used to show 1 - CV).
        flat = next(f for f in fits if f.model == "1")
        return FitResult(flat, tuple(fits))
    # Pick by relative error; a simpler model wins when it is nearly as good (Occam).
    low = min(f.rel_error for f in fits)
    best = min(
        (f for f in fits if f.rel_error <= low * (1.0 + SIMPLER_WITHIN) + 1e-12),
        key=lambda f: MODEL_ORDER[f.model],
    )
    return FitResult(best, tuple(fits))


#: N must span at least this factor for the overhead check to mean anything.
OVERHEAD_SPAN_N = 10.0
#: ...and if time grows by less than this factor over that span, fixed cost dominates.
OVERHEAD_MAX_GROWTH = 3.0


def overhead_dominated(ns: Sequence[float], ts: Sequence[Optional[float]]) -> bool:
    """True when per-run fixed cost (process start, reading input) swamps the algorithm.

    Over a 10x (or wider) range of N any algorithm that reads its input grows at least
    linearly; if the measured time grows less than 3x, the curve is mostly start-up cost and
    its fitted model (often a spurious O(1)) says nothing about the algorithm."""
    pts = [(float(n), float(t)) for n, t in zip(ns, ts) if n and n > 0 and t is not None and t > 0]
    if len(pts) < 3:
        return False
    n_lo, n_hi = min(p[0] for p in pts), max(p[0] for p in pts)
    t_lo, t_hi = min(p[1] for p in pts), max(p[1] for p in pts)
    return n_hi / n_lo >= OVERHEAD_SPAN_N and t_hi / t_lo < OVERHEAD_MAX_GROWTH


def sizes(start: int = 100, stop: int = 10_000, count: int = 8) -> list[int]:
    """Geometrically spaced, distinct N values from ``start`` to ``stop`` inclusive."""
    start, stop, count = max(1, int(start)), max(1, int(stop)), max(2, int(count))
    if stop < start:
        start, stop = stop, start
    if start == stop:
        return [start]
    ratio = (stop / start) ** (1.0 / (count - 1))
    out: list[int] = []
    for i in range(count):
        v = int(round(start * ratio**i))
        if not out or v > out[-1]:
            out.append(v)
    out[-1] = stop
    return out


@dataclass(frozen=True)
class Crossover:
    faster_before: str
    faster_after: str
    n: float


def crossovers(ns: Sequence[float], series: Mapping[str, Sequence[Optional[float]]]) -> list[Crossover]:
    """Where one implementation overtakes another (interpolated in log-log space)."""
    out: list[Crossover] = []
    names = list(series)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            ta, tb = series[a], series[b]
            for k in range(len(ns) - 1):
                pts = (ta[k], tb[k], ta[k + 1], tb[k + 1])
                if any(v is None or v <= 0 for v in pts):
                    continue
                d0 = math.log(ta[k]) - math.log(tb[k])
                d1 = math.log(ta[k + 1]) - math.log(tb[k + 1])
                if d0 == 0 or d1 == 0 or (d0 > 0) == (d1 > 0):
                    continue
                frac = d0 / (d0 - d1)
                ln = math.log(ns[k]) + frac * (math.log(ns[k + 1]) - math.log(ns[k]))
                before, after = (b, a) if d0 > 0 else (a, b)
                out.append(Crossover(before, after, math.exp(ln)))
    return sorted(out, key=lambda c: c.n)


INPUT_KINDS = {
    "count_then_values": "N on the first line, then N random integers",
    "values_only": "N random integers on one line",
    "n_only": "Just N",
}


def make_input(n: int, kind: str = "count_then_values", *, seed: int = 42) -> bytes:
    rng = random.Random(seed + n)
    if kind == "n_only":
        return f"{n}\n".encode()
    values = " ".join(str(rng.randint(0, 1_000_000)) for _ in range(n))
    if kind == "values_only":
        return f"{values}\n".encode()
    return f"{n}\n{values}\n".encode()


def _csv_field(text: str) -> str:
    """RFC 4180: quote the whole field when needed, doubling embedded quotes."""
    if any(ch in text for ch in (",", chr(34), chr(13), chr(10))):
        return '"' + text.replace('"', '""') + '"'
    return text


def to_csv(ns: Sequence[int], series: Mapping[str, Sequence[Optional[float]]], fits: Mapping[str, FitResult]) -> str:
    """Rows of N × implementation medians (ms), then one fit summary line per implementation."""
    names = list(series)
    lines = ["N," + ",".join(_csv_field(f"{n} median_ms") for n in names)]
    for i, n in enumerate(ns):
        cells = []
        for name in names:
            v = series[name][i]
            cells.append("" if v is None else f"{v / 1e6:.6f}")
        lines.append(f"{n}," + ",".join(cells))
    lines.append("")
    lines.append("implementation,best_fit,r2," + ",".join(f"r2_{m}" for m, _ in MODELS))
    for name in names:
        fr = fits.get(name)
        if fr is None:
            continue
        lines.append(f"{_csv_field(name)},{fr.label},{fr.best.r2:.4f}," + ",".join(f"{f.r2:.4f}" for f in fr.fits))
    return "\n".join(lines) + "\n"
