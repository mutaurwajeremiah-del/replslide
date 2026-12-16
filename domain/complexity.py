"""Empirical Complexity Studio maths (P2-10). Pure and deterministic.

Fits measured runtime t(N) to 1, log n, n, n log n, n², n³ with least squares
(t ≈ a·f(n) + b, a ≥ 0, weighted by relative error), reports R² for each, picks the best, finds crossover points
between implementations, and formats CSV.

Picking the model is not left to R² (every growing curve scores near 1). Each model gets a
corrected Akaike score (AICc) from its relative error and its number of parameters; the
scores give each model a share of support, and when the runner-up is within 2 points of
the winner the data cannot tell them apart, which the Studio says instead of guessing.
Every fit also carries a 95% confidence band (how sure the curve is), and repeated runs
per size give quartile error bars.
"""
from __future__ import annotations

import dataclasses
import math
import random
from dataclasses import dataclass, field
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
#: Models whose AICc is within this of the lowest are about equally supported by the data:
#: the simplest of them is reported (Occam), and the result is marked as not decisive.
AICC_TIE = 2.0
#: Relative residuals below this are measurement precision, not information (keeps the
#: AICc of a near-perfect synthetic fit finite).
_RESIDUAL_FLOOR = 1e-6
#: Below this coefficient of variation the curve is treated as flat: O(1).
FLAT_CV = 0.10


_T975 = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179,
         2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064,
         2.060, 2.056, 2.052, 2.048, 2.045, 2.042)


def t_critical(df: int) -> float:
    """Two-sided 95% Student t value (the table, then a close approximation past df 30)."""
    if df < 1:
        return float("inf")
    return _T975[df - 1] if df <= len(_T975) else 1.96 + 2.5 / df


def quartiles(values: Sequence[float]) -> Optional[tuple[float, float]]:
    """25th and 75th percentile (linear interpolation): the middle half of repeated runs."""
    v = sorted(float(x) for x in values if x is not None and math.isfinite(x))
    if len(v) < 2:
        return None

    def at(q: float) -> float:
        pos = q * (len(v) - 1)
        lo = int(math.floor(pos))
        hi = min(lo + 1, len(v) - 1)
        return v[lo] + (v[hi] - v[lo]) * (pos - lo)

    return at(0.25), at(0.75)


@dataclass(frozen=True)
class ModelFit:
    model: str
    a: float
    b: float
    r2: float
    rel_error: float = 0.0  # RMS of (predicted - measured) / measured
    aicc: float = float("inf")  # corrected Akaike score: lower is better supported
    # (sum of weights, weighted mean of f(n), weighted Sxx, residual variance, scale, t value),
    # all in the fit's normalised units; empty when no band could be computed.
    band: tuple[float, ...] = field(default=(), compare=False, repr=False)

    def predict(self, n: float) -> float:
        f = dict(MODELS)[self.model]
        return self.a * f(n) + self.b

    def interval(self, n: float) -> Optional[tuple[float, float]]:
        """95% confidence band of the fitted curve at ``n`` (how sure the curve is there)."""
        if len(self.band) != 6:
            return None
        sw, mx, sxx, s2, top, tcrit = self.band
        x = dict(MODELS)[self.model](n) if self.a > 0 else mx
        var = s2 * (1.0 / sw + ((x - mx) ** 2 / sxx if sxx > 0 else 0.0))
        if not math.isfinite(var) or var < 0:
            return None
        half = tcrit * math.sqrt(var) * top
        mid = self.predict(n)
        return mid - half, mid + half


@dataclass(frozen=True)
class FitResult:
    best: ModelFit
    fits: tuple[ModelFit, ...]  # in MODELS order
    support: tuple[tuple[str, float], ...] = ()  # Akaike weight per model, in MODELS order
    flat: bool = False  # chosen as O(1) because the curve hardly varies
    # The neighbouring model the verdict flips to when one size is left out: the choice
    # hinges on a single point, so the result is reported as a tie with it.
    fragile_with: Optional[str] = None
    points: int = 0  # how many sizes the fit used (fit_models fills it in)

    @property
    def label(self) -> str:
        return f"O({self.best.model})"

    def support_of(self, model: str) -> float:
        return dict(self.support).get(model, 0.0)

    def as_flat(self) -> "FitResult":
        """The same fits, reported as a flat curve (O(1)): used when start-up cost swamps
        the growth, so no growing model's fit means anything."""
        const = next((f for f in self.fits if f.model == "1"), self.best)
        return dataclasses.replace(self, best=const, flat=True, fragile_with=None)

    @property
    def runner_up(self) -> Optional[ModelFit]:
        if self.fragile_with is not None:
            partner = next((f for f in self.fits if f.model == self.fragile_with), None)
            if partner is not None:
                return partner
        others = [f for f in self.fits if f.model != self.best.model and math.isfinite(f.aicc)]
        return min(others, key=lambda f: f.aicc) if others else None

    @property
    def decisive(self) -> bool:
        """False when another model fits about as well: these sizes can't tell them apart."""
        if self.flat:
            return True
        if self.fragile_with is not None:
            return False
        other = self.runner_up
        return other is None or other.aicc >= self.best.aicc + AICC_TIE

    @property
    def inconclusive_reason(self) -> Optional[str]:
        """Why no Big-O class may be shown (spec 2.7), or None when the fit is usable.

        A flat curve, two models the data can't separate, or too few sizes: the table then
        says "Inconclusive" with this reason and never a class or a confidence %."""
        if self.flat:
            return "the runtime hardly changes with N (start-up and input reading dominate)"
        if 0 < self.points < STABILITY_MIN_POINTS:
            return f"only {self.points} sizes measured; at least {STABILITY_MIN_POINTS} are needed"
        if not self.decisive:
            other = self.runner_up
            pair = f"O({self.best.model}) and O({other.model})" if other is not None else "several models"
            return f"{pair} fit these sizes about equally well"
        return None

    @property
    def conclusive(self) -> bool:
        return self.inconclusive_reason is None

    @property
    def display(self) -> str:
        """What the results table shows: a class, or "Inconclusive"."""
        return self.verdict if self.conclusive else "Inconclusive"

    @property
    def verdict(self) -> str:
        """'O(n²)', or 'O(n log n) or O(n²)' when the data can't separate the two."""
        if self.decisive or self.runner_up is None:
            return self.label
        pair = sorted((self.best.model, self.runner_up.model), key=lambda m: MODEL_ORDER[m])
        return f"O({pair[0]}) or O({pair[1]})"


def _aicc(rel_errors_sq_sum: float, k: int, params: int) -> float:
    """Corrected Akaike score of a least-squares fit (params counts the noise level too)."""
    rss = max(rel_errors_sq_sum, k * _RESIDUAL_FLOOR**2)
    aic = k * math.log(rss / k) + 2 * params
    if k - params - 1 > 0:
        aic += 2 * params * (params + 1) / (k - params - 1)
    return aic


def _constant_band(ys: Sequence[float], top: float) -> tuple[float, ...]:
    k = len(ys)
    if k < 2:
        return ()
    m = sum(ys) / k
    var = sum((y - m) ** 2 for y in ys) / (k - 1)
    # Same shape as a sloped band with no slope: Var(mean) = s² / k.
    return (float(k), 0.0, 0.0, var, top, t_critical(k - 1))


def _sloped_band(xs: Sequence[float], ys: Sequence[float], a: float, b: float, top: float) -> tuple[float, ...]:
    k = len(ys)
    if k < 3:
        return ()
    ws = [1.0 / (max(y, 1e-9) ** 2) if y > 0 else 1.0 for y in ys]
    sw = sum(ws)
    mx = sum(w * x for w, x in zip(ws, xs)) / sw
    sxx = sum(w * (x - mx) ** 2 for w, x in zip(ws, xs))
    s2 = sum(w * (y - (a * x + b)) ** 2 for w, x, y in zip(ws, xs, ys)) / (k - 2)
    return (sw, mx, sxx, s2, top, t_critical(k - 2))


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


#: Leave-one-out needs this many sizes: with fewer, dropping one leaves too little to fit.
STABILITY_MIN_POINTS = 5


def fit_models(ns: Sequence[float], ts: Sequence[float]) -> FitResult:
    """Fit every model (see _fit_models) and record how many sizes the fit used."""
    result = _fit_models(ns, ts)
    k = sum(1 for n, t in zip(ns, ts) if n > 0 and t is not None and math.isfinite(t))
    return dataclasses.replace(result, points=k)


def _fit_models(ns: Sequence[float], ts: Sequence[float]) -> FitResult:
    """Fit every model; needs at least 3 points with N > 0.

    A decisive verdict must also survive leaving out any one size. When start-up jitter
    hides the growth at small N, the choice can hinge on a single point (a quadratic sort
    read as "O(n³)"); then the neighbouring model it flips to is reported alongside it."""
    pts = [(float(n), float(t)) for n, t in zip(ns, ts) if n > 0 and t is not None and math.isfinite(t)]
    if len(pts) < 3:
        raise ValueError("At least three (N, time) points are needed to fit a complexity model.")
    xs_n = [p[0] for p in pts]
    raw = [p[1] for p in pts]
    result = _fit_once(xs_n, raw)
    if result.flat or not result.decisive or len(pts) < STABILITY_MIN_POINTS:
        return result
    flips: dict[str, int] = {}
    for i in range(len(pts)):
        sub = _fit_once(xs_n[:i] + xs_n[i + 1:], raw[:i] + raw[i + 1:])
        m = sub.best.model
        if not sub.flat and m != result.best.model and abs(MODEL_ORDER[m] - MODEL_ORDER[result.best.model]) == 1:
            flips[m] = flips.get(m, 0) + 1
    if not flips:
        return result
    by_name = {f.model: f for f in result.fits}
    partner = max(flips, key=lambda m: (flips[m], -by_name[m].aicc if m in by_name else -math.inf))
    if partner not in by_name:
        return result
    # Occam, as for an AICc tie: report the simpler of the two first.
    simple, other = sorted((result.best.model, partner), key=lambda m: MODEL_ORDER[m])
    return FitResult(by_name[simple], result.fits, result.support, fragile_with=other)


def _fit_once(xs_n: Sequence[float], raw: Sequence[float]) -> FitResult:
    top = max(abs(y) for y in raw)
    if top <= 0:  # every timing is zero: flat, and exactly predicted
        flat = ModelFit("1", 0.0, 0.0, 1.0, 0.0)
        return FitResult(flat, tuple(ModelFit(name, 0.0, 0.0, 1.0, 0.0) for name, _f in MODELS))
    # Fit on timings scaled to max 1.0: relative error and R² don't change, and sub-normal or
    # enormous timings can no longer overflow / divide by zero inside the weighted fit.
    ys = [y / top for y in raw]
    k = len(ys)
    fits: list[ModelFit] = []
    for name, f in MODELS:
        if name == "1":
            mean = sum(ys) / k
            rel = _rel_rmse(ys, [mean] * k)
            fits.append(
                ModelFit(name, 0.0, mean * top, 0.0, rel, _aicc(k * rel * rel, k, 2), _constant_band(ys, top))
            )
            continue
        try:
            xs = [float(f(n)) for n in xs_n]
        except OverflowError:
            continue
        if not all(math.isfinite(x) for x in xs):
            continue
        a, b = _linear_fit(xs, ys)
        preds = [a * x + b for x in xs]
        rel = _rel_rmse(ys, preds)
        band = _sloped_band(xs, ys, a, b, top) if a > 0 else _constant_band(ys, top)
        fits.append(ModelFit(name, a * top, b * top, _r2(ys, preds), rel, _aicc(k * rel * rel, k, 3), band))
    low_aicc = min(f.aicc for f in fits)
    raw_w = [math.exp(-0.5 * (f.aicc - low_aicc)) if math.isfinite(f.aicc) else 0.0 for f in fits]
    total = sum(raw_w) or 1.0
    support = tuple((f.model, w / total) for f, w in zip(fits, raw_w))
    mean = sum(ys) / k
    sd = math.sqrt(sum((y - mean) ** 2 for y in ys) / k)
    if mean > 0 and sd / mean < FLAT_CV:
        # A flat curve: report the constant model's own fit. R² of a constant is 0 by
        # definition, so it is not dressed up as a goodness-of-fit (it used to show 1 - CV).
        flat = next(f for f in fits if f.model == "1")
        return FitResult(flat, tuple(fits), support, flat=True)
    # Lowest AICc wins; when simpler models are within AICC_TIE of it, the data supports
    # them about as well, so the simplest is reported (Occam) and the result is not decisive.
    best = min(
        (f for f in fits if f.aicc <= low_aicc + AICC_TIE),
        key=lambda f: MODEL_ORDER[f.model],
    )
    return FitResult(best, tuple(fits), support)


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


def to_csv(
    ns: Sequence[int],
    series: Mapping[str, Sequence[Optional[float]]],
    fits: Mapping[str, FitResult],
    spread: Optional[Mapping[str, Sequence[Optional[tuple[float, float]]]]] = None,
) -> str:
    """Rows of N × implementation medians (ms) (plus 25th/75th percentile columns when the
    runs were repeated), then one fit summary line per implementation."""
    names = list(series)
    spread = spread or {}
    header = []
    for name in names:
        header.append(_csv_field(f"{name} median_ms"))
        if name in spread:
            header += [_csv_field(f"{name} q1_ms"), _csv_field(f"{name} q3_ms")]
    lines = ["N," + ",".join(header)]
    for i, n in enumerate(ns):
        cells = []
        for name in names:
            v = series[name][i]
            cells.append("" if v is None else f"{v / 1e6:.6f}")
            if name in spread:
                q = spread[name][i] if i < len(spread[name]) else None
                cells += ["", ""] if q is None else [f"{q[0] / 1e6:.6f}", f"{q[1] / 1e6:.6f}"]
        lines.append(f"{n}," + ",".join(cells))
    lines.append("")
    lines.append(
        "implementation,best_fit,r2," + ",".join(f"r2_{m}" for m, _ in MODELS) + ",support,decisive,runner_up"
    )
    for name in names:
        fr = fits.get(name)
        if fr is None:
            continue
        runner = fr.runner_up.model if fr.runner_up else ""
        lines.append(
            f"{_csv_field(name)},{fr.label},{fr.best.r2:.4f},"
            + ",".join(f"{f.r2:.4f}" for f in fr.fits)
            + f",{fr.support_of(fr.best.model):.3f},{'yes' if fr.decisive else 'no'},{_csv_field(runner)}"
        )
    return "\n".join(lines) + "\n"
