from __future__ import annotations

from pathlib import Path

from contracts.testing import FakeClock
from core.recents import RecentProjects


def test_add_dedupe_order_and_persistence(tmp_path: Path) -> None:
    """Adding projects orders newest-first, deduplicates case/slash-insensitively, and persists."""
    clock = FakeClock()
    store_path = tmp_path / "recents.json"
    recents = RecentProjects(store_path, clock, exists=lambda _: True)

    recents.add("C:\\Work\\ProjA", "ProjA")
    clock.advance(10.0)
    recents.add("C:\\Work\\ProjB", "ProjB")
    clock.advance(10.0)
    recents.add("c:/work/proja", "ProjA Renamed")

    items = recents.entries()
    assert [i.name for i in items] == ["ProjA Renamed", "ProjB"]
    assert items[0].last_opened_utc > items[1].last_opened_utc

    reloaded = RecentProjects(store_path, clock, exists=lambda _: True)
    reloaded.load()
    assert [i.name for i in reloaded.entries()] == ["ProjA Renamed", "ProjB"]


def test_truncate_to_max_len(tmp_path: Path) -> None:
    """List is truncated to the current max_len() value on add."""
    clock = FakeClock()
    recents = RecentProjects(tmp_path / "recents.json", clock, max_len=lambda: 2, exists=lambda _: True)

    recents.add("/p/1", "One")
    recents.add("/p/2", "Two")
    recents.add("/p/3", "Three")

    assert [e.name for e in recents.entries()] == ["Three", "Two"]


def test_missing_flag_recomputed_fresh(tmp_path: Path) -> None:
    """entries() recomputes missing on every call using the injected exists predicate."""
    clock = FakeClock()
    present = {"/p/a": True}
    recents = RecentProjects(tmp_path / "recents.json", clock, exists=lambda p: present.get(p, False))

    recents.add("/p/a", "A")
    assert recents.entries()[0].missing is False

    present["/p/a"] = False
    assert recents.entries()[0].missing is True


def test_corrupt_file_tolerated(tmp_path: Path) -> None:
    """load() falls back to an empty list when recents.json is corrupt."""
    clock = FakeClock()
    store_path = tmp_path / "recents.json"
    store_path.write_text("{broken json", encoding="utf-8")

    recents = RecentProjects(store_path, clock)
    recents.load()
    assert recents.entries() == []


def test_remove_does_not_delete_project_files(tmp_path: Path) -> None:
    """remove() edits only the recent list and leaves the project folder intact on disk."""
    clock = FakeClock()
    project_dir = tmp_path / "my_lesson"
    project_dir.mkdir()
    marker = project_dir / "lesson.txt"
    marker.write_text("keep me", encoding="utf-8")

    recents = RecentProjects(tmp_path / "recents.json", clock)
    recents.add(str(project_dir), "My Lesson")
    recents.remove(str(project_dir))

    assert recents.entries() == []
    assert project_dir.is_dir()
    assert marker.read_text(encoding="utf-8") == "keep me"
