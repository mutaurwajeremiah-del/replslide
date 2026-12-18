"""v2.4.1 hard-press fixes (hunter A, HP2-001 / HP2-002 / HP2-004).

HP2-001: two deletes of the same name in one second both survive in the project trash.
HP2-002: ending a Pause & Predict round never raises on a damaged or read-only results file,
         keeps the earlier rounds byte for byte, and writes the unsaved round next time.
HP2-004: very deeply nested JSON (RecursionError, not ValueError) is bad input everywhere a
         user file or a phone body is read, never a crash.
"""
from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

import pytest

from application.recycle_bin import PROJECT_TRASH, RecycleBin

DEEP = "[" * 20_000


# -- HP2-001 ---------------------------------------------------------------------------

def test_two_deletes_of_the_same_name_in_one_second_both_survive(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "a.txt").write_text("first version", encoding="utf-8")
    rb = RecycleBin(os_trash=lambda _p: None, now=lambda: "20260101-000000")  # Windows refuses

    item1 = rb.move(root, "a.txt")
    (root / "a.txt").write_text("second version", encoding="utf-8")
    item2 = rb.move(root, "a.txt")

    kept = sorted(p.read_text(encoding="utf-8") for p in (root / PROJECT_TRASH).rglob("*") if p.is_file())
    assert kept == ["first version", "second version"]
    assert item1.where != item2.where
    assert rb.undo(item1).read_text(encoding="utf-8") == "first version"


def test_a_recycle_bin_that_took_the_file_then_raised_is_still_the_recycle_bin(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "a.txt").write_text("text", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    def took_it_then_raised(p: Path):
        shutil.move(str(p), str(bin_dir / p.name))
        raise TypeError("cannot unpack non-iterable bool object")

    item = RecycleBin(took_it_then_raised).move(root, "a.txt")
    assert item.in_os_bin and not (root / "a.txt").exists()
    assert not (root / PROJECT_TRASH).exists()
    assert RecycleBin(took_it_then_raised).undo(item).read_text(encoding="utf-8") == "text"


# -- HP2-002 ---------------------------------------------------------------------------

def _predict(tmp_path: Path):
    from application.pause_predict import PredictService

    class _Polls:
        poll = None

        def end(self):
            pass

    class _Share:
        active = False  # Classroom Share off: hands only

        def view_state(self):
            from application.classroom_share import ShareViewState
            return ShareViewState()

    path = tmp_path / ".pw" / "predict_results.jsonl"
    svc = PredictService(_Polls(), _Share(), lambda _e: None, lambda: path, now_iso=lambda: "2026-12-18T10:00+02:00")
    return svc, path


def _round(svc, hands=(2, 1)) -> None:
    svc.start("What does this print?", ("1", "2"))
    svc.set_hands(list(hands))


def test_ending_a_round_over_a_damaged_results_file_keeps_its_bytes(tmp_path: Path) -> None:
    svc, path = _predict(tmp_path)
    path.parent.mkdir(parents=True)
    damaged = b"\xff\xfe\x00not utf-8\x80"
    path.write_bytes(damaged)
    _round(svc)
    assert svc.end() == path
    data = path.read_bytes()
    assert data.startswith(damaged + b"\n") and data.endswith(b"\n") and b'"vote1": [2, 1]' in data
    assert svc.last_save_error == ""


def test_ending_a_round_over_a_read_only_results_file_says_so_and_saves_it_later(tmp_path: Path) -> None:
    svc, path = _predict(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text('{"earlier": "round"}\n', encoding="utf-8")
    os.chmod(path, stat.S_IREAD)
    try:
        _round(svc, (2, 1))
        assert svc.end() is None  # no raise
        assert svc.last_save_error
        assert path.read_text(encoding="utf-8") == '{"earlier": "round"}\n'
        assert not svc.view_state().active
    finally:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    _round(svc, (0, 3))
    assert svc.end() == path and svc.last_save_error == ""
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == '{"earlier": "round"}'
    assert '"vote1": [2, 1]' in lines[1] and '"vote1": [0, 3]' in lines[2]


# -- HP2-004 ---------------------------------------------------------------------------

def test_deep_settings_file_is_quarantined_not_a_crash(tmp_path: Path) -> None:
    from core.settings import SettingsStore

    path = tmp_path / "settings.json"
    path.write_text(DEEP, encoding="utf-8")
    warnings = SettingsStore(path).load()
    assert warnings and "unreadable" in warnings[0]


def test_deep_recents_file_gives_no_recents(tmp_path: Path) -> None:
    from contracts.testing import FakeClock
    from core.recents import RecentProjects

    path = tmp_path / "recents.json"
    path.write_text(DEEP, encoding="utf-8")
    r = RecentProjects(path, FakeClock(), exists=lambda _: True)
    r.load()
    assert r.entries() == []


def test_deep_scenes_file_gives_the_built_ins(tmp_path: Path) -> None:
    from application.teaching_scenes import BUILT_IN_SCENES, load_scenes

    path = tmp_path / "scenes.json"
    path.write_text(DEEP, encoding="utf-8")
    assert load_scenes(path) == BUILT_IN_SCENES


def test_deep_questions_file_gives_no_questions(tmp_path: Path) -> None:
    from domain.predict import load_questions

    path = tmp_path / "conceptest_poll.json"
    path.write_text(DEEP, encoding="utf-8")
    assert load_questions(path) == ()


def test_deep_checkpoint_index_gives_no_checkpoints(tmp_path: Path) -> None:
    from application.checkpoint_service import CheckpointService
    from contracts.testing import FakeClock

    svc = CheckpointService(FakeClock())
    idx = svc._index_path(tmp_path)
    idx.parent.mkdir(parents=True)
    idx.write_text(DEEP, encoding="utf-8")
    assert svc._load_entries(tmp_path) == []


def test_deep_lock_file_reads_as_no_lock(tmp_path: Path) -> None:
    from contracts.testing import FakeClock
    from infrastructure.persistence.project_lock import ProjectLock

    lock = ProjectLock(tmp_path, "proj-1", FakeClock(), pid=1001, pid_alive=lambda _: True)
    (tmp_path / ".pw").mkdir()
    (tmp_path / ".pw" / "lock").write_text(DEEP, encoding="utf-8")
    assert lock.read() is None


def test_deep_manifest_is_a_corrupt_project_not_a_crash() -> None:
    from contracts.errors import FileCorruptionError
    from domain.manifest_schema import parse_manifest

    with pytest.raises(FileCorruptionError):
        parse_manifest(DEEP)


def test_deep_manifest_is_not_a_sample(tmp_path: Path) -> None:
    from application.samples_and_templates import is_sample_project_path
    from infrastructure.persistence.project_repository import JsonProjectRepository

    (tmp_path / JsonProjectRepository.MANIFEST_NAME).write_text(DEEP, encoding="utf-8")
    assert is_sample_project_path(tmp_path) is False
