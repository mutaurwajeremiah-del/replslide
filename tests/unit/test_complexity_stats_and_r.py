"""Sturdier Complexity statistics (AICc support, 95% band, quartiles) and the R export."""
from __future__ import annotations

import math
import shutil
import subprocess
from pathlib import Path

import pytest

from application.complexity_service import StudySpec, run_study
from domain.complexity import fit_models, quartiles, sizes, t_critical, to_csv
from domain.complexity_r import r_script

NS = sizes(100, 10_000, 8)
NOISE = [1.0, 1.10, 0.92, 1.06, 0.95, 1.12, 0.9, 1.0]


def test_band_covers_the_true_curve_and_narrows_with_less_noise() -> None:
    f = lambda n: 0.4 * n * n + 1000  # noqa: E731
    noisy = fit_models(NS, [f(n) * k for n, k in zip(NS, NOISE)])
    calm = fit_models(NS, [f(n) * (1 + (k - 1) / 5) for n, k in zip(NS, NOISE)])
    for n in (NS[0], NS[3], NS[-1]):
        lo, hi = noisy.best.interval(n)
        assert lo < f(n) < hi
        c_lo, c_hi = calm.best.interval(n)
        assert (c_hi - c_lo) < (hi - lo)
    assert noisy.decisive and noisy.support_of("n²") > 0.9


def test_narrow_range_says_it_cannot_tell_n_from_n_log_n() -> None:
    small = sizes(100, 400, 5)
    fit = fit_models(small, [7 * n * math.log2(n) * k for n, k in zip(small, NOISE)])
    assert not fit.decisive
    assert fit.verdict == "O(n) or O(n log n)"
    assert abs(sum(w for _m, w in fit.support) - 1.0) < 1e-9


def test_flat_fit_has_a_band_and_is_decisive() -> None:
    fit = fit_models(NS, [1000.0 + (i % 2) * 20 for i in range(len(NS))])
    assert fit.best.model == "1" and fit.decisive
    lo, hi = fit.best.interval(5000)
    assert lo < 1010 < hi


def test_quartiles_and_t_table() -> None:
    assert quartiles([5, 1, 3, 2, 4]) == (2.0, 4.0)
    assert quartiles([7]) is None
    assert t_critical(1) == 12.706 and t_critical(30) == 2.042 and 1.96 < t_critical(200) < 1.98


def test_study_keeps_the_spread_of_runs_and_explains_a_tie() -> None:
    small = (100, 150, 220, 300, 400)

    def round_(n, _d):
        k = NOISE[small.index(n)]
        t = int(7 * n * math.log2(n) * k)
        return {"a.py": (t, None, (t - 50, t - 10, t, t + 10, t + 90))}

    res = run_study(StudySpec(("a.py",), small, repetitions=5), round_)
    assert res.spread["a.py"][0] == (res.series["a.py"][0] - 10, res.series["a.py"][0] + 10)
    assert any("can't tell them apart" in note for note in res.notes)
    csv = res.csv()
    assert "a.py q1_ms" in csv.splitlines()[0] and ",no," in csv
    # A plain (median-only) CSV keeps its old first line.
    assert to_csv(NS, {"b.c": [float(n) for n in NS]}, {}).splitlines()[0] == "N,b.c median_ms"


def _study():
    def round_(n, _d):
        a = int(2.0 * n * n)
        b = int(300.0 * n * math.log2(n))
        return {
            "src/bubble.c": (a, 1_000_000, (int(a * 0.95), a, int(a * 1.1))),
            'src/my "quick".py': (b, 8_000_000 + 80 * n, (int(b * 0.9), b, int(b * 1.05))),
        }

    return run_study(StudySpec(("src/bubble.c", 'src/my "quick".py'), tuple(sizes(100, 5000, 7))), round_)


def test_r_script_has_the_data_colours_and_both_drawing_paths() -> None:
    res = _study()
    text = r_script(
        res.sizes, res.series, res.fits, spread=res.spread,
        colors={"src/bubble.c": "#56B4E9"}, png_path="out/complexity.png",
    )
    assert '"bubble.c" = "#56B4E9"' in text
    assert '"my \\"quick\\".py"' in text  # quotes escaped for R
    assert "requireNamespace(\"ggplot2\"" in text and "geom_ribbon" in text and "polygon(" in text
    assert "lm(value ~ I(n^2)" in text  # refit hint for the first file's model
    mem = r_script(res.sizes, res.memory, res.memory_fits, memory=True)
    assert 'y_label <- "peak memory (MB)"' in mem


RSCRIPT = shutil.which("Rscript") or next(
    (str(p) for p in sorted(Path("C:/Program Files/R").glob("R-*/bin/Rscript.exe"), reverse=True)), None
)


@pytest.mark.skipif(RSCRIPT is None, reason="R is not installed")
@pytest.mark.parametrize("log_log", [False, True])
def test_r_script_runs_in_r_and_saves_the_png(tmp_path: Path, log_log: bool) -> None:
    res = _study()
    png = tmp_path / "complexity.png"
    script = tmp_path / "complexity.R"
    script.write_text(
        r_script(res.sizes, res.series, res.fits, spread=res.spread, log_log=log_log, png_path=png.as_posix()),
        encoding="utf-8",
    )
    out = subprocess.run([RSCRIPT, str(script)], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    assert png.is_file() and png.stat().st_size > 10_000
    assert "O(n²)" in out.stdout or "O(n\\u00b2)" in out.stdout or "bubble.c" in out.stdout
