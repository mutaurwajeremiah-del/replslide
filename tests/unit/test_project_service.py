from __future__ import annotations

from pathlib import Path
import pytest

from application.project_service import ProjectService
from contracts.commands import ProjectSpec
from contracts.errors import ValidationError
from contracts.testing import FakeClock, RecordingPublisher
from contracts.view_states import ProjectViewState
from core.atomicio import sha256_file
from core.recents import RecentProjects
from domain.project import UiState
from infrastructure.persistence.journal import RecoveryJournal
from infrastructure.persistence.project_lock import LockResult, ProjectLock
from infrastructure.persistence.project_repository import JsonProjectRepository


def _make_service(
    tmp_path: Path,
    *,
    clock: FakeClock | None = None,
    pid: int = 1000,
    pid_alive=lambda _: True,
) -> tuple[ProjectService, RecentProjects, RecordingPublisher, FakeClock]:
    """Build a ProjectService wired to real tmp_path repository, recents, lock, and journal."""
    clk = clock or FakeClock()
    pub = RecordingPublisher()
    recents = RecentProjects(tmp_path / "recents.json", clk)
    repo = JsonProjectRepository(
        clk,
        starter_provider=lambda lang: ("main.c", "int main(void) { return 0; }\n")
        if lang == "c"
        else None,
    )
    svc = ProjectService(
        repository=repo,
        recents=recents,
        clock=clk,
        publisher=pub,
        lock_factory=lambda root, pid_str: ProjectLock(
            root, pid_str, clk, pid=pid, pid_alive=pid_alive
        ),
        journal_factory=lambda j_dir, pid_str: RecoveryJournal(j_dir, pid_str, clk),
    )
    return svc, recents, pub, clk


def _minimal_pptx(tag: bytes = b"") -> bytes:
    """Smallest file inspect_deck accepts as PowerPoint: a zip with ppt/presentation.xml."""
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("ppt/presentation.xml", b"<p:presentation/>" + tag)
    return buf.getvalue()


def test_create_then_open_round_trip(tmp_path: Path) -> None:
    """Creating a project, closing it, and reopening it succeeds and publishes ProjectViewState."""
    svc, recents, pub, _ = _make_service(tmp_path)
    spec = ProjectSpec(name="Course1", location=str(tmp_path / "projects"), language="c")

    res_create = svc.create(spec)
    assert res_create.lock == LockResult.ACQUIRED
    assert res_create.read_only is False
    assert res_create.recovery == ()
    assert svc.root == tmp_path / "projects" / "Course1"
    assert len(recents.entries()) == 1
    assert isinstance(pub.last(ProjectViewState), ProjectViewState)

    proj_root = svc.root
    svc.close()
    assert svc.root is None
    assert not (proj_root / ".pw" / "lock").exists()

    res_open = svc.open(proj_root)
    assert res_open.lock == LockResult.ACQUIRED
    assert res_open.read_only is False
    svc.close()


def test_held_by_live_opens_read_only_and_lock_untouched(tmp_path: Path) -> None:
    """Opening a project locked by a live PID opens in read-only mode with a clear reason and leaves the lock intact."""
    svc1, _, _, clk = _make_service(tmp_path, pid=1111, pid_alive=lambda p: p == 1111)
    res1 = svc1.create(ProjectSpec(name="LiveLocked", location=str(tmp_path / "p")))
    proj_root = svc1.root
    assert proj_root is not None
    lock_bytes_before = (proj_root / ".pw" / "lock").read_bytes()

    svc2, _, pub2, _ = _make_service(
        tmp_path, clock=clk, pid=2222, pid_alive=lambda p: p == 1111
    )
    res2 = svc2.open(proj_root)
    assert res2.lock == LockResult.HELD_BY_LIVE
    assert res2.read_only is True
    assert (
        res2.view.read_only_reason
        == "Another ReplSlide window appears to be editing this project."
    )
    assert (proj_root / ".pw" / "lock").read_bytes() == lock_bytes_before

    # Closing read-only svc2 must not release svc1's lock
    svc2.close()
    assert (proj_root / ".pw" / "lock").read_bytes() == lock_bytes_before
    svc1.close()


def test_stale_lock_taken_over_and_recovery_available(tmp_path: Path) -> None:
    """Opening a project with a stale lock takes over the lock and marks recovery_available=True."""
    svc_dead, _, _, clk = _make_service(tmp_path, pid=9999, pid_alive=lambda _: False)
    svc_dead.create(ProjectSpec(name="StaleProj", location=str(tmp_path / "p")))
    proj_root = svc_dead.root
    assert proj_root is not None
    assert svc_dead.journal is not None
    svc_dead.journal.snapshot("src/main.c", "int main(void) { return 42; }\n")
    # Simulate crash by not calling svc_dead.close()

    svc_live, _, _, _ = _make_service(
        tmp_path, clock=clk, pid=3333, pid_alive=lambda p: p == 3333
    )
    res = svc_live.open(proj_root)
    assert res.lock == LockResult.STALE
    assert res.read_only is False
    assert res.view.recovery_available is True
    assert len(res.recovery) == 1
    assert res.recovery[0].rel_path == "src/main.c"
    svc_live.close()


def test_attach_deck_link_vs_copy_and_encrypted_refused(tmp_path: Path) -> None:
    """attach_presentation supports link and copy without altering the original file, and rejects encrypted decks."""
    svc, _, _, _ = _make_service(tmp_path)
    svc.create(ProjectSpec(name="DeckProj", location=str(tmp_path / "p")))
    assert svc.root is not None

    deck = tmp_path / "original.pptx"
    deck.write_bytes(_minimal_pptx(b"original"))
    orig_sha = sha256_file(deck)

    svc.attach_presentation(deck, "link")
    assert svc.manifest is not None and svc.manifest.presentation is not None
    assert svc.manifest.presentation.mode == "link"
    assert svc.manifest.presentation.sha256 == orig_sha
    assert svc.presentation_changed_on_disk() is False

    # Mutate linked deck on disk -> presentation_changed_on_disk returns True
    deck.write_bytes(_minimal_pptx(b"modified-and-longer"))
    assert svc.presentation_changed_on_disk() is True

    # Attach in copy mode
    deck2 = tmp_path / "copy_me.pptx"
    deck2.write_bytes(_minimal_pptx(b"copy"))
    deck2_sha = sha256_file(deck2)
    svc.attach_presentation(deck2, "copy")
    assert svc.manifest.presentation.mode == "copy"
    assert svc.manifest.presentation.path == "presentation/copy_me.pptx"
    assert (svc.root / "presentation" / "copy_me.pptx").is_file()
    assert sha256_file(deck2) == deck2_sha

    # Encrypted deck refused
    enc_deck = tmp_path / "secret.pptx"
    enc_deck.write_bytes(bytes.fromhex("D0CF11E0A1B11AE1") + b"\x00" * 32)
    with pytest.raises(ValidationError) as exc_info:
        svc.attach_presentation(enc_deck, "copy")
    assert exc_info.value.info.code == "DECK_ENCRYPTED"
    svc.close()


def test_reference_copied_and_recorded(tmp_path: Path) -> None:
    """attach_reference copies the file into references/, records SHA-256 and language, and saves manifest."""
    svc, _, _, _ = _make_service(tmp_path)
    svc.create(ProjectSpec(name="RefProj", location=str(tmp_path / "p")))
    assert svc.root is not None

    ext_ref = tmp_path / "helper.py"
    ext_ref.write_text("def add(a, b): return a + b\n", encoding="utf-8")
    expected_sha = sha256_file(ext_ref)

    ref = svc.attach_reference(ext_ref, copy=True)
    assert ref.path == "references/helper.py"
    assert ref.language == "python"
    assert ref.sha256 == expected_sha
    assert ref.read_only is True
    assert (svc.root / "references" / "helper.py").is_file()
    svc.close()


def test_recover_restore_all_journals_current_content_first(tmp_path: Path) -> None:
    """recover('restore_all') snapshots the on-disk file first so the restore is undoable, then writes the snapshot."""
    svc, _, _, clk = _make_service(tmp_path)
    svc.create(ProjectSpec(name="RecProj", location=str(tmp_path / "p"), language="c"))
    assert svc.root is not None and svc.journal is not None

    on_disk_content = (svc.root / "src" / "main.c").read_text(encoding="utf-8")
    on_disk_sha = sha256_file(svc.root / "src" / "main.c")

    clk.advance(10.0)
    svc.journal.snapshot("src/main.c", "// crashed draft content\n")

    assert svc.recover("review") == ["src/main.c"]
    restored = svc.recover("restore_all")
    assert restored == ["src/main.c"]
    assert (svc.root / "src" / "main.c").read_text(encoding="utf-8") == "// crashed draft content\n"

    # Verify the previous on-disk content was journaled before being overwritten
    all_entries = svc.journal.entries("src/main.c")
    recorded_shas = [e.sha256 for e in all_entries]
    assert on_disk_sha in recorded_shas
    assert any(svc.journal.read_snapshot(e) == on_disk_content for e in all_entries)
    svc.close()


def test_settings_port_and_ui_state_persist_to_manifest(tmp_path: Path) -> None:
    """settings_port() and update_ui_state() write changes to project.pw.json."""
    svc, _, _, _ = _make_service(tmp_path)
    svc.create(ProjectSpec(name="SettingsProj", location=str(tmp_path / "p")))
    proj_root = svc.root
    assert proj_root is not None

    port = svc.settings_port()
    port.write("editor.font_size", 18)
    assert port.read() == {"editor.font_size": 18}

    svc.update_ui_state(UiState(left_mode="notes", split_ratio=0.99))
    svc.close()

    svc.open(proj_root)
    assert svc.manifest is not None
    assert svc.manifest.settings == {"editor.font_size": 18}
    assert svc.manifest.ui.left_mode == "notes"
    assert svc.manifest.ui.split_ratio == pytest.approx(0.85)
    port2 = svc.settings_port()
    port2.clear("editor.font_size")
    assert port2.read() == {}
    svc.close()


def test_recents_only_updated_on_success(tmp_path: Path) -> None:
    """Failed create or open calls do not add entries to RecentProjects."""
    svc, recents, _, _ = _make_service(tmp_path)
    with pytest.raises(ValidationError):
        svc.create(ProjectSpec(name="CON", location=str(tmp_path)))
    assert recents.entries() == []

    with pytest.raises( Exception ):
        svc.open(tmp_path / "NonExistentProject")
    assert recents.entries() == []


def test_recover_restore_all_does_not_overwrite_newer_disk_file(tmp_path: Path) -> None:
    """If the file on disk is newer than the latest snapshot, restore_all preserves the newer disk text."""
    import os

    svc, _, _, clk = _make_service(tmp_path)
    svc.create(ProjectSpec(name="NewerDiskProj", location=str(tmp_path / "p"), language="python"))
    assert svc.root is not None and svc.journal is not None

    snap_entry = svc.journal.snapshot("src/main.py", "# older snapshot text\n")
    snap_mtime = (svc.root / ".pw" / "journal" / snap_entry.snapshot_file).stat().st_mtime

    main_py = svc.root / "src" / "main.py"
    main_py.write_text("# newer autosaved text\n", encoding="utf-8")
    os.utime(main_py, (snap_mtime + 30.0, snap_mtime + 30.0))

    cands = svc.pending_recovery_candidates()
    assert len(cands) == 1
    assert cands[0].rel_path == "src/main.py"
    assert cands[0].reason == "file_newer_than_snapshot"

    restored = svc.recover("restore_all")
    assert restored == []
    assert main_py.read_text(encoding="utf-8") == "# newer autosaved text\n"
    svc.close()


def test_restoring_only_some_files_keeps_the_others_for_later(tmp_path: Path) -> None:
    svc, _, _, clk = _make_service(tmp_path)
    svc.create(ProjectSpec(name="Some", location=str(tmp_path / "p"), language="c"))
    before = (svc.root / "src" / "main.c").read_text(encoding="utf-8")
    clk.advance(10.0)
    svc.journal.snapshot("src/main.c", "// draft\n")
    svc.journal.snapshot("src/other.c", "// other\n")
    assert svc.recover("restore_all", only=["src/other.c"]) == ["src/other.c"]
    assert (svc.root / "src" / "main.c").read_text(encoding="utf-8") == before
    assert [c.rel_path for c in svc.pending_recovery_candidates()] == ["src/main.c"]
    assert svc.view_state().recovery_available, "the offer stays until it is restored or discarded"
    svc.close()
