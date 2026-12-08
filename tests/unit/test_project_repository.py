from __future__ import annotations

import json
from pathlib import Path
import pytest

from contracts.commands import ProjectSpec
from contracts.errors import PersistenceError, ValidationError
from contracts.testing import FakeClock
from core.atomicio import sha256_file
from domain.manifest_schema import CURRENT_SCHEMA_VERSION, SchemaCompat
from infrastructure.persistence.project_repository import JsonProjectRepository


def test_create_produces_layout_manifest_and_starter_file(tmp_path: Path) -> None:
    """create() builds all LAYOUT_DIRS, writes project.pw.json, and populates starter file."""
    clock = FakeClock()
    repo = JsonProjectRepository(
        clock,
        starter_provider=lambda lang: ("main.c", "int main(void) { return 0; }\n")
        if lang == "c"
        else None,
        uuid_factory=lambda: "11111111-2222-4333-8444-555555555555",
    )
    spec = ProjectSpec(name="Lesson1", location=str(tmp_path), language="c")
    loaded = repo.create(spec)

    assert loaded.root == tmp_path / "Lesson1"
    assert repo.is_project(loaded.root)
    for rel_dir in JsonProjectRepository.LAYOUT_DIRS:
        assert (loaded.root / rel_dir).is_dir()

    starter_file = loaded.root / "src" / "main.c"
    assert starter_file.is_file()
    assert starter_file.read_text(encoding="utf-8") == "int main(void) { return 0; }\n"
    assert loaded.manifest.files.open == ["src/main.c"]
    assert loaded.manifest.files.active == "src/main.c"
    assert loaded.compat == SchemaCompat.CURRENT
    assert loaded.read_only is False
    assert loaded.missing_assets == ()


def test_name_and_non_empty_destination_errors(tmp_path: Path) -> None:
    """Invalid project names or non-empty target directories raise ValidationError."""
    clock = FakeClock()
    repo = JsonProjectRepository(clock)

    with pytest.raises(ValidationError) as exc_info:
        repo.create(ProjectSpec(name="CON", location=str(tmp_path)))
    assert exc_info.value.info.code == "NAME_INVALID"

    existing = tmp_path / "ExistingProj"
    existing.mkdir()
    (existing / "user_file.txt").write_text("keep me", encoding="utf-8")

    with pytest.raises(ValidationError) as exc_info2:
        repo.create(ProjectSpec(name="ExistingProj", location=str(tmp_path)))
    assert exc_info2.value.info.code == "DEST_NOT_EMPTY"
    assert (existing / "user_file.txt").read_text(encoding="utf-8") == "keep me"


def test_failure_mid_create_leaves_no_staging_dir_and_preserves_siblings(tmp_path: Path) -> None:
    """An exception during create() cleans only its staging dir, creates no dest, and leaves pre-existing files untouched."""
    clock = FakeClock()
    bystander = tmp_path / "unrelated_user_notes.txt"
    bystander.write_text("important notes", encoding="utf-8")
    other_staging = tmp_path / ".Other.pw-staging-deadbeef"
    other_staging.mkdir()

    def failing_starter(_lang: str):
        raise RuntimeError("disk full while generating starter")

    repo = JsonProjectRepository(clock, starter_provider=failing_starter)
    with pytest.raises(PersistenceError) as exc_info:
        repo.create(ProjectSpec(name="BrokenProj", location=str(tmp_path), language="c"))
    assert exc_info.value.info.code == "CREATE_FAILED"

    assert not (tmp_path / "BrokenProj").exists()
    staging_leftovers = list(tmp_path.glob(".BrokenProj.pw-staging-*"))
    assert staging_leftovers == []
    assert bystander.read_text(encoding="utf-8") == "important notes"
    assert other_staging.is_dir()


def test_load_missing_assets_reported(tmp_path: Path) -> None:
    """Missing open files, references, and presentations are reported in missing_assets without raising."""
    clock = FakeClock()
    repo = JsonProjectRepository(
        clock,
        starter_provider=lambda _: ("main.c", "// code"),
    )
    loaded = repo.create(ProjectSpec(name="AssetTest", location=str(tmp_path), language="c"))
    (loaded.root / "src" / "main.c").unlink()

    reloaded = repo.load(loaded.root)
    assert "src/main.c" in reloaded.missing_assets


def test_newer_schema_opens_read_only_and_save_refused(tmp_path: Path) -> None:
    """A manifest with a newer schema_version loads as read_only=True and save_manifest refuses to overwrite it."""
    clock = FakeClock()
    repo = JsonProjectRepository(clock)
    loaded = repo.create(ProjectSpec(name="FutureDeck", location=str(tmp_path), language=""))

    manifest_path = loaded.root / JsonProjectRepository.MANIFEST_NAME
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw["schema_version"] = CURRENT_SCHEMA_VERSION + 1
    manifest_path.write_text(json.dumps(raw, indent=2), encoding="utf-8")

    reloaded = repo.load(loaded.root)
    assert reloaded.compat == SchemaCompat.NEWER
    assert reloaded.read_only is True
    assert (
        reloaded.read_only_reason
        == "This project was saved by a newer version of ReplSlide."
    )

    with pytest.raises(ValidationError) as exc_info:
        repo.save_manifest(loaded.root, reloaded.manifest)
    assert exc_info.value.info.code == "READ_ONLY_PROJECT"


def test_corrupt_manifest_falls_back_to_bak_with_warning(tmp_path: Path) -> None:
    """If project.pw.json is corrupted after a save, load() recovers from project.pw.json.bak with a warning."""
    clock = FakeClock()
    repo = JsonProjectRepository(clock)
    loaded = repo.create(ProjectSpec(name="BackupProj", location=str(tmp_path), language=""))

    loaded.manifest.ui.last_slide = 5
    repo.save_manifest(loaded.root, loaded.manifest)

    # Corrupt primary manifest file
    (loaded.root / JsonProjectRepository.MANIFEST_NAME).write_text("{corrupt_json", encoding="utf-8")

    recovered = repo.load(loaded.root)
    assert len(recovered.warnings) == 1
    assert "backup" in recovered.warnings[0].lower()
    assert recovered.manifest.name == "BackupProj"


def test_copy_mode_copies_deck_and_link_mode_does_not(tmp_path: Path) -> None:
    """presentation_mode='copy' copies deck into presentation/; 'link' records absolute path without copying."""
    clock = FakeClock()
    repo = JsonProjectRepository(clock)
    deck = tmp_path / "slides.pptx"
    deck.write_bytes(b"PK\x03\x04fake-pptx-content")
    expected_sha = sha256_file(deck)

    copy_proj = repo.create(
        ProjectSpec(
            name="CopyProj",
            location=str(tmp_path),
            presentation_path=str(deck),
            presentation_mode="copy",
        )
    )
    assert copy_proj.manifest.presentation is not None
    assert copy_proj.manifest.presentation.mode == "copy"
    assert copy_proj.manifest.presentation.path == "presentation/slides.pptx"
    assert copy_proj.manifest.presentation.sha256 == expected_sha
    assert (copy_proj.root / "presentation" / "slides.pptx").is_file()

    link_proj = repo.create(
        ProjectSpec(
            name="LinkProj",
            location=str(tmp_path),
            presentation_path=str(deck),
            presentation_mode="link",
        )
    )
    assert link_proj.manifest.presentation is not None
    assert link_proj.manifest.presentation.mode == "link"
    assert Path(link_proj.manifest.presentation.path) == deck.resolve()
    assert link_proj.manifest.presentation.sha256 == expected_sha
    assert not (link_proj.root / "presentation" / "slides.pptx").exists()
