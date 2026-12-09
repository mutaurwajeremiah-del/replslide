#!/usr/bin/env python3
"""Reproducible benchmark for Math Ink Stage 5 recognition & stroke geometry correction."""
from __future__ import annotations

import json
import statistics
import sys
import time
import tracemalloc
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from application.math_ink_stage5_service import MathInkStage5Pipeline  # noqa: E402
from domain.math_ink import Ink  # noqa: E402
from domain.math_ink_corpus import build_evaluation_corpus  # noqa: E402


def run_benchmark() -> dict:
    corpus = build_evaluation_corpus()
    tracemalloc.start()
    t_cold0 = time.perf_counter()
    pipeline = MathInkStage5Pipeline()
    first_res = pipeline.process(corpus[0].ink, measure_memory=False)
    cold_start_ms = (time.perf_counter() - t_cold0) * 1000.0
    _, cold_peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    warm_latencies: list[float] = []
    by_cat: dict[str, dict[str, int]] = {}
    max_devs: list[float] = []
    mean_devs: list[float] = []
    failures: list[dict] = []

    for sample in corpus:
        res = pipeline.process(sample.ink, measure_memory=False)
        warm_latencies.append(res.latency_ms)
        bucket = by_cat.setdefault(sample.category, {"total": 0, "correct": 0})
        bucket["total"] += 1
        top = res.recognition.candidates[0].latex if res.recognition.candidates else ""
        if sample.expect_abstain:
            ok = res.detail.abstained
        else:
            ok = top == sample.expected_latex
        if ok:
            bucket["correct"] += 1
        else:
            failures.append({"id": sample.id, "expected": sample.expected_latex, "got": top, "abstained": res.detail.abstained})
        if res.geometry.applied:
            max_devs.append(res.geometry.max_deviation)
            mean_devs.append(res.geometry.mean_deviation)

    # Long-stroke throughput test (1,500 points)
    long_ink = Ink.from_points([[(float(i), 50.0 + 10.0 * (i % 5)) for i in range(1500)]])
    long_res = pipeline.process(long_ink, measure_memory=True)

    sorted_lat = sorted(warm_latencies)
    p95_idx = min(len(sorted_lat) - 1, int(round(0.95 * (len(sorted_lat) - 1))))
    total = sum(v["total"] for v in by_cat.values())
    correct = sum(v["correct"] for v in by_cat.values())

    stage5_size_bytes = (_ROOT / "domain" / "math_ink_stage5.py").stat().st_size
    return {
        "model_name": pipeline.recogniser.name,
        "model_footprint_bytes": stage5_size_bytes,
        "cold_start_ms": round(cold_start_ms, 3),
        "cold_peak_kb": round(cold_peak_bytes / 1024.0, 2),
        "warm_median_ms": round(statistics.median(warm_latencies), 3),
        "warm_p95_ms": round(sorted_lat[p95_idx], 3),
        "long_sequence_1500pts_ms": long_res.latency_ms,
        "long_sequence_peak_kb": long_res.peak_memory_kb,
        "corpus_total": total,
        "corpus_correct": correct,
        "corpus_accuracy": round(correct / max(1, total), 4),
        "by_category": by_cat,
        "geometry_max_deviation_ceiling": round(max(max_devs), 6) if max_devs else 0.0,
        "geometry_mean_deviation": round(statistics.mean(mean_devs), 6) if mean_devs else 0.0,
        "failures": failures,
        "first_sample_latency_ms": first_res.latency_ms,
    }


if __name__ == "__main__":
    report = run_benchmark()
    print(json.dumps(report, indent=2))
