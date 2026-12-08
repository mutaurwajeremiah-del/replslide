from __future__ import annotations

import random
from collections import defaultdict, deque
from datetime import datetime, timezone

from application.benchmark_service import (
    BenchmarkService,
    ImplementationSpec,
    PreparedImpl,
    RunOutcome,
)
from contracts.commands import BenchmarkSpec
from contracts.enums import Correctness
from contracts.errors import ProcessExecutionError
from contracts.testing import FakeClock, RecordingPublisher
from contracts.view_states import BenchmarkViewState


class FakeRunner:
    def __init__(self, outcomes: dict[str, list[RunOutcome]] | None = None) -> None:
        self.outcomes = {key: deque(values) for key, values in (outcomes or {}).items()}
        self.prepared: list[str] = []
        self.calls: list[str] = []
        self.build_failures: set[str] = set()

    def prepare(self, impl: ImplementationSpec) -> PreparedImpl:
        if impl.id in self.build_failures:
            raise ProcessExecutionError("BUILD_FAILED", f"Could not build {impl.id}.")
        self.prepared.append(impl.id)
        return PreparedImpl(impl, "fakecc", "1.0", "-O2", impl.id)

    def run_once(self, prepared: PreparedImpl, input_bytes: bytes, *, timeout_s: float) -> RunOutcome:
        key = str(prepared.handle)
        self.calls.append(key)
        queue = self.outcomes.get(key)
        if queue:
            return queue.popleft()
        return RunOutcome(0, b"ok\n", 1_000_000)


def impls(*ids: str) -> list[ImplementationSpec]:
    return [ImplementationSpec(name, f"{name}.c", "c") for name in ids]


def service(runner: FakeRunner, publisher: RecordingPublisher | None = None, *, seed: int = 7, cancel=lambda: False) -> tuple[BenchmarkService, RecordingPublisher]:
    recorder = publisher or RecordingPublisher()
    return (
        BenchmarkService(
            runner,
            rng=random.Random(seed),
            clock=FakeClock(start_utc=datetime(2026, 12, 5, tzinfo=timezone.utc)),
            publisher=recorder,
            cancel=cancel,
        ),
        recorder,
    )


def outcome(stdout: bytes = b"ok\n", *, elapsed: int = 1_000_000, status: int = 0, timeout: bool = False) -> RunOutcome:
    return RunOutcome(status, stdout, elapsed, timeout)


def test_all_passes_with_seeded_rounds_and_progress_to_one() -> None:
    runner = FakeRunner()
    svc, publisher = service(runner, seed=12)
    records = svc.run(
        BenchmarkSpec(("a.c", "b.c"), repetitions=4, warmups=1, seed=12),
        impls("a", "b"),
        b"input",
        expected_output=b"ok",
    )
    assert [record.correctness for record in records] == [Correctness.PASSED, Correctness.PASSED]
    assert all(record.raw_ns == (1_000_000,) * 4 for record in records)
    # Two correctness checks and two warm-ups precede four shuffled pairs.
    rounds = [runner.calls[index : index + 2] for index in range(4, 12, 2)]
    assert all(sorted(round_order) == ["a", "b"] for round_order in rounds)
    assert svc.view_state().progress == 1.0
    states = publisher.of_type(BenchmarkViewState)
    progress = [state.progress for state in states if state.progress is not None]
    assert progress == sorted(progress)
    assert progress[-1] == 1.0
    assert states[-1].running is False


def test_shuffled_order_repeats_for_the_same_seed() -> None:
    orders: list[list[str]] = []
    for _ in range(2):
        runner = FakeRunner()
        svc, _ = service(runner, seed=43)
        svc.run(
            BenchmarkSpec(("a", "b", "c"), repetitions=5, warmups=0),
            impls("a", "b", "c"),
            b"x",
            expected_output=b"ok",
        )
        orders.append(runner.calls[3:])
    assert orders[0] == orders[1]
    assert all(sorted(orders[0][index : index + 3]) == ["a", "b", "c"] for index in range(0, 15, 3))


def test_wrong_output_is_failed_and_never_timed() -> None:
    runner = FakeRunner({"wrong": [outcome(b"incorrect")]})
    svc, _ = service(runner)
    records = svc.run(
        BenchmarkSpec(("wrong.c",), repetitions=3, warmups=0),
        impls("wrong"),
        b"input",
        expected_output=b"expected",
    )
    record = records[0]
    assert record.correctness == Correctness.FAILED
    assert record.raw_ns == ()
    assert record.median_ns is None
    assert "did not match" in record.notes
    assert len(runner.calls) == 1


def test_without_expected_output_uses_the_selected_baseline() -> None:
    runner = FakeRunner(
        {
            "reference": [outcome(b"same\r\n  ")],
            "other": [outcome(b"same\n")],
        }
    )
    svc, _ = service(runner)
    records = svc.run(
        BenchmarkSpec(("reference.c", "other.c"), baseline="reference", repetitions=1, warmups=0),
        impls("reference", "other"),
        b"input",
    )
    assert runner.calls[:2] == ["reference", "other"]
    assert all(record.correctness == Correctness.PASSED for record in records)
    assert all(len(record.raw_ns) == 1 for record in records)


def test_build_failure_is_recorded_and_other_implementations_continue() -> None:
    runner = FakeRunner()
    runner.build_failures.add("broken")
    svc, _ = service(runner)
    records = svc.run(
        BenchmarkSpec(("broken.c", "good.c"), repetitions=2, warmups=0),
        impls("broken", "good"),
        b"input",
        expected_output=b"ok",
    )
    broken, good = records
    assert broken.correctness == Correctness.FAILED
    assert broken.raw_ns == () and broken.median_ns is None
    assert "Build failed: Could not build broken." in broken.notes
    assert good.correctness == Correctness.PASSED and len(good.raw_ns) == 2


def test_timeout_trials_are_not_summarised() -> None:
    runner = FakeRunner({"a": [outcome(), outcome(timeout=True), outcome(elapsed=3_000_000)]})
    svc, _ = service(runner)
    record = svc.run(
        BenchmarkSpec(("a.c",), repetitions=2, warmups=0),
        impls("a"),
        b"input",
        expected_output=b"ok",
    )[0]
    assert record.raw_ns == (3_000_000,)
    assert record.median_ns == 3_000_000
    assert "trial 1: timed out" in record.notes


def test_cancellation_returns_partial_rows_and_marks_them() -> None:
    runner = FakeRunner()
    svc, _ = service(runner, cancel=lambda: len(runner.calls) >= 3)
    records = svc.run(
        BenchmarkSpec(("a.c", "b.c"), repetitions=5, warmups=0),
        impls("a", "b"),
        b"input",
        expected_output=b"ok",
    )
    assert sum(len(record.raw_ns) for record in records) == 1
    assert all("Cancelled after 1 of 10 repetitions." in record.notes for record in records)
    assert svc.view_state().progress == 0.1
    assert svc.view_state().running is False


def test_no_successful_samples_never_fabricates_statistics() -> None:
    runner = FakeRunner({"a": [outcome(), outcome(timeout=True), outcome(status=2)]})
    svc, _ = service(runner)
    record = svc.run(
        BenchmarkSpec(("a.c",), repetitions=2, warmups=0),
        impls("a"),
        b"input",
        expected_output=b"ok",
    )[0]
    assert record.raw_ns == ()
    assert record.median_ns is record.min_ns is record.max_ns is record.iqr_ns is None
    assert "No successful timing samples." in record.notes


def test_trial_killed_by_cancel_is_not_a_sample() -> None:
    """A trial the runner killed because Cancel was pressed (exit -1) is discarded."""
    runner = FakeRunner({"a": [outcome(), outcome(), outcome(status=-1, elapsed=5)]})
    svc, _ = service(runner, cancel=lambda: len(runner.calls) >= 3)
    record = svc.run(
        BenchmarkSpec(("a.c",), repetitions=5, warmups=0),
        impls("a"),
        b"input",
        expected_output=b"ok",
    )[0]
    assert record.raw_ns == (1_000_000,)
    assert not any("exited with code -1" in note for note in record.notes)


def test_duplicate_basenames_match_baseline_by_path() -> None:
    runner = FakeRunner()
    svc, _ = service(runner)
    specs = [ImplementationSpec("main.c", "src/main.c", "c"), ImplementationSpec("alt/main.c", "src/alt/main.c", "c")]
    records = svc.run(
        BenchmarkSpec(("src/main.c", "src/alt/main.c"), repetitions=1, warmups=0, baseline="src/alt/main.c"),
        specs,
        b"input",
        expected_output=b"ok",
    )
    assert len(records) == 2
    assert {r.implementation_id for r in records} == {"main.c", "alt/main.c"}
