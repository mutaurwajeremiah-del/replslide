from __future__ import annotations

from pathlib import Path
from typing import Callable

from application.autosave_service import AutosaveService
from contracts.enums import SaveState
from contracts.errors import PersistenceError
from contracts.testing import FakeClock, FakeScheduler, RecordingPublisher
from contracts.view_states import ProjectViewState
from infrastructure.persistence.journal import RecoveryJournal


class _FakeBufferProvider:
    """In-memory buffer provider fake with optional hook to simulate typing during save."""

    def __init__(self) -> None:
        self.buffers: dict[str, tuple[str, int]] = {}

    def set_buffer(self, rel: str, text: str, rev: int) -> None:
        self.buffers[rel] = (text, rev)

    def get(self, rel_path: str) -> tuple[str, int]:
        return self.buffers.get(rel_path, ("", 0))


class _FakeFileWriter:
    """In-memory file writer fake supporting failure injection and write hooks."""

    def __init__(self) -> None:
        self.written: dict[str, str] = {}
        self.should_fail: bool = False
        self.on_write: Callable[[str, str], None] | None = None

    def write(self, rel_path: str, text: str) -> None:
        if self.on_write is not None:
            self.on_write(rel_path, text)
        if self.should_fail:
            raise PersistenceError("DISK_FULL", f"Could not write {rel_path}.")
        self.written[rel_path] = text


def _make_autosave(
    tmp_path: Path,
    *,
    file_autosave: bool = True,
) -> tuple[
    AutosaveService,
    RecoveryJournal,
    _FakeFileWriter,
    _FakeBufferProvider,
    FakeScheduler,
    FakeClock,
    RecordingPublisher,
]:
    """Create an AutosaveService wired to FakeClock, FakeScheduler, and fake buffer/writer."""
    clock = FakeClock()
    scheduler = FakeScheduler(clock)
    pub = RecordingPublisher()
    journal = RecoveryJournal(tmp_path / "journal", "proj-1", clock)
    writer = _FakeFileWriter()
    provider = _FakeBufferProvider()
    svc = AutosaveService(
        journal=journal,
        writer=writer,
        provider=provider,
        scheduler=scheduler,
        clock=clock,
        publisher=pub,
        project_view=lambda state, count: ProjectViewState(
            name="TestProj",
            path=str(tmp_path),
            save_state=state,
            dirty_count=count,
        ),
        snapshot_debounce_s=1.5,
        file_interval_s=30.0,
        file_autosave=file_autosave,
    )
    return svc, journal, writer, provider, scheduler, clock, pub


def test_debounce_collapses_rapid_changes_to_one_snapshot(tmp_path: Path) -> None:
    """Rapid buffer_changed calls within 1.5s reset the debounce timer and produce a single journal snapshot."""
    svc, journal, _, provider, scheduler, _, _ = _make_autosave(tmp_path, file_autosave=False)

    provider.set_buffer("src/main.c", "v1", 1)
    svc.buffer_changed("src/main.c", 1)
    scheduler.advance(0.5)

    provider.set_buffer("src/main.c", "v2", 2)
    svc.buffer_changed("src/main.c", 2)
    scheduler.advance(0.5)

    provider.set_buffer("src/main.c", "v3", 3)
    svc.buffer_changed("src/main.c", 3)
    assert journal.entries("src/main.c") == []
    assert svc.save_state() == SaveState.UNSAVED

    scheduler.advance(1.5)
    entries = journal.entries("src/main.c")
    assert len(entries) == 1
    assert journal.read_snapshot(entries[0]) == "v3"
    assert svc.save_state() == SaveState.AUTOSAVED
    assert svc.last_autosave_time() is not None
    assert scheduler.pending() == 0


def test_file_autosave_interval_and_no_timers_left_when_clean(tmp_path: Path) -> None:
    """File autosave fires after 30s, writes dirty files, confirms journal, transitions to SAVED, and leaves 0 pending timers."""
    svc, journal, writer, provider, scheduler, _, pub = _make_autosave(
        tmp_path, file_autosave=True
    )

    provider.set_buffer("src/main.c", "int main() { return 0; }", 1)
    svc.buffer_changed("src/main.c", 1)
    assert svc.save_state() == SaveState.UNSAVED

    # After 1.5s: snapshot runs -> AUTOSAVED
    scheduler.advance(1.5)
    assert svc.save_state() == SaveState.AUTOSAVED
    assert len(journal.entries("src/main.c")) == 1

    # Advance remaining 28.5s to reach 30.0s file interval -> SAVED
    scheduler.advance(28.5)
    assert writer.written["src/main.c"] == "int main() { return 0; }"
    assert svc.save_state() == SaveState.SAVED
    assert svc.dirty_paths() == []
    assert journal.entries("src/main.c") == []
    assert scheduler.pending() == 0

    states = [s.save_state for s in pub.of_type(ProjectViewState)]
    assert states == [SaveState.UNSAVED, SaveState.AUTOSAVED, SaveState.SAVED]


def test_save_failure_sticky_until_next_success(tmp_path: Path) -> None:
    """PersistenceError during save sets state to FAILED and keeps dirty flag; a subsequent successful save clears FAILED."""
    svc, _, writer, provider, scheduler, _, _ = _make_autosave(tmp_path, file_autosave=False)

    provider.set_buffer("src/main.c", "code v1", 1)
    svc.buffer_changed("src/main.c", 1)

    writer.should_fail = True
    assert svc.save("src/main.c") is False
    assert svc.save_state() == SaveState.FAILED
    assert svc.is_dirty("src/main.c") is True

    # Even if snapshot runs, FAILED stays sticky
    scheduler.advance(1.5)
    assert svc.save_state() == SaveState.FAILED

    # Subsequent successful save clears FAILED -> SAVED
    writer.should_fail = False
    assert svc.save("src/main.c") is True
    assert svc.save_state() == SaveState.SAVED
    assert svc.is_dirty("src/main.c") is False
    assert scheduler.pending() == 0


def test_typing_during_save_keeps_dirty(tmp_path: Path) -> None:
    """If the buffer revision advances while writer.write is executing, the path remains dirty."""
    svc, _, writer, provider, scheduler, _, _ = _make_autosave(tmp_path, file_autosave=False)

    provider.set_buffer("src/main.c", "initial", 1)
    svc.buffer_changed("src/main.c", 1)

    def simulate_concurrent_typing(rel: str, _text: str) -> None:
        provider.set_buffer(rel, "typed while saving", 2)

    writer.on_write = simulate_concurrent_typing
    assert svc.save("src/main.c") is True
    assert svc.is_dirty("src/main.c") is True
    assert svc.save_state() == SaveState.UNSAVED

    # Saving again without concurrent typing clears dirty
    writer.on_write = None
    assert svc.save("src/main.c") is True
    assert svc.is_dirty("src/main.c") is False
    assert svc.save_state() == SaveState.SAVED
    assert scheduler.pending() == 0


def test_shutdown_decisions(tmp_path: Path) -> None:
    """shutdown_decision handles 'cancel', 'save' (true/false), and 'discard' (clearing dirty while keeping journal)."""
    svc, journal, writer, provider, scheduler, _, _ = _make_autosave(tmp_path)

    provider.set_buffer("src/main.c", "draft", 1)
    svc.buffer_changed("src/main.c", 1)
    svc.flush_snapshots()
    assert len(journal.entries("src/main.c")) == 1

    # cancel -> False, still dirty
    assert svc.shutdown_decision("cancel") is False
    assert svc.is_dirty("src/main.c") is True

    # save when writer fails -> False
    writer.should_fail = True
    assert svc.shutdown_decision("save") is False
    assert svc.save_state() == SaveState.FAILED

    # discard -> True, clears dirty and timers, but KEEPS journal data
    assert svc.shutdown_decision("discard") is True
    assert svc.dirty_paths() == []
    assert svc.save_state() == SaveState.SAVED
    assert len(journal.entries("src/main.c")) == 1
    assert scheduler.pending() == 0

    # save when writer succeeds -> True
    writer.should_fail = False
    provider.set_buffer("src/main.c", "final", 2)
    svc.buffer_changed("src/main.c", 2)
    assert svc.shutdown_decision("save") is True
    assert writer.written["src/main.c"] == "final"
    assert svc.dirty_paths() == []
    assert scheduler.pending() == 0


def test_continuous_typing_then_file_autosave_clears_older_snapshot(tmp_path: Path) -> None:
    """When the 30s file autosave saves newer text than the last debounced snapshot, older snapshots are cleared."""
    svc, journal, writer, provider, scheduler, _, _ = _make_autosave(tmp_path, file_autosave=True)

    provider.set_buffer("src/main.c", "v1: debounced snapshot", 1)
    svc.buffer_changed("src/main.c", 1)
    scheduler.advance(1.5)
    assert len(journal.entries("src/main.c")) == 1

    # Continuous typing resets the 1.5s debounce every 1s until the 30s file timer fires.
    for step in range(2, 31):
        provider.set_buffer("src/main.c", f"v{step}: newer continuous text", step)
        svc.buffer_changed("src/main.c", step)
        scheduler.advance(1.0)

    assert writer.written["src/main.c"] == "v30: newer continuous text"
    assert journal.entries("src/main.c") == []
    assert svc.save_state() == SaveState.SAVED
