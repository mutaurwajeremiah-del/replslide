from __future__ import annotations

import hashlib
from pathlib import Path

from contracts.testing import FakeClock
from infrastructure.persistence.journal import RecoveryJournal


def _sha(text: str) -> str:
    """Compute hex sha256 of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_snapshot_dedupe(tmp_path: Path) -> None:
    """Taking consecutive snapshots with identical content returns the latest entry and writes no duplicate file."""
    clock = FakeClock()
    j = RecoveryJournal(tmp_path / ".pw" / "journal", "proj-1", clock)

    e1 = j.snapshot("src/main.c", "int main() {}")
    clock.advance(5.0)
    e2 = j.snapshot("src/main.c", "int main() {}")

    assert e1 == e2
    assert len(j.entries("src/main.c")) == 1
    snap_files = list((tmp_path / ".pw" / "journal").glob("*.snap"))
    assert len(snap_files) == 1
    assert j.read_snapshot(e1) == "int main() {}"


def test_prune_by_count_and_by_bytes(tmp_path: Path) -> None:
    """Prune keeps only the newest max_snapshots_per_file and enforces max_total_bytes oldest-first."""
    clock = FakeClock()
    j_count = RecoveryJournal(
        tmp_path / "j_count",
        "proj-1",
        clock,
        max_snapshots_per_file=3,
    )
    for i in range(5):
        clock.advance(1.0)
        j_count.snapshot("src/main.c", f"version {i}")

    entries = j_count.entries("src/main.c")
    assert len(entries) == 3
    assert [j_count.read_snapshot(e) for e in entries] == ["version 2", "version 3", "version 4"]

    # Prune by total bytes across multiple files (each payload is 10 bytes, limit to 25 bytes -> keeps 2 newest)
    j_bytes = RecoveryJournal(
        tmp_path / "j_bytes",
        "proj-1",
        clock,
        max_snapshots_per_file=10,
        max_total_bytes=25,
    )
    j_bytes.snapshot("src/a.c", "0123456789")
    clock.advance(1.0)
    j_bytes.snapshot("src/b.c", "abcdefghij")
    clock.advance(1.0)
    j_bytes.snapshot("src/c.c", "klmnopqrst")

    assert j_bytes.entries("src/a.c") == []
    assert len(j_bytes.entries("src/b.c")) == 1
    assert len(j_bytes.entries("src/c.c")) == 1


def test_pending_cases(tmp_path: Path) -> None:
    """pending() classifies file_missing, journal_newer_than_file, and stale_lock accurately."""
    clock = FakeClock()
    j = RecoveryJournal(tmp_path / "journal", "proj-1", clock)
    j.snapshot("src/missing.c", "missing content")
    j.snapshot("src/newer.c", "draft v2")
    j.snapshot("src/same.c", "saved v1")

    disk_hashes = {
        "src/newer.c": _sha("saved v1"),
        "src/same.c": _sha("saved v1"),
    }

    cands_normal = j.pending(lambda rel: disk_hashes.get(rel), stale_lock=False)
    by_path = {c.rel_path: c.reason for c in cands_normal}
    assert by_path == {
        "src/missing.c": "file_missing",
        "src/newer.c": "journal_newer_than_file",
    }

    cands_stale = j.pending(lambda rel: disk_hashes.get(rel), stale_lock=True)
    by_path_stale = {c.rel_path: c.reason for c in cands_stale}
    assert by_path_stale == {
        "src/missing.c": "file_missing",
        "src/newer.c": "journal_newer_than_file",
        "src/same.c": "stale_lock",
    }


def test_confirm_saved_keeps_newer_drafts(tmp_path: Path) -> None:
    """confirm_saved deletes snapshots only when the latest snapshot hash matches saved_sha256."""
    clock = FakeClock()
    j = RecoveryJournal(tmp_path / "journal", "proj-1", clock)
    e1 = j.snapshot("src/main.c", "v1")
    clock.advance(1.0)
    e2 = j.snapshot("src/main.c", "v2 unsaved draft")

    # Confirming v1 when v2 is already snapshotted keeps everything
    j.confirm_saved("src/main.c", e1.sha256)
    assert len(j.entries("src/main.c")) == 2

    # Confirming v2 deletes all snapshots for src/main.c
    j.confirm_saved("src/main.c", e2.sha256)
    assert j.entries("src/main.c") == []
    assert list((tmp_path / "journal").glob("*.snap")) == []


def test_discard_one_and_all(tmp_path: Path) -> None:
    """discard(rel_path) removes only that file's snapshots; discard(None) clears all."""
    clock = FakeClock()
    j = RecoveryJournal(tmp_path / "journal", "proj-1", clock)
    j.snapshot("src/a.c", "code a")
    j.snapshot("src/b.c", "code b")

    j.discard("src/a.c")
    assert j.entries("src/a.c") == []
    assert len(j.entries("src/b.c")) == 1

    j.discard()
    assert j.entries("src/b.c") == []
    assert list((tmp_path / "journal").glob("*.snap")) == []


def test_corrupt_index_recovery_and_unsafe_rel_path_characters(tmp_path: Path) -> None:
    """If index.json is corrupted, RecoveryJournal rebuilds entries from .snap files including paths with slashes and special chars."""
    clock = FakeClock()
    j_dir = tmp_path / "journal"
    j = RecoveryJournal(j_dir, "proj-1", clock)

    tricky_path = "notes/Week 1: Intro & Setup/slides?1.md"
    j.snapshot(tricky_path, "# Slide 1")
    clock.advance(2.0)
    j.snapshot(tricky_path, "# Slide 1 updated")

    # Corrupt index.json
    (j_dir / "index.json").write_text("{{{bad json", encoding="utf-8")

    j_recovered = RecoveryJournal(j_dir, "proj-1", clock)
    recovered_entries = j_recovered.entries(tricky_path)
    assert len(recovered_entries) == 2
    assert j_recovered.read_snapshot(recovered_entries[-1]) == "# Slide 1 updated"


def test_pending_distinguishes_newer_disk_from_newer_snapshot(tmp_path: Path) -> None:
    """pending() reports file_newer_than_snapshot when disk mtime is newer than the snapshot."""
    clock = FakeClock()
    j = RecoveryJournal(tmp_path / "journal", "proj-1", clock)
    e_older = j.snapshot("src/disk_newer.py", "v1 snapshot")
    e_newer = j.snapshot("src/snap_newer.py", "v2 snapshot")

    snap_disk_newer_mtime = (tmp_path / "journal" / e_older.snapshot_file).stat().st_mtime
    snap_snap_newer_mtime = (tmp_path / "journal" / e_newer.snapshot_file).stat().st_mtime

    disk_hashes = {
        "src/disk_newer.py": _sha("v2 autosaved on disk"),
        "src/snap_newer.py": _sha("v1 older on disk"),
    }
    disk_mtimes = {
        "src/disk_newer.py": snap_disk_newer_mtime + 25.0,
        "src/snap_newer.py": snap_snap_newer_mtime - 25.0,
    }

    cands = j.pending(
        lambda rel: disk_hashes.get(rel),
        read_current_mtime=lambda rel: disk_mtimes.get(rel),
    )
    by_path = {c.rel_path: c.reason for c in cands}
    assert by_path == {
        "src/disk_newer.py": "file_newer_than_snapshot",
        "src/snap_newer.py": "journal_newer_than_file",
    }
