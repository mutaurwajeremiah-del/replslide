"""Lane B (B8) tests: ConsoleView 40ms batching, 50k cap, 1 MB/s burst, and full log link."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtWidgets import QApplication

from contracts.enums import RunState, StreamTag
from contracts.view_states import OutputLine, RunViewState
from ui.widgets.console_view import ConsoleView


def test_console_timer_interval_and_50k_truncation_banner_with_full_log(tmp_path: Path, app) -> None:
    view = ConsoleView()
    view.set_log_dir(tmp_path / "logs")
    log_path = view.start_new_run_log()
    assert view._flush_timer.interval() == 40
    assert view.output.maximumBlockCount() == 50_000
    assert view.truncation_bar.isHidden()

    requested: list[Path] = []
    view.full_log_requested.connect(requested.append)

    lines = tuple(
        OutputLine(i, StreamTag.STDOUT, f"row-{i:06d}")
        for i in range(1, 60_001)
    )
    view.apply_run_state(RunViewState(state=RunState.RUNNING, output_stream=lines))
    view._flush_output()

    assert view.output.document().blockCount() <= 50_000
    assert not view.truncation_bar.isHidden()
    assert "Output truncated: open full log" in view.btn_open_full_log.text()

    disk_lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(disk_lines) == 60_000
    assert disk_lines[0] == "row-000001"
    assert disk_lines[-1] == "row-060000"

    view.btn_open_full_log.click()
    assert requested == [log_path]


def test_console_1mb_burst_keeps_ui_stall_below_200ms(tmp_path: Path, app) -> None:
    view = ConsoleView()
    view.set_log_dir(tmp_path / "logs")
    log_path = view.start_new_run_log()

    # ~1.2 MB of stdout across 12,000 lines fed in rapid batches
    chunk_text = "x" * 100
    seq = 0
    max_tick_ms = 0.0
    for batch_idx in range(12):
        batch = []
        for _ in range(1000):
            seq += 1
            batch.append(OutputLine(seq, StreamTag.STDOUT, chunk_text))
        t0 = time.perf_counter()
        view.apply_run_state(RunViewState(state=RunState.RUNNING, output_stream=tuple(batch)))
        view._on_flush_tick()
        QApplication.processEvents()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        max_tick_ms = max(max_tick_ms, elapsed_ms)

    assert max_tick_ms < 200.0, f"Console UI stall exceeded 200 ms: {max_tick_ms:.1f} ms"
    assert len(log_path.read_text(encoding="utf-8").splitlines()) == 12_000
