from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtGui import QColor

from contracts.enums import Correctness
from contracts.view_states import BenchmarkRow, BenchmarkViewState
from ui.widgets.benchmark_chart import BenchmarkChart


def _colors() -> dict[str, str]:
    return {"accent": "#2455AA", "text": "#111111", "text-muted": "#777777", "border": "#CCCCCC", "surface": "#FFFFFF", "error": "#AA2222"}


def test_accessible_summary_describes_timed_and_untimed_rows(app) -> None:
    chart = BenchmarkChart()
    chart.update_state(BenchmarkViewState(rows=(BenchmarkRow("sort_c", median_ns=3_200_000), BenchmarkRow("bad", median_ns=10, correctness=Correctness.FAILED))))
    assert chart.accessible_summary() == "Benchmark: sort_c 3.20 ms. 1 implementation not timed."
    assert chart.accessibleDescription() == chart.accessible_summary()


def test_empty_and_single_result_render(app) -> None:
    chart = BenchmarkChart()
    chart.resize(500, 240)
    chart.set_colors(_colors())
    assert not chart.grab().isNull()
    chart.update_state(BenchmarkViewState(rows=(BenchmarkRow("single", median_ns=1200, min_ns=1000, max_ns=1400),)))
    assert not chart.grab().isNull()


def test_failed_rows_are_not_in_bar_layout_and_baseline_is_zero(app) -> None:
    chart = BenchmarkChart()
    chart.resize(600, 360)
    chart.set_colors(_colors())
    chart.update_state(BenchmarkViewState(rows=(BenchmarkRow("fast", median_ns=100, min_ns=80, max_ns=120), BenchmarkRow("slow", median_ns=200, min_ns=180, max_ns=220), BenchmarkRow("failed", median_ns=150, correctness=Correctness.FAILED))))
    chart.grab()
    assert [item["id"] for item in chart._layout_rows] == ["fast", "slow"]
    assert chart._layout_rows[0]["baseline"] == chart._layout_rows[1]["baseline"] == 140.0
    assert chart._layout_rows[0]["bar_width"] * 2 == chart._layout_rows[1]["bar_width"]


def test_twenty_rows_get_the_minimum_bar_height(app) -> None:
    chart = BenchmarkChart()
    chart.update_state(BenchmarkViewState(rows=tuple(BenchmarkRow(f"item_{index}", median_ns=index + 1) for index in range(20))))
    assert chart.minimumHeight() >= 20 * 14


def test_chart_source_has_no_hex_color_literals() -> None:
    source = Path("ui/widgets/benchmark_chart.py").read_text(encoding="utf-8")
    assert re.search(r"#[0-9A-Fa-f]{3,8}", source) is None
