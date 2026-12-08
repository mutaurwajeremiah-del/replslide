from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt

from contracts.enums import Correctness
from contracts.view_states import BenchmarkRow, BenchmarkViewState
from ui.models.benchmark_model import SORT_ROLE, BenchmarkTableModel, format_ns


def test_format_ns_unit_boundaries() -> None:
    assert format_ns(None) == "—"
    assert format_ns(850) == "850 ns"
    assert format_ns(12_400) == "12.4 µs"
    assert format_ns(3_210_000) == "3.21 ms"
    assert format_ns(1_250_000_000) == "1.250 s"


def test_cell_text_for_pass_failed_and_missing_statistics(app) -> None:
    model = BenchmarkTableModel()
    model.update_state(
        BenchmarkViewState(
            rows=(
                BenchmarkRow("sort_c", language="c", repetitions=8, median_ns=3_200_000, min_ns=2_000_000, max_ns=4_000_000, iqr_ns=500_000, correctness=Correctness.PASSED),
                BenchmarkRow("broken", language="python", repetitions=0, median_ns=None, min_ns=1, max_ns=2, correctness=Correctness.FAILED, notes="Build failed."),
                BenchmarkRow("untested", correctness=Correctness.NOT_CHECKED),
            )
        )
    )
    assert model.data(model.index(0, 2)) == "3.20 ms"
    assert model.data(model.index(0, 6)) == "—"  # peak memory not measured
    assert model.data(model.index(0, 8)) == "Passed"
    assert model.data(model.index(1, 2)) == "—"
    assert model.data(model.index(1, 3)) == "—"
    assert model.data(model.index(1, 8)) == "FAILED"
    assert model.data(model.index(1, 9)) == "Build failed."
    assert model.data(model.index(2, 8)) == "Not checked"


def test_sort_role_returns_raw_nanoseconds_and_caption(app) -> None:
    model = BenchmarkTableModel()
    state = BenchmarkViewState(
        rows=(BenchmarkRow("fast", median_ns=850), BenchmarkRow("slow", median_ns=12_400)),
        caption="Measured on this machine.",
    )
    model.update_state(state)
    assert model.data(model.index(0, 2), SORT_ROLE) == 850
    assert model.data(model.index(1, 2), SORT_ROLE) == 12_400
    assert model.caption == state.caption
