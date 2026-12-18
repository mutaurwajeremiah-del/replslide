from __future__ import annotations

import csv
import io
import json
from dataclasses import asdict, dataclass, fields
from typing import Optional, Sequence, Tuple

from contracts.enums import Correctness
from contracts.errors import ValidationError
from contracts.view_states import BenchmarkRow


def median(xs: Sequence[float]) -> float:
    """Return the middle value, or the mean of the two middle values."""
    if not xs:
        raise ValidationError("NO_SAMPLES", "At least one timing sample is required.")
    ordered = sorted(float(value) for value in xs)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def quartiles(xs: Sequence[float]) -> Tuple[float, float]:
    """Return Q1 and Q3 using type-7 linear interpolation (NumPy default)."""
    if not xs:
        raise ValidationError("NO_SAMPLES", "At least one timing sample is required.")
    ordered = sorted(float(value) for value in xs)

    def quantile(probability: float) -> float:
        position = (len(ordered) - 1) * probability
        lower = int(position)
        upper = min(lower + 1, len(ordered) - 1)
        fraction = position - lower
        return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction

    return quantile(0.25), quantile(0.75)


def iqr(xs: Sequence[float]) -> float:
    """Return the interquartile range using type-7 quartiles."""
    first, third = quartiles(xs)
    return third - first


def summarize(raw_ns: Sequence[int]) -> dict[str, int]:
    """Summarize nanosecond timings, rounding interpolated values to integers."""
    if not raw_ns:
        raise ValidationError("NO_SAMPLES", "At least one timing sample is required.")
    values = tuple(int(value) for value in raw_ns)
    return {
        "median_ns": round(median(values)),
        "min_ns": min(values),
        "max_ns": max(values),
        "iqr_ns": round(iqr(values)),
    }


@dataclass(frozen=True)
class BenchmarkRecord:
    benchmark_id: str
    implementation_id: str
    language: str
    toolchain: str
    version: str
    flags: str
    input_hash: str
    input_size: Optional[int]
    seed: Optional[int]
    warmups: int
    repetitions: int
    raw_ns: Tuple[int, ...]
    median_ns: Optional[int]
    min_ns: Optional[int]
    max_ns: Optional[int]
    iqr_ns: Optional[int]
    correctness: Correctness
    exit_status: Optional[int]
    timestamp_utc: str
    notes: str = ""
    peak_memory_bytes: Optional[int] = None
    # (additive, v2.0) the first failure note, e.g. "trial 1: exited with code 3: Segmentation fault"
    failure: str = ""


def to_row(record: BenchmarkRecord) -> BenchmarkRow:
    """Convert a stored benchmark record into its immutable table row."""
    return BenchmarkRow(
        implementation_id=record.implementation_id,
        language=record.language,
        toolchain=record.toolchain,
        flags=record.flags,
        input_size=record.input_size,
        repetitions=record.repetitions,
        median_ns=record.median_ns,
        min_ns=record.min_ns,
        max_ns=record.max_ns,
        iqr_ns=record.iqr_ns,
        correctness=record.correctness,
        notes=record.notes,
        peak_memory_bytes=record.peak_memory_bytes,
    )


def _record_dict(record: BenchmarkRecord) -> dict[str, object]:
    data = asdict(record)
    data["correctness"] = record.correctness.value
    data["raw_ns"] = list(record.raw_ns)
    return data


def records_to_json(records: Sequence[BenchmarkRecord]) -> str:
    """Serialize records as a JSON list with stable enum and timing forms."""
    return json.dumps(
        [_record_dict(record) for record in records],
        ensure_ascii=False,
        indent=2,
    )


def records_from_json(text: str) -> list[BenchmarkRecord]:
    """Parse the JSON representation produced by :func:`records_to_json`."""
    try:
        raw_records = json.loads(text)
        if not isinstance(raw_records, list):
            raise ValueError("The root value must be a list.")
        parsed: list[BenchmarkRecord] = []
        for raw in raw_records:
            if not isinstance(raw, dict):
                raise ValueError("Each record must be an object.")
            data = dict(raw)
            data["raw_ns"] = tuple(int(value) for value in data["raw_ns"])
            data["correctness"] = Correctness(data["correctness"])
            parsed.append(BenchmarkRecord(**data))
        return parsed
    except (KeyError, TypeError, ValueError, json.JSONDecodeError, RecursionError) as exc:
        raise ValidationError(
            "BAD_BENCHMARK_DATA",
            "The benchmark data could not be read.",
            detail=str(exc),
            cause=exc,
        ) from exc


def records_to_csv(records: Sequence[BenchmarkRecord]) -> str:
    """Serialize records as RFC-4180 CSV in dataclass field order."""
    names = [field.name for field in fields(BenchmarkRecord)]
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=names, lineterminator="\r\n")
    writer.writeheader()
    for record in records:
        row = _record_dict(record)
        row["raw_ns"] = ";".join(str(value) for value in record.raw_ns)
        writer.writerow(row)
    return stream.getvalue()


def launch_overhead_warning(
    median_ns: int, *, threshold_ns: int = 50_000_000
) -> Optional[str]:
    """Warn when process startup may be a large part of the measured duration."""
    if median_ns < threshold_ns:
        return "Process launch overhead may dominate this measurement (median < 50 ms). Use a larger input."
    return None


def comparability_warnings(records: Sequence[BenchmarkRecord]) -> list[str]:
    """Return unique, plain-language warnings about unlike benchmark conditions."""
    if not records:
        return []
    warnings: list[str] = []
    if len({record.flags for record in records}) > 1:
        warnings.append("Builds use different compiler flags.")
    if any(
        flag.casefold() in {"-o0", "/od"}
        for record in records
        for flag in record.flags.split()
    ):
        warnings.append("A debug build was measured; compare optimised builds.")
    if len({record.input_hash for record in records}) > 1:
        warnings.append("Implementations were not run on the same input.")
    if len({record.language.casefold() for record in records}) > 1:
        warnings.append("Languages differ; interpreter start-up cost is included.")
    if any(record.repetitions < 5 for record in records):
        warnings.append("Few repetitions; treat results as rough.")
    if any(record.correctness == Correctness.FAILED for record in records):
        warnings.append("An implementation failed the correctness check and was not timed.")
    return warnings


def caption(records: Sequence[BenchmarkRecord]) -> str:
    """Describe what the timing does and does not claim."""
    text = "Measured on this machine. Runtime is not time complexity."
    sizes = {record.input_size for record in records}
    if len(sizes) == 1:
        size = next(iter(sizes))
        if size is not None:
            text += f" Input size n = {size}."
    return text
