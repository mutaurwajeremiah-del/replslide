from __future__ import annotations

import threading
from pathlib import Path

import pytest

from application.checkpoint_service import CheckpointService
from application.execution_service import ProcessHandlers
from application.presentation_service import PresentationService
from application.workspace_controller import (
    WorkspaceController,
    WorkspacePaths,
    write_minimal_pptx,
)
from contracts.commands import BenchmarkSpec
from contracts.enums import BackendMode, BlankKind, Correctness, InputPolicy, SessionState
from contracts.errors import ValidationError
from contracts.testing import FakeClock, FakeScheduler, RecordingPublisher
from domain.presentation_state import NavOutcome
from infrastructure.execution.process_runner import SubprocessProcessPort
from infrastructure.execution.run_plan import InterpreterInfo, build_python_plan
from infrastructure.execution.toolchain import ToolchainDetector
from infrastructure.persistence.journal import RecoveryJournal
from infrastructure.powerpoint.fake_backend import (
    FakeDeck,
    FakePresentationBackend,
    FakeSlide,
)
from infrastructure.powerpoint.static_backend import (
    StdlibOutlineBackend,
    extract_pptx_slides_stdlib,
    is_cfb_encrypted_pptx,
)


def test_stdlib_ooxml_pptx_writer_and_reader_and_cfb_detection(tmp_path: Path) -> None:
    deck = tmp_path / "lecture.pptx"
    write_minimal_pptx(
        deck,
        deck_title="Pointers & Arrays",
        slides=[
            ("Slide One", ("First point", "Second point"), "Speaker note 1"),
            ("Slide Two", ("Memory layout",), "Speaker note 2"),
        ],
    )
    info, summaries = extract_pptx_slides_stdlib(deck)
    assert info.slide_count == 2
    assert info.title == "Pointers & Arrays"
    assert summaries[0].title == "Slide One"
    assert any("First point" in b for b in summaries[0].bullets)
    assert summaries[0].notes == "Speaker note 1"

    backend = StdlibOutlineBackend()
    b_info = backend.open_deck(deck)
    assert b_info.slide_count == 2
    assert backend.speaker_notes(2) == "Speaker note 2"
    backend.start_show(from_slide=1, windowed=False)
    backend.next()
    assert backend.read_state().slide == 2

    # CFB encrypted header check
    enc = tmp_path / "encrypted.pptx"
    enc.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64)
    assert is_cfb_encrypted_pptx(enc) is True
    with pytest.raises(ValidationError) as exc_info:
        extract_pptx_slides_stdlib(enc)
    assert exc_info.value.info.code == "DECK_ENCRYPTED"


def test_presentation_service_lifecycle_navigation_and_slide_change_callback(tmp_path: Path) -> None:
    clock = FakeClock()
    scheduler = FakeScheduler(clock)
    pub = RecordingPublisher()
    deck = tmp_path / "slides.pptx"
    write_minimal_pptx(deck, [("S1", (), "N1"), ("S2", (), "N2")])

    fake = FakePresentationBackend(
        deck=FakeDeck(
            slides=(
                FakeSlide(clicks=2, notes="N1"),
                FakeSlide(clicks=0, notes="N2"),
            )
        )
    )
    changed_slides: list[int] = []
    svc = PresentationService(
        backend=fake,
        clock=clock,
        scheduler=scheduler,
        publisher=pub,
        on_slide_changed=changed_slides.append,
    )

    vs_ready = svc.open_deck(deck, cache_dir=tmp_path / "cache")
    assert vs_ready.session_state is SessionState.READY
    assert vs_ready.slide_count == 2

    vs_run = svc.start_show(from_current=False, windowed=True)
    assert vs_run.session_state is SessionState.RUNNING
    assert vs_run.slide_index == 1 and vs_run.step_index == 0

    assert svc.next_step() is NavOutcome.BUILD_ADVANCED
    assert svc.view_state().step_index == 1
    assert svc.next_step() is NavOutcome.BUILD_ADVANCED
    assert svc.next_step() is NavOutcome.SLIDE_ADVANCED
    assert svc.view_state().slide_index == 2
    assert changed_slides == [2]

    svc.set_blank(BlankKind.BLACK)
    assert svc.view_state().blank is BlankKind.BLACK
    svc.set_blank(BlankKind.BLACK)
    assert svc.view_state().blank is BlankKind.NONE

    vs_ended = svc.end_show()
    assert vs_ended.session_state is SessionState.READY
    svc.shutdown()


def test_checkpoint_service_snapshots_journal_before_restore(tmp_path: Path) -> None:
    clock = FakeClock()
    journal = RecoveryJournal(tmp_path / ".pw" / "journal", project_id="p1", clock=clock)
    svc = CheckpointService(clock)

    cp = svc.create(
        tmp_path,
        rel_path="src/main.c",
        label="Starter skeleton",
        content="int main(void) { return 0; }\n",
    )
    assert len(svc.list_checkpoints(tmp_path)) == 1

    entry, restored = svc.restore(
        tmp_path,
        cp.id,
        current_content="int main(void) { /* live edits */ return 42; }\n",
        journal=journal,
    )
    assert entry.label == "Starter skeleton"
    assert "return 0;" in restored
    # Live edits must have been journaled prior to restore!
    pending = journal.pending(lambda _rel: "different-disk-sha")
    assert len(pending) == 1
    assert "live edits" in journal.read_snapshot(pending[0].entry)


def test_checkpoint_service_skips_malformed_index_entries(tmp_path: Path) -> None:
    import json

    clock = FakeClock()
    svc = CheckpointService(clock)
    cp_dir = tmp_path / ".pw" / "checkpoints"
    cp_dir.mkdir(parents=True)
    (cp_dir / "index.json").write_text(
        json.dumps(
            [
                {"id": "bad1", "rel_path": "src/a.c", "label": "bad str", "line_count": "not-a-number"},
                {"id": "bad2", "rel_path": "src/a.c", "label": "bad none", "line_count": None},
                {"id": "bad3", "rel_path": "src/a.c", "label": "bad bool", "line_count": True},
                {"id": 123, "rel_path": "src/a.c", "label": "bad id"},
                {"id": "neg1", "rel_path": "src/a.c", "label": "negative", "line_count": -7},
                {"id": "ok1", "rel_path": "src/a.c", "label": "valid", "line_count": 12},
            ]
        ),
        encoding="utf-8",
    )

    entries = svc.list_checkpoints(tmp_path)
    assert [e.id for e in entries] == ["ok1", "neg1"]
    assert entries[0].line_count == 12
    assert entries[1].line_count == 0


def test_subprocess_process_port_runs_external_python_cleanly(tmp_path: Path) -> None:
    detector = ToolchainDetector()
    interpreters = detector.detect_python()
    assert interpreters, "Expected at least one external Python interpreter on test machine"
    interp: InterpreterInfo = interpreters[0]

    script = tmp_path / "echo_test.py"
    script.write_text(
        'import sys\nline = sys.stdin.readline().strip()\nprint(f"GOT:{line}")\n',
        encoding="utf-8",
    )
    plan = build_python_plan(interp, script, cwd=tmp_path, stdin_policy=InputPolicy.INTERACTIVE)

    done = threading.Event()
    out_chunks: list[bytes] = []
    exit_codes: list[int] = []

    port = SubprocessProcessPort()
    handle = port.start(
        plan,
        ProcessHandlers(
            on_started=lambda _pid: None,
            on_stdout=out_chunks.append,
            on_stderr=lambda _b: None,
            on_exit=lambda rc, _cr: (exit_codes.append(rc), done.set()),
            on_error=lambda _err: done.set(),
        ),
    )
    handle.write_stdin(b"classroom\n")
    handle.close_stdin()
    assert done.wait(timeout=10.0)
    assert exit_codes == [0]
    assert b"GOT:classroom" in b"".join(out_chunks)


def test_workspace_controller_sample_project_and_benchmark(tmp_path: Path) -> None:
    clock = FakeClock()
    scheduler = FakeScheduler(clock)
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg",
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        log_dir=tmp_path / "logs",
    )
    legacy_sample_main = (
        paths.data_dir / "samples" / "Sorting_Algorithms_Lesson" / "src" / "main.c"
    )
    legacy_sample_main.parent.mkdir(parents=True)
    legacy_sample_content = "// Existing sample work must remain untouched.\n"
    legacy_sample_main.write_text(legacy_sample_content, encoding="utf-8")
    fake_backend = FakePresentationBackend(
        deck=FakeDeck(
            slides=(
                FakeSlide(clicks=1, notes="N1"),
                FakeSlide(clicks=0, notes="N2"),
                FakeSlide(clicks=0, notes="N3"),
                FakeSlide(clicks=0, notes="N4"),
            )
        )
    )
    ctrl = WorkspaceController(
        clock=clock,
        scheduler=scheduler,
        paths=paths,
        backend_override=fake_backend,
    )
    ctrl.probe_environment(run_com_probe=False)
    res = ctrl.create_or_open_sample_project(tmp_path / "samples")
    assert res.view.name == "Sorting_Algorithms_Lesson"
    assert ctrl.tabs.active == "src/main.c"
    assert ctrl.tabs.order == ["src/main.c", "src/sort_demo.py"]
    assert len(ctrl.references.all()) == 1

    # Reference comparison should notice difference between starter bubble_sort and reference swapped flag
    probs = ctrl.diagnostics.view_state()
    assert len(probs.items) >= 1

    # Run synchronous benchmark over the sample C and Python implementations!
    impls = ctrl.runnable_project_files()
    assert len(impls) >= 2
    records = ctrl.benchmarks.run(
        BenchmarkSpec(
            implementations=tuple(i.path for i in impls),
            repetitions=2,
            warmups=1,
            timeout_s=15.0,
        ),
        impls,
        b"",
    )
    assert len(records) == 2
    assert all(r.correctness is Correctness.PASSED for r in records)

    # The default sample path is versioned so upgrades preserve old sample edits.
    ctrl.create_or_open_sample_project()
    expected_root = paths.data_dir / "samples" / "v3" / "Sorting_Algorithms_Lesson"
    assert ctrl.projects.root == expected_root.resolve()
    assert legacy_sample_main.read_text(encoding="utf-8") == legacy_sample_content
    assert ctrl.tabs.order == ["src/main.c", "src/sort_demo.py"]

    # Diagnostic report builds cleanly
    report_md = ctrl.build_diagnostic_report_markdown()
    assert "## Versions" in report_md and "## Environment" in report_md
    ctrl.shutdown()


def test_live_com_backend_with_generated_fixtures(tmp_path: Path) -> None:
    from infrastructure.execution.environment_probe import detect_powerpoint
    from infrastructure.powerpoint.com_backend import ComPresentationBackend
    from infrastructure.powerpoint.com_worker import hresult_of
    from contracts.errors import ComBackendError

    if not detect_powerpoint().found:
        pytest.skip("PowerPoint is not installed on this machine")

    fixtures_dir = Path("tests/fixtures/pptx")
    fa = fixtures_dir / "F-A_basic_steps.pptx"
    fb = fixtures_dir / "F-B_chained_effects.pptx"
    if not fa.is_file() or not fb.is_file():
        pytest.skip("PPTX fixtures not present")

    clock = FakeClock()
    backend = ComPresentationBackend(clock, mode=BackendMode.COM_LIVE)
    try:
        try:
            info = backend.open_deck(fa)
        except ComBackendError as exc:
            if hresult_of(exc.__cause__) == 0x80070005:
                pytest.skip(
                    "Windows denied PowerPoint COM activation in this session (0x80070005)."
                )
            raise
        assert info.slide_count == 2
        assert backend.speaker_notes(1) == "F-A Slide 1 Notes"
        thumb = backend.thumbnail(1, 320, 180, tmp_path / "fa_s1.png")
        assert thumb.is_file() and thumb.stat().st_size > 0

        show = backend.start_show(from_slide=1, windowed=True)
        assert show.window_handle is not None and show.window_handle > 0
        s0 = backend.read_state()
        assert s0.slide == 1 and s0.click_index == 0 and s0.click_count == 2
        backend.next()
        assert backend.read_state().click_index == 1
        backend.end_show()

        # Verify F-B auto-animation Previous -> msoClickStateBeforeAutomaticAnimations (-1)
        backend.open_deck(fb)
        backend.start_show(from_slide=1, windowed=True)
        backend.previous()
        s_auto = backend.read_state()
        assert s_auto.click_index < 0
        backend.end_show()
    finally:
        backend.shutdown()
