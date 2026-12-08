from __future__ import annotations

from pathlib import Path
import zipfile
import pytest

from contracts.commands import ProjectSpec
from contracts.errors import ValidationError
from contracts.testing import FakeClock
from infrastructure.persistence.project_archive import export_project, import_project
from infrastructure.persistence.project_repository import JsonProjectRepository


def _create_sample_project(tmp_path: Path, name: str = "SampleCourse") -> Path:
    """Helper to create a real project on disk with some extra files and excluded directories."""
    clock = FakeClock()
    repo = JsonProjectRepository(
        clock,
        starter_provider=lambda _: ("main.c", "int main(void) { return 0; }\n"),
    )
    loaded = repo.create(ProjectSpec(name=name, location=str(tmp_path), language="c"))
    (loaded.root / "notes" / "week1.md").write_text("# Week 1", encoding="utf-8")
    # Populate excluded locations
    (loaded.root / ".pw" / "cache" / "thumb.png").write_bytes(b"cache")
    (loaded.root / ".pw" / "lock").write_text('{"pid": 1}', encoding="utf-8")
    (loaded.root / ".pw" / "logs" / "app.log").write_text("log", encoding="utf-8")
    (loaded.root / ".build").mkdir(exist_ok=True)
    (loaded.root / ".build" / "a.out").write_bytes(b"binary")
    (loaded.root / ".venv").mkdir(exist_ok=True)
    (loaded.root / ".venv" / "pyvenv.cfg").write_text("cfg", encoding="utf-8")
    return loaded.root


def test_round_trip_export_and_import(tmp_path: Path) -> None:
    """Exporting a project and importing it into another folder preserves manifest and user files."""
    proj_root = _create_sample_project(tmp_path / "src_dir", "MyLecture")
    zip_file = tmp_path / "backups" / "MyLecture.zip"

    count = export_project(proj_root, zip_file)
    assert count == 3  # project.pw.json, src/main.c, notes/week1.md
    assert zip_file.is_file()

    dest_parent = tmp_path / "imported_dir"
    imported_root = import_project(zip_file, dest_parent)
    assert imported_root == dest_parent / "MyLecture"
    assert (imported_root / "project.pw.json").is_file()
    assert (imported_root / "src" / "main.c").read_text(encoding="utf-8") == "int main(void) { return 0; }\n"
    assert (imported_root / "notes" / "week1.md").read_text(encoding="utf-8") == "# Week 1"


def test_excluded_folders_absent(tmp_path: Path) -> None:
    """export_project excludes .pw/cache, .pw/lock, .pw/logs, .build, and .venv by default."""
    proj_root = _create_sample_project(tmp_path, "CleanExport")
    zip_file = tmp_path / "CleanExport.zip"
    export_project(proj_root, zip_file)

    with zipfile.ZipFile(zip_file, "r") as zf:
        names = set(zf.namelist())

    assert "project.pw.json" in names
    assert "src/main.c" in names
    assert "notes/week1.md" in names
    assert not any(n.startswith(".pw/cache") for n in names)
    assert ".pw/lock" not in names
    assert not any(n.startswith(".pw/logs") for n in names)
    assert not any(n.startswith(".build") for n in names)
    assert not any(n.startswith(".venv") for n in names)


def test_zip_slip_archive_rejected_and_nothing_written_outside(tmp_path: Path) -> None:
    """An archive with '../' path traversal is rejected with ValidationError and writes nothing outside."""
    proj_root = _create_sample_project(tmp_path / "origin", "SafeProj")
    manifest_text = (proj_root / "project.pw.json").read_text(encoding="utf-8")

    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("project.pw.json", manifest_text)
        zf.writestr("../escaped.txt", "pwned")

    dest_parent = tmp_path / "target"
    dest_parent.mkdir()
    with pytest.raises(ValidationError) as exc_info:
        import_project(evil_zip, dest_parent)
    assert exc_info.value.info.code == "ARCHIVE_UNSAFE_PATH"
    assert not (tmp_path / "escaped.txt").exists()
    assert list(dest_parent.iterdir()) == []


def test_missing_manifest_rejected(tmp_path: Path) -> None:
    """An archive without project.pw.json raises ValidationError and cleans up staging."""
    no_manifest_zip = tmp_path / "empty.zip"
    with zipfile.ZipFile(no_manifest_zip, "w") as zf:
        zf.writestr("src/main.c", "int main() {}")

    dest_parent = tmp_path / "dest"
    with pytest.raises(ValidationError) as exc_info:
        import_project(no_manifest_zip, dest_parent)
    assert exc_info.value.info.code == "ARCHIVE_MANIFEST_MISSING"
    assert list(dest_parent.iterdir()) == []


def test_existing_destination_refused(tmp_path: Path) -> None:
    """import_project refuses to overwrite an existing destination folder."""
    proj_root = _create_sample_project(tmp_path / "src", "DupCourse")
    zip_file = tmp_path / "DupCourse.zip"
    export_project(proj_root, zip_file)

    dest_parent = tmp_path / "dest"
    first = import_project(zip_file, dest_parent)
    assert first.is_dir()

    with pytest.raises(ValidationError) as exc_info:
        import_project(zip_file, dest_parent)
    assert exc_info.value.info.code == "DEST_EXISTS"
