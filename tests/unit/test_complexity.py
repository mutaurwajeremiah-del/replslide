"""P2-10: Empirical Complexity Studio — model fitting, sizes, crossovers, CSV, study runner."""
from __future__ import annotations

import math
import shutil
import time
from pathlib import Path

import pytest

from application.complexity_service import StudySpec, run_study
from domain.complexity import MODELS, crossovers, fit_models, make_input, sizes, to_csv

NS = sizes(100, 10_000, 8)


@pytest.mark.parametrize(
    "model, f",
    [
        ("n", lambda n: 50 * n + 2000),
        ("n log n", lambda n: 7 * n * math.log2(n) + 500),
        ("n²", lambda n: 0.4 * n * n + 1000),
        ("n³", lambda n: 1e-4 * n**3 + 10),
        ("log n", lambda n: 3000 * math.log2(n) + 100),
    ],
)
def test_fit_recovers_known_curves(model: str, f) -> None:
    noise = [1.0, 1.02, 0.98, 1.01, 0.99, 1.03, 0.97, 1.0]
    ts = [f(n) * k for n, k in zip(NS, noise)]
    res = fit_models(NS, ts)
    assert res.best.model == model, [(x.model, round(x.r2, 4)) for x in res.fits]
    assert res.best.r2 > 0.98
    assert res.label == f"O({model})"


def test_flat_data_is_constant_and_too_few_points_raise() -> None:
    assert fit_models(NS, [1000.0 + (i % 2) * 20 for i in range(len(NS))]).best.model == "1"
    with pytest.raises(ValueError):
        fit_models([1, 2], [1.0, 2.0])


def test_sizes_are_geometric_distinct_and_inclusive() -> None:
    assert NS[0] == 100 and NS[-1] == 10_000 and len(NS) == 8
    assert all(b > a for a, b in zip(NS, NS[1:]))
    assert sizes(10, 12, 8) == [10, 11, 12]


def test_crossover_between_quadratic_and_nlogn() -> None:
    ns = sizes(10, 10_000, 10)
    quad = [2.0 * n * n for n in ns]
    nlogn = [400.0 * n * math.log2(n) for n in ns]
    cs = crossovers(ns, {"bubble.c": quad, "quick.c": nlogn})
    assert len(cs) == 1
    c = cs[0]
    assert (c.faster_before, c.faster_after) == ("bubble.c", "quick.c")
    assert 1000 < c.n < 3000  # 2n² = 400 n log2 n near n ≈ 2200


def test_inputs_and_csv() -> None:
    assert make_input(5, "n_only") == b"5\n"
    lines = make_input(5).decode().split("\n")
    assert lines[0] == "5" and len(lines[1].split()) == 5
    assert make_input(5) == make_input(5)  # deterministic
    fits = {"a.c": fit_models(NS, [n * 10.0 for n in NS])}
    csv = to_csv(NS, {"a.c": [n * 10.0 for n in NS]}, fits)
    assert csv.splitlines()[0] == "N,a.c median_ms"  # valid RFC 4180 (no partly-quoted field)
    assert csv.splitlines()[1].startswith("100,")
    assert "a.c,O(n)," in csv
    import csv as csvmod
    import io

    odd = 'x, "y".c'
    text = to_csv(NS, {odd: [n * 10.0 for n in NS]}, {odd: fit_models(NS, [n * 10.0 for n in NS])})
    rows = list(csvmod.reader(io.StringIO(text)))
    assert rows[0] == ["N", f"{odd} median_ms"]
    assert [r for r in rows if r and r[0] == odd][0][1] == "O(n)"


def test_fit_models_survives_subnormal_zero_and_huge_timings():
    for ts in ([1e-200, 2e-200, 4e-200, 8e-200], [0.0, 1e-300, 0.0, 1e-310], [1e300, 2e300, 4e300, 8e300],
               [0.0, 0.0, 0.0, 0.0]):
        r = fit_models([10, 20, 40, 80], ts)
        assert r.best.model in dict(MODELS)
        assert all(math.isfinite(f.a) and math.isfinite(f.b) for f in r.fits)
    assert fit_models([10, 20, 40, 80], [1e-200, 2e-200, 4e-200, 8e-200]).label == "O(n)"


def test_run_study_with_fake_rounds_and_cancel() -> None:
    calls: list[int] = []

    def round_(n: int, data: bytes) -> dict:
        calls.append(n)
        assert data.startswith(f"{n}\n".encode())
        return {"bubble.c": 2.0 * n * n, "quick.c": 400.0 * n * math.log2(n), "broken.c": None}

    spec = StudySpec(("bubble.c", "quick.c", "broken.c"), tuple(sizes(10, 10_000, 10)))
    progress: list[tuple[int, int]] = []
    res = run_study(spec, round_, on_progress=lambda i, t, _n: progress.append((i, t)))
    assert calls == list(spec.sizes)
    assert res.fits["bubble.c"].best.model == "n²" and res.fits["quick.c"].best.model == "n log n"
    assert "broken.c" not in res.fits and any("broken.c" in n for n in res.notes)
    assert res.crossovers and progress[-1] == (10, 10)

    stop_after = iter([False, False, True])
    part = run_study(spec, round_, cancelled=lambda: next(stop_after, True))
    assert part.cancelled and len(part.sizes) == 2


@pytest.mark.skipif(shutil.which("gcc") is None, reason="needs gcc")
def test_controller_study_with_real_c_programs(tmp_path: Path) -> None:
    from application.workspace_controller import WorkspaceController, WorkspacePaths
    from contracts.testing import FakeClock, FakeScheduler

    clock = FakeClock()
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    ctrl = WorkspaceController(clock=clock, scheduler=FakeScheduler(clock), paths=paths, safe_mode=True)
    ctrl.probe_environment(run_com_probe=False)
    try:
        ctrl.create_or_open_sample_project(tmp_path / "samples")
        root = ctrl.projects.root
        (root / "src" / "sum.c").write_text(
            "#include <stdio.h>\nint main(void){int n;long s=0,x;if(scanf(\"%d\",&n)!=1)return 1;"
            "for(int i=0;i<n;i++){scanf(\"%ld\",&x);s+=x;}printf(\"%d\\n\",n);return 0;}\n",
            encoding="utf-8",
        )
        ctrl._gui_dispatch = lambda fn: fn()
        done: list = []
        ctrl.run_complexity_study_async(
            StudySpec(("src/sum.c",), (100, 300, 1000)), repetitions=2, warmups=0, on_done=done.append
        )
        deadline = time.monotonic() + 120
        while not done and time.monotonic() < deadline:
            time.sleep(0.1)
        assert done and done[0] is not None
        result = done[0]
        assert result.sizes == [100, 300, 1000]
        assert all(t is not None and t > 0 for t in result.series["src/sum.c"])
        assert "src/sum.c" in result.fits
    finally:
        ctrl.shutdown()
