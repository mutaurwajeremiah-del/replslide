from __future__ import annotations

import hashlib
import random
import uuid
from dataclasses import dataclass, field
from typing import Callable, Optional, Protocol

from contracts.commands import BenchmarkSpec
from contracts.enums import Correctness
from contracts.errors import AppError
from contracts.ports import Clock, StatePublisher
from contracts.view_states import BenchmarkViewState
from domain.benchmark import (
    BenchmarkRecord,
    caption as benchmark_caption,
    comparability_warnings,
    launch_overhead_warning,
    summarize,
    to_row,
)


@dataclass(frozen=True)
class ImplementationSpec:
    id: str
    path: str
    language: str


@dataclass(frozen=True)
class PreparedImpl:
    impl: ImplementationSpec
    toolchain: str
    version: str
    flags: str
    handle: object


@dataclass(frozen=True)
class RunOutcome:
    exit_status: int
    stdout: bytes
    elapsed_ns: int
    timed_out: bool = False
    peak_memory_bytes: Optional[int] = None  # (additive) peak memory of the run, when measurable
    stderr: bytes = b""  # (additive, v2.0) what the program printed to stderr; first line names a failure


def first_stderr_line(outcome: object) -> str:
    """The first non-blank stderr line of a run, trimmed, or "" (spec 2.7 failure reasons)."""
    raw = getattr(outcome, "stderr", b"") or b""
    text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:200]
    return ""


def _exit_note(prefix: str, outcome: object) -> str:
    code = getattr(outcome, "exit_status", None)
    line = first_stderr_line(outcome)
    return f"{prefix} exited with code {code}" + (f": {line}" if line else "")


class ImplementationRunner(Protocol):
    def prepare(self, impl: ImplementationSpec) -> PreparedImpl:
        """Build once, outside timing; a failed build raises ProcessExecutionError."""
        ...

    def run_once(
        self, prepared: PreparedImpl, input_bytes: bytes, *, timeout_s: float
    ) -> RunOutcome:
        """Run once and report execution time only."""
        ...


@dataclass
class _WorkRecord:
    impl: ImplementationSpec
    prepared: Optional[PreparedImpl]
    correctness: Correctness = Correctness.NOT_CHECKED
    exit_status: Optional[int] = None
    raw_ns: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    peak_memory: Optional[int] = None


class BenchmarkService:
    """Run correctness-gated, shuffled benchmarks through an injected runner."""

    def __init__(
        self,
        runner: ImplementationRunner,
        *,
        rng: random.Random,
        clock: Clock,
        publisher: StatePublisher,
        cancel: Callable[[], bool] = lambda: False,
    ) -> None:
        self._runner = runner
        self._rng = rng
        self._clock = clock
        self._publisher = publisher
        self._cancel = cancel
        self._records: list[BenchmarkRecord] = []
        self._running = False
        self._progress: Optional[float] = None
        self._caption = benchmark_caption(())
        self._warnings: tuple[str, ...] = ()
        self._completed_trials = 0
        self._total_trials = 0
        self._started_mono: Optional[float] = None
        self._timing_started: Optional[float] = None
        self._current_file = ""
        self._input_size: Optional[int] = None

    def _make_records(
        self,
        works: list[_WorkRecord],
        *,
        benchmark_id: str,
        input_hash: str,
        input_size: Optional[int],
        seed: Optional[int],
        warmups: int,
        repetitions: int,
        timestamp: str,
    ) -> list[BenchmarkRecord]:
        records: list[BenchmarkRecord] = []
        for work in works:
            stats = summarize(work.raw_ns) if work.raw_ns else None
            notes = list(work.notes)
            if work.correctness == Correctness.PASSED and not work.raw_ns:
                notes.append("No successful timing samples.")
            records.append(
                BenchmarkRecord(
                    benchmark_id=benchmark_id,
                    implementation_id=work.impl.id,
                    language=work.impl.language,
                    toolchain=work.prepared.toolchain if work.prepared else "",
                    version=work.prepared.version if work.prepared else "",
                    flags=work.prepared.flags if work.prepared else "",
                    input_hash=input_hash,
                    input_size=input_size,
                    seed=seed,
                    warmups=warmups,
                    repetitions=repetitions,
                    raw_ns=tuple(work.raw_ns),
                    median_ns=stats["median_ns"] if stats else None,
                    min_ns=stats["min_ns"] if stats else None,
                    max_ns=stats["max_ns"] if stats else None,
                    iqr_ns=stats["iqr_ns"] if stats else None,
                    correctness=work.correctness,
                    exit_status=work.exit_status,
                    timestamp_utc=timestamp,
                    notes=" ".join(notes),
                    peak_memory_bytes=work.peak_memory,
                    failure=next(
                        (n for n in work.notes if "exited with code" in n or "timed out" in n or "failed" in n.lower()),
                        "",
                    ),
                )
            )
        return records

    def _refresh_state(self) -> None:
        warnings = comparability_warnings(self._records)
        for record in self._records:
            if record.median_ns is not None:
                warning = launch_overhead_warning(record.median_ns)
                if warning is not None and warning not in warnings:
                    warnings.append(warning)
        self._warnings = tuple(warnings)
        self._caption = benchmark_caption(self._records)

    def _publish(self) -> None:
        self._refresh_state()
        self._publisher.publish(self.view_state())

    def records(self) -> list[BenchmarkRecord]:
        """The records of the most recent run (P2-13 exports them as CSV)."""
        return list(self._records)

    def view_state(self) -> BenchmarkViewState:
        """Return the current immutable rows, progress, caption, and warnings."""
        elapsed = eta = None
        if self._running and self._started_mono is not None:
            elapsed = max(0.0, self._clock.monotonic() - self._started_mono)
            if self._timing_started is not None and self._completed_trials and self._total_trials:
                timed = max(0.0, self._clock.monotonic() - self._timing_started)
                left = self._total_trials - self._completed_trials
                eta = timed / self._completed_trials * left
        return BenchmarkViewState(
            rows=tuple(to_row(record) for record in self._records),
            caption=self._caption,
            running=self._running,
            progress=self._progress,
            warnings=self._warnings,
            current_file=self._current_file if self._running else "",
            input_size=self._input_size,
            completed=self._completed_trials,
            total=self._total_trials,
            elapsed_s=elapsed,
            eta_s=eta,
        )

    @staticmethod
    def _normalise_output(stdout: bytes) -> bytes:
        return stdout.replace(b"\r\n", b"\n").rstrip()

    def _cancelled(self) -> bool:
        return bool(self._cancel())

    def run(
        self,
        spec: BenchmarkSpec,
        impls: list[ImplementationSpec],
        input_bytes: bytes,
        *,
        expected_output: Optional[bytes] = None,
    ) -> list[BenchmarkRecord]:
        """Prepare, verify, warm up, then time each implementation in shuffled rounds."""
        if spec.repetitions < 0 or spec.warmups < 0:
            raise ValueError("Benchmark repetitions and warmups must not be negative.")

        benchmark_id = uuid.uuid4().hex
        timestamp = self._clock.utc_now().isoformat()
        input_hash = hashlib.sha256(input_bytes).hexdigest()
        works: list[_WorkRecord] = []
        self._records = []
        self._running = True
        self._progress = 0.0
        self._completed_trials = 0
        self._total_trials = 0
        self._started_mono = self._clock.monotonic()
        self._timing_started = None
        self._current_file = ""
        self._input_size = spec.input_size
        self._caption = benchmark_caption(())
        self._warnings = ()

        # Prepare every implementation first, so one failed build does not hide others.
        for impl in impls:
            try:
                prepared = self._runner.prepare(impl)
                works.append(_WorkRecord(impl=impl, prepared=prepared))
            except AppError as exc:
                works.append(
                    _WorkRecord(
                        impl=impl,
                        prepared=None,
                        correctness=Correctness.FAILED,
                        notes=[f"Build failed: {exc.info.safe_message}"],
                    )
                )

        prepared_works = [work for work in works if work.prepared is not None]
        baseline: Optional[_WorkRecord] = None
        if prepared_works:
            if spec.baseline is not None:
                # The dialog passes the project-relative path; older callers pass the id.
                baseline = next(
                    (
                        work
                        for work in prepared_works
                        if spec.baseline in (work.impl.id, work.impl.path)
                    ),
                    None,
                )
            else:
                baseline = prepared_works[0]
        gate_order = list(prepared_works)
        if baseline is not None:
            gate_order.remove(baseline)
            gate_order.insert(0, baseline)

        expected = self._normalise_output(expected_output) if expected_output is not None else None
        outputs: dict[str, bytes] = {}
        cancelled = False
        for work in gate_order:
            if self._cancelled():
                cancelled = True
                work.notes.append("Cancelled before the correctness check.")
                break
            assert work.prepared is not None
            try:
                outcome = self._runner.run_once(
                    work.prepared,
                    input_bytes,
                    timeout_s=spec.timeout_s,
                )
            except AppError as exc:
                work.correctness = Correctness.FAILED
                work.notes.append(f"Correctness check failed: {exc.info.safe_message}")
                continue
            if self._cancelled():
                # The runner kills a trial in flight when cancel is requested.
                cancelled = True
                work.notes.append("Cancelled during the correctness check.")
                break
            work.exit_status = outcome.exit_status
            if outcome.timed_out:
                work.correctness = Correctness.FAILED
                work.notes.append("Correctness check timed out.")
                continue
            if outcome.exit_status != 0:
                work.correctness = Correctness.FAILED
                work.notes.append(_exit_note("Correctness check", outcome) + ".")
                continue
            normalized = self._normalise_output(outcome.stdout)
            outputs[work.impl.id] = normalized
            if expected is not None:
                matches = normalized == expected
            elif baseline is None:
                matches = False
                work.notes.append("The baseline implementation could not be prepared.")
            elif work is baseline:
                matches = True
            elif baseline.impl.id not in outputs:
                matches = False
                work.notes.append("The baseline output is unavailable.")
            else:
                matches = normalized == outputs[baseline.impl.id]
            if matches:
                work.correctness = Correctness.PASSED
            else:
                work.correctness = Correctness.FAILED
                if not work.notes:
                    work.notes.append("Output did not match the expected result.")

        if cancelled:
            for work in prepared_works:
                if work.correctness == Correctness.NOT_CHECKED:
                    work.notes.append("Correctness check was skipped after cancellation.")

        timed_works = [
            work
            for work in prepared_works
            if work.correctness == Correctness.PASSED
        ]
        self._total_trials = len(timed_works) * spec.repetitions
        self._timing_started = self._clock.monotonic()
        self._progress = 0.0 if self._total_trials else 1.0

        if not cancelled:
            # Warm-ups are deliberately excluded from progress and raw timing samples.
            for work in timed_works:
                assert work.prepared is not None
                for warmup in range(1, spec.warmups + 1):
                    if self._cancelled():
                        cancelled = True
                        break
                    try:
                        outcome = self._runner.run_once(
                            work.prepared,
                            input_bytes,
                            timeout_s=spec.timeout_s,
                        )
                    except AppError as exc:
                        work.notes.append(f"warm-up {warmup} failed: {exc.info.safe_message}")
                        continue
                    if outcome.timed_out:
                        work.notes.append(f"warm-up {warmup} failed: timed out")
                    elif outcome.exit_status != 0:
                        work.notes.append(
                            f"warm-up {warmup} failed: exited with code {outcome.exit_status}"
                        )
                if cancelled:
                    break

        trial_number = 0
        if not cancelled:
            for round_number in range(spec.repetitions):
                round_order = list(timed_works)
                self._rng.shuffle(round_order)
                for work in round_order:
                    if self._cancelled():
                        cancelled = True
                        break
                    trial_number += 1
                    assert work.prepared is not None
                    self._current_file = work.impl.path
                    self._publish()  # the live view names the file running now
                    try:
                        outcome = self._runner.run_once(
                            work.prepared,
                            input_bytes,
                            timeout_s=spec.timeout_s,
                        )
                        if self._cancelled() and outcome.exit_status != 0 and not outcome.timed_out:
                            # A trial killed by Cancel is not a timing sample; one that
                            # finished normally before Cancel was pressed still counts.
                            cancelled = True
                            trial_number -= 1
                            break
                        work.exit_status = outcome.exit_status
                        if outcome.timed_out:
                            work.notes.append(f"trial {trial_number}: timed out")
                        elif outcome.exit_status != 0:
                            work.notes.append(_exit_note(f"trial {trial_number}:", outcome))
                        else:
                            work.raw_ns.append(max(0, int(outcome.elapsed_ns)))
                            peak = getattr(outcome, "peak_memory_bytes", None)
                            if peak:
                                work.peak_memory = max(work.peak_memory or 0, int(peak))
                    except AppError as exc:
                        work.notes.append(f"trial {trial_number}: failed: {exc.info.safe_message}")

                    self._completed_trials += 1
                    if self._total_trials:
                        self._progress = self._completed_trials / self._total_trials
                    self._records = self._make_records(
                        works,
                        benchmark_id=benchmark_id,
                        input_hash=input_hash,
                        input_size=spec.input_size,
                        seed=spec.seed,
                        warmups=spec.warmups,
                        repetitions=spec.repetitions,
                        timestamp=timestamp,
                    )
                    self._publish()
                if cancelled:
                    break

        if cancelled:
            note = f"Cancelled after {self._completed_trials} of {self._total_trials} repetitions."
            for work in works:
                if note not in work.notes:
                    work.notes.append(note)
        elif self._total_trials == 0:
            self._progress = 1.0

        self._records = self._make_records(
            works,
            benchmark_id=benchmark_id,
            input_hash=input_hash,
            input_size=spec.input_size,
            seed=spec.seed,
            warmups=spec.warmups,
            repetitions=spec.repetitions,
            timestamp=timestamp,
        )
        self._running = False
        self._publish()
        return list(self._records)
