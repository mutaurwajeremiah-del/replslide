from __future__ import annotations

import csv
import io
import json
from dataclasses import replace

import pytest

from contracts.enums import Correctness
from contracts.errors import ValidationError
from domain.benchmark import (
    BenchmarkRecord,
    caption,
    comparability_warnings,
    iqr,
    launch_overhead_warning,
    median,
    quartiles,
    records_from_json,
    records_to_csv,
    records_to_json,
    summarize,
    to_row,
)


def record(**changes: object) -> BenchmarkRecord:
    base = BenchmarkRecord(
        benchmark_id="bench-1",
        implementation_id="impl-1",
        language="c",
        toolchain="gcc",
        version="13.2",
        flags="-O2",
        input_hash="hash-a",
        input_size=100,
        seed=7,
        warmups=2,
        repetitions=10,
        raw_ns=(10, 20, 30),
        median_ns=20,
        min_ns=10,
        max_ns=30,
        iqr_ns=10,
        correctness=Correctness.PASSED,
        exit_status=0,
        timestamp_utc="2026-12-05T12:00:00+00:00",
        notes="quoted, text; safely",
    )
    return replace(base, **changes)


def test_median_quartiles_and_iqr_for_odd_even_and_single_sample() -> None:
    assert median([3, 1, 2]) == 2
    assert median([4, 1, 2, 3]) == 2.5
    assert median([9]) == 9
    assert quartiles([1]) == (1, 1)
    assert quartiles([1, 2, 3, 4]) == (1.75, 3.25)
    assert iqr([1, 2, 3, 4]) == 1.5


def test_summarize_rounds_interpolated_statistics_and_empty_is_error() -> None:
    assert summarize([1, 2, 3, 4]) == {
        "median_ns": 2,
        "min_ns": 1,
        "max_ns": 4,
        "iqr_ns": 2,
    }
    assert summarize([5]) == {"median_ns": 5, "min_ns": 5, "max_ns": 5, "iqr_ns": 0}
    with pytest.raises(ValidationError) as exc_info:
        summarize([])
    assert exc_info.value.info.code == "NO_SAMPLES"


def test_json_round_trip_and_row_mapping() -> None:
    original = [record(), record(implementation_id="impl-2", correctness=Correctness.FAILED)]
    text = records_to_json(original)
    parsed_json = json.loads(text)
    assert parsed_json[0]["correctness"] == "passed"
    assert parsed_json[0]["raw_ns"] == [10, 20, 30]
    assert records_from_json(text) == original
    row = to_row(original[0])
    assert row.implementation_id == "impl-1"
    assert row.repetitions == 10 and row.flags == "-O2"
    assert row.correctness == Correctness.PASSED


def test_csv_uses_field_order_and_rfc4180_quoting() -> None:
    text = records_to_csv([record()])
    parsed = list(csv.DictReader(io.StringIO(text, newline="")))
    assert list(parsed[0]) == list(BenchmarkRecord.__dataclass_fields__)
    assert parsed[0]["raw_ns"] == "10;20;30"
    assert parsed[0]["correctness"] == "passed"
    assert parsed[0]["notes"] == "quoted, text; safely"
    assert '"quoted, text; safely"' in text


def test_launch_overhead_warning_boundary_and_custom_threshold() -> None:
    warning = "Process launch overhead may dominate this measurement (median < 50 ms). Use a larger input."
    assert launch_overhead_warning(49_999_999) == warning
    assert launch_overhead_warning(50_000_000) is None
    assert launch_overhead_warning(9, threshold_ns=10) == warning


def test_comparability_warnings_cover_each_condition_once() -> None:
    records = [
        record(repetitions=3, flags="-O0", correctness=Correctness.FAILED),
        record(
            implementation_id="impl-2",
            language="python",
            flags="/Od",
            input_hash="hash-b",
            repetitions=4,
        ),
    ]
    assert comparability_warnings(records) == [
        "Builds use different compiler flags.",
        "A debug build was measured; compare optimised builds.",
        "Implementations were not run on the same input.",
        "Languages differ; interpreter start-up cost is included.",
        "Few repetitions; treat results as rough.",
        "An implementation failed the correctness check and was not timed.",
    ]
    assert comparability_warnings([record()]) == []


def test_caption_adds_size_only_when_every_record_has_the_same_size() -> None:
    base = "Measured on this machine. Runtime is not time complexity."
    assert caption([]) == base
    assert caption([record(), record(implementation_id="impl-2")]) == base + " Input size n = 100."
    assert caption([record(), record(implementation_id="impl-2", input_size=None)]) == base
    assert caption([record(), record(implementation_id="impl-2", input_size=200)]) == base
