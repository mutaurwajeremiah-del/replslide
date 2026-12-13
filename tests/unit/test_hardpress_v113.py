"""Regression tests for the v1.1.3 hard-press findings (HP-* and HPB-*), non-UI parts.

Each test names the finding it guards. They were xfail repros on the hard-press branches;
here they assert the fixed behaviour.
"""
from __future__ import annotations

import json
import os
import stat
from datetime import datetime, timezone
from pathlib import Path

import pytest

from contracts.testing import FakeClock


# --- HPB-001: a huge PID in .pw/lock -------------------------------------------------------


@pytest.mark.parametrize("pid", [2**32, 2**63, 10**30])
def test_hpb001_huge_pid_in_lock_file_is_treated_as_stale(tmp_path: Path, pid: int) -> None:
    from infrastructure.persistence.project_lock import LockResult, ProjectLock, default_pid_alive

    proj = tmp_path / "proj"
    (proj / ".pw").mkdir(parents=True)
    (proj / ".pw" / "lock").write_text(
        json.dumps({"pid": pid, "started_utc": "2026-01-01T00:00:00Z", "project_id": "p1",
                    "hostname": "host"}),
        encoding="utf-8",
    )
    assert default_pid_alive(pid) is False
    assert ProjectLock(proj, "p1", FakeClock()).acquire() == LockResult.STALE


# --- HPB-003: journal rebuild after the clock stepped backwards ------------------------------


def test_hpb003_journal_rebuild_prefers_newer_snapshot_across_clock_jump(tmp_path: Path) -> None:
    from infrastructure.persistence.journal import RecoveryJournal

    jdir = tmp_path / "journal"
    clk = FakeClock(start_monotonic=100.0, start_utc=datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc))
    journal = RecoveryJournal(jdir, "proj-1", clk)
    journal.snapshot("src/main.py", "older_edit")
    clk._utc = datetime(2026, 12, 11, 11, 0, 0, tzinfo=timezone.utc)  # clock jumps back an hour
    journal.snapshot("src/main.py", "newer_edit")

    (jdir / "index.json").write_text("{corrupt", encoding="utf-8")
    rebuilt = RecoveryJournal(jdir, "proj-1", clk)
    latest = rebuilt.latest("src/main.py")
    assert latest is not None
    assert rebuilt.read_snapshot(latest) == "newer_edit"


# --- HP-007: the crash message only says what is true --------------------------------------


def test_hp007_crash_message_promises_nothing_by_itself() -> None:
    from core.crash_hook import _SAFE_CRASH_MESSAGE

    assert "saved" not in _SAFE_CRASH_MESSAGE.lower()


def test_hp007_crash_recovery_note_matches_what_happened() -> None:
    from bootstrap import crash_recovery_note

    assert "copied to the recovery folder" in crash_recovery_note(True)
    assert "could not copy" in crash_recovery_note(False)
    assert "Ctrl+S" in crash_recovery_note(False)
    assert "recovery folder" not in crash_recovery_note(None)


# --- HP-008 / HPB-004: settings.json that cannot be written ---------------------------------


def _settings(tmp_path: Path):
    from core.settings import SettingsStore

    path = tmp_path / "settings.json"
    path.write_text('{"version": 1, "values": {"appearance.theme": "dark"}}', encoding="utf-8")
    store = SettingsStore(path)
    store.load()
    return store, path


def test_hp008_read_only_settings_file_rolls_back_and_reports(tmp_path: Path) -> None:
    store, path = _settings(tmp_path)
    told: list[str] = []
    store.set_save_error_handler(told.append)
    changed: list[str] = []
    store.subscribe("appearance.", lambda k, v: changed.append(v))
    os.chmod(path, stat.S_IREAD)
    try:
        msg = store.set("appearance.theme", "light")
    finally:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    assert msg is not None and "not changed" in msg
    assert told == [msg]
    assert store.get("appearance.theme") == "dark", "the screen must not show a value that is not on disk"
    assert '"dark"' in path.read_text(encoding="utf-8")
    assert changed == []
    assert sorted(p.name for p in tmp_path.iterdir()) == ["settings.json"], "no hidden .tmp left behind"


@pytest.mark.skipif(os.name != "nt", reason="exclusive file locks are a Windows behaviour")
def test_hp008_locked_settings_file_rolls_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import ctypes
    import ctypes.wintypes as wintypes

    import core.atomicio as atomicio

    monkeypatch.setattr(atomicio.time, "sleep", lambda _s: None)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    store, path = _settings(tmp_path)
    handle = k32.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None)
    try:
        assert store.set("appearance.theme", "light") is not None
        assert store.reset("appearance.theme") is not None
    finally:
        k32.CloseHandle(handle)
    assert store.get("appearance.theme") == "dark"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["settings.json"]


def test_hp008_unlocked_save_still_persists(tmp_path: Path) -> None:
    store, path = _settings(tmp_path)
    assert store.set("appearance.theme", "light") is None
    assert '"light"' in path.read_text(encoding="utf-8")
    assert store.reset_all() is None


# --- HP-002a / HPB-019: presenter window with monitors that share a name ---------------------


def test_hp002a_presenter_screen_found_when_both_monitors_share_a_name() -> None:
    from application.presenter_view import ScreenInfo, choose_presenter_screen

    laptop = ScreenInfo("Generic PnP Monitor", True, (0, 0, 1920, 1080))
    proj = ScreenInfo("Generic PnP Monitor", False, (1920, 0, 1280, 720))
    assert choose_presenter_screen([laptop, proj], "Generic PnP Monitor") == laptop
    # Matched by position, so even the "wrong" way round is answered exactly.
    assert choose_presenter_screen([laptop, proj], proj) == laptop
    assert choose_presenter_screen([laptop, proj], laptop) == proj


def test_hpb019_presenter_screen_found_when_projector_has_no_name() -> None:
    from application.presenter_view import ScreenInfo, choose_presenter_screen

    laptop = ScreenInfo("Laptop", True, (0, 0, 1920, 1080))
    proj = ScreenInfo("", False, (1920, 0, 1920, 1080))
    assert choose_presenter_screen([laptop, proj], "") == laptop
    assert choose_presenter_screen([laptop, proj], None) is None
    unplugged = ScreenInfo("", False, (5000, 0, 800, 600))
    assert choose_presenter_screen([laptop, proj], unplugged) is None


# --- HP-001: a project file from a newer version is still validated ---------------------------

_MANIFEST = {
    "schema_version": 2,
    "project_id": "c2f0f4b0-1234-4c56-9abc-def012345678",
    "name": "Algorithms",
    "created_utc": "2026-01-01T00:00:00Z",
    "last_opened_utc": "2026-01-01T00:00:00Z",
    "files": {"open": ["src/main.c"], "active": "src/main.c"},
}


def test_hp001_newer_schema_manifest_with_bad_fields_is_refused() -> None:
    from contracts.errors import ValidationError
    from domain.manifest_schema import parse_manifest

    bad = dict(_MANIFEST, schema_version=3, name=12345, files="not-a-dict")
    with pytest.raises(ValidationError):
        parse_manifest(json.dumps(bad))


def test_hp001_newer_schema_manifest_with_new_keys_still_opens() -> None:
    from domain.manifest_schema import SchemaCompat, parse_manifest

    newer = dict(_MANIFEST, schema_version=3, some_future_feature={"x": 1})
    manifest, compat = parse_manifest(json.dumps(newer))
    assert compat == SchemaCompat.NEWER
    assert manifest.name == "Algorithms"
