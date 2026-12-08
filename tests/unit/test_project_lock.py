from __future__ import annotations

from pathlib import Path
import pytest

from contracts.errors import InternalError
from contracts.testing import FakeClock
from infrastructure.persistence.project_lock import LockResult, ProjectLock


def test_acquire_and_release(tmp_path: Path) -> None:
    """First acquire creates .pw/lock and release removes it."""
    clock = FakeClock()
    lock = ProjectLock(tmp_path, "proj-1", clock, pid=1001, pid_alive=lambda _: True)
    assert lock.acquire() == LockResult.ACQUIRED

    info = lock.read()
    assert info is not None
    assert info.pid == 1001
    assert info.project_id == "proj-1"

    lock.release()
    assert lock.read() is None
    assert not (tmp_path / ".pw" / "lock").exists()


def test_second_acquire_by_another_pid_held_by_live_and_untouched(tmp_path: Path) -> None:
    """When held by a live PID, another acquire returns HELD_BY_LIVE and leaves the file untouched."""
    clock = FakeClock()
    lock1 = ProjectLock(tmp_path, "proj-1", clock, pid=1001, pid_alive=lambda p: p == 1001)
    assert lock1.acquire() == LockResult.ACQUIRED
    original_bytes = (tmp_path / ".pw" / "lock").read_bytes()

    lock2 = ProjectLock(tmp_path, "proj-1", clock, pid=2002, pid_alive=lambda p: p == 1001)
    assert lock2.acquire() == LockResult.HELD_BY_LIVE
    assert (tmp_path / ".pw" / "lock").read_bytes() == original_bytes

    with pytest.raises(InternalError) as exc_info:
        lock2.take_over()
    assert exc_info.value.info.code == "LOCK_STATE"


def test_dead_pid_returns_stale_then_take_over(tmp_path: Path) -> None:
    """A lock naming a dead PID returns STALE without deleting the lock, and take_over replaces it atomically."""
    clock = FakeClock()
    dead_lock = ProjectLock(tmp_path, "proj-1", clock, pid=9999, pid_alive=lambda _: False)
    assert dead_lock.acquire() == LockResult.ACQUIRED

    new_lock = ProjectLock(tmp_path, "proj-1", clock, pid=2020, pid_alive=lambda p: p == 2020)
    assert new_lock.acquire() == LockResult.STALE
    # Still holds old PID before take_over
    info_before = new_lock.read()
    assert info_before is not None and info_before.pid == 9999

    new_lock.take_over()
    info_after = new_lock.read()
    assert info_after is not None and info_after.pid == 2020


def test_garbage_lock_returns_stale(tmp_path: Path) -> None:
    """Unreadable or corrupt JSON in .pw/lock is classified as STALE and can be taken over."""
    lock_file = tmp_path / ".pw" / "lock"
    lock_file.parent.mkdir(parents=True)
    lock_file.write_text("not-valid-json{{{", encoding="utf-8")

    clock = FakeClock()
    lock = ProjectLock(tmp_path, "proj-1", clock, pid=3030, pid_alive=lambda _: True)
    assert lock.acquire() == LockResult.STALE
    lock.take_over()
    info = lock.read()
    assert info is not None and info.pid == 3030


def test_release_does_not_remove_someone_elses_lock(tmp_path: Path) -> None:
    """release() is a no-op if the lock file currently names a different PID."""
    clock = FakeClock()
    owner = ProjectLock(tmp_path, "proj-1", clock, pid=1111, pid_alive=lambda _: True)
    assert owner.acquire() == LockResult.ACQUIRED

    other = ProjectLock(tmp_path, "proj-1", clock, pid=2222, pid_alive=lambda _: True)
    other.release()

    info = owner.read()
    assert info is not None and info.pid == 1111


def test_context_manager(tmp_path: Path) -> None:
    """Using ProjectLock as a context manager acquires on enter and releases on exit."""
    clock = FakeClock()
    with ProjectLock(tmp_path, "proj-1", clock, pid=4444, pid_alive=lambda _: True) as lock:
        info = lock.read()
        assert info is not None and info.pid == 4444
    assert not (tmp_path / ".pw" / "lock").exists()
