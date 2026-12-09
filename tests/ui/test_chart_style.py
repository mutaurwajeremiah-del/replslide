"""Tests for colorblind-safe gradient chart tokens, styling helpers, and renders."""
from __future__ import annotations

import math
import re
from pathlib import Path

from PySide6.QtGui import QColor, QImage

from application.complexity_service import StudySpec, run_study
from contracts.view_states import BenchmarkRow, BenchmarkViewState
from domain.polls import PollResults
from domain.viz import VizFrame
from theme.tokens import ThemeTokens
from ui.chart_style import (
    deoverlap_y,
    format_compact_n,
    multi_stop_area_gradient,
    nice_linear_ticks,
    nice_log_ticks,
)
from ui.dialogs.complexity_studio import MEMORY, ComplexityChart
from ui.file_colors import PALETTE_END, PALETTE_SIZE, FileColors, palette_gradient_hex
from ui.polls import _Bars
from ui.widgets.benchmark_chart import BenchmarkChart
from ui.widgets.viz_view import VizCanvas


def _tokens() -> ThemeTokens:
    repo_root = Path(__file__).resolve().parents[2]
    return ThemeTokens.load(repo_root / "design" / "design_tokens.json")


def test_gradient_and_chart_tokens_present_and_contrast_passes() -> None:
    tokens = _tokens()
    assert tokens.validate_contrast() == []
    required = (
        *PALETTE_END,
        "chart-bg",
        "chart-bg-end",
        "chart-grid",
        "chart-track",
        "chart-legend-bg",
        "viz-default",
        "viz-default-end",
        "viz-swap",
        "viz-swap-end",
        "viz-cmp",
        "viz-cmp-end",
        "viz-mark",
        "viz-mark-end",
    )
    for mode in ("light", "dark"):
        colors = tokens.colors(mode)
        for key in required:
            assert colors.get(key) and QColor(colors[key]).isValid(), (mode, key)
        pairs = [palette_gradient_hex(i, colors) for i in range(PALETTE_SIZE)]
        assert all(s != e for s, e in pairs)


def test_file_colors_gradient_lookup() -> None:
    fc = FileColors(lambda: ["src/a.c", "src/b.py"])
    s0, e0 = fc.gradient("src/a.c")
    s1, e1 = fc.gradient("src/b.py")
    assert s0.isValid() and e0.isValid() and s1.isValid() and e1.isValid()
    assert s0 != s1


def test_nice_ticks_and_compact_formatting() -> None:
    lin = nice_linear_ticks(0.0, 10_000.0, target=5)
    assert len(lin) >= 3 and lin == sorted(lin) and lin[0] >= 0.0 and lin[-1] <= 10_000.0
    assert nice_linear_ticks(42.0, 42.0) == [42.0]
    tiny = nice_linear_ticks(1e-6, 5e-6, target=4)
    assert len(tiny) >= 2 and all(math.isfinite(v) for v in tiny)

    log_t = nice_log_ticks(100.0, 10_000.0)
    assert len(log_t) >= 3 and log_t == sorted(log_t)
    assert format_compact_n(100) == "100"
    assert format_compact_n(2500) == "2.5k"
    assert format_compact_n(1_000_000) == "1M"

    spread = deoverlap_y([100.0, 102.0, 105.0], min_gap=20.0, lo=10.0, hi=250.0)
    assert len(spread) == 3
    assert spread[1] - spread[0] >= 19.5 and spread[2] - spread[1] >= 19.5
    grad = multi_stop_area_gradient(20.0, 200.0, QColor(86, 180, 233), QColor(43, 108, 176), dark=True, peak_alpha=76)
    assert len(grad.stops()) == 4


def test_all_charts_render_in_light_and_dark_modes(app) -> None:
    tokens = _tokens()
    res = run_study(
        StudySpec(("src/bubble.c", "src/merge.py"), (100, 300, 1000, 3000, 10000)),
        lambda n, _d: {
            "src/bubble.c": (int(1.8 * n * n), 2_000_000, (int(1.6 * n * n), int(1.8 * n * n), int(2.1 * n * n))),
            "src/merge.py": (int(450 * n * math.log2(n)), 2_000_000 + 64 * n, (int(410 * n * math.log2(n)), int(450 * n * math.log2(n)), int(490 * n * math.log2(n)))),
        },
    )
    frame = VizFrame(
        array=(2, 5, 9, 1, 6),
        swap=(0, 1),
        cmp=(2, 3),
        mark=(4,),
        pointers=(("i", 0), ("j", 3)),
        stack=(10, 20, 30),
        label="Swap out-of-order values",
    )
    bench_state = BenchmarkViewState(
        rows=(
            BenchmarkRow("bubble.c", median_ns=1_800_000, min_ns=1_500_000, max_ns=2_200_000, iqr_ns=250_000),
            BenchmarkRow("merge.py", median_ns=620_000, min_ns=540_000, max_ns=710_000, iqr_ns=80_000),
        ),
        caption="Sample comparison",
    )
    poll_res = PollResults(
        poll_id="p1",
        kind="predict",
        question="Which is faster?",
        options=("bubble.c", "merge.py", "Both equal"),
        counts=(("bubble.c", 3), ("merge.py", 12), ("Both equal", 1)),
        total=16,
        open=False,
        revealed=True,
    )

    for mode in ("light", "dark"):
        colors = tokens.colors(mode)

        chart = ComplexityChart()
        chart.set_colors(colors)
        chart.resize(720, 420)
        chart.set_result(res)
        for metric, log in (("time", False), ("time", True), (MEMORY, False)):
            chart.set_metric(metric)
            chart.set_log_log(log)
            chart._hover_n_idx = 2
            img = QImage(chart.size(), QImage.Format.Format_ARGB32)
            img.fill(0)
            chart.render(img)
            assert not img.isNull()
        chart._hover_n_idx = None

        viz = VizCanvas()
        viz.set_colors(colors)
        viz.resize(720, 260)
        viz.set_frame(frame)
        vimg = QImage(viz.size(), QImage.Format.Format_ARGB32)
        vimg.fill(0)
        viz.render(vimg)
        assert not vimg.isNull()

        bench = BenchmarkChart()
        bench.set_colors(colors)
        bench.resize(520, 200)
        bench.update_state(bench_state)
        bimg = QImage(bench.size(), QImage.Format.Format_ARGB32)
        bimg.fill(0)
        bench.render(bimg)
        assert not bimg.isNull()

        bars = _Bars()
        bars.results = poll_res
        bars.resize(480, 140)
        pimg = QImage(bars.size(), QImage.Format.Format_ARGB32)
        pimg.fill(0)
        bars.render(pimg)
        assert not pimg.isNull()


def test_chart_modules_have_no_hex_color_literals() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    for rel in (
        "ui/chart_style.py",
        "ui/dialogs/complexity_studio.py",
        "ui/widgets/viz_view.py",
        "ui/widgets/benchmark_chart.py",
        "ui/polls.py",
        "ui/file_colors.py",
    ):
        src = (repo_root / rel).read_text(encoding="utf-8")
        assert re.search(r"#[0-9A-Fa-f]{3,8}", src) is None, rel
