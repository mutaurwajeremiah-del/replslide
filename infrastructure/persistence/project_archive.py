from __future__ import annotations

# NOTE: export_project also excludes .pw/logs along with .pw/cache, .build, .venv, and .pw/lock.
import os
from pathlib import Path
import shutil
from typing import Optional
import uuid
import zipfile

from contracts.errors import FileCorruptionError, PersistenceError, ValidationError
from core.atomicio import replace_with_retry
from core.pathsafe import check_archive_member, safe_extract_zip, validate_name
from domain.manifest_schema import MAX_MANIFEST_BYTES, parse_manifest
from infrastructure.persistence.project_repository import JsonProjectRepository

_EXCLUDED_PREFIXES: tuple[str, ...] = (
    ".pw/backups",
    ".pw/cache",
    ".pw/lock",
    ".pw/logs",
    ".build",
    ".venv",
    "submissions",  # students' names and code: an exported project is often shared
)


def _is_excluded(rel_posix: str, *, include_cache: bool, include_build: bool) -> bool:
    """Return True if a project-relative POSIX path belongs to an excluded directory or lock file."""
    if rel_posix.lower().endswith(".bak"):
        return True
    for prefix in _EXCLUDED_PREFIXES:
        if prefix == ".pw/cache" and include_cache:
            continue
        if prefix == ".build" and include_build:
            continue
        if rel_posix == prefix or rel_posix.startswith(prefix + "/"):
            return True
    return False


def export_project(
    root: Path,
    dest_zip: Path,
    *,
    include_cache: bool = False,
    include_build: bool = False,
) -> int:
    """Export project at root to dest_zip via a temporary file, returning the number of archived files."""
    root_path = Path(root).resolve()
    dest_path = Path(dest_zip)
    tmp_zip = dest_path.with_name(dest_path.name + ".tmp")

    files_to_pack: list[tuple[Path, str]] = []
    for item in sorted(root_path.rglob("*")):
        if not item.is_file():
            continue
        rel_posix = item.relative_to(root_path).as_posix()
        if _is_excluded(rel_posix, include_cache=include_cache, include_build=include_build):
            continue
        files_to_pack.append((item, rel_posix))

    try:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for full_path, arcname in files_to_pack:
                zf.write(full_path, arcname=arcname)
        os.replace(tmp_zip, dest_path)
    except OSError as exc:
        if tmp_zip.exists():
            try:
                tmp_zip.unlink()
            except OSError:
                pass
        raise PersistenceError(
            "EXPORT_FAILED",
            f"Could not export project archive {dest_path.name}.",
            recovery_action="retry",
            detail=str(exc),
            cause=exc,
        ) from exc

    return len(files_to_pack)


def _locate_manifest_in_zip(names: list[str]) -> str:
    """Verify exactly one project.pw.json at archive root or under a single top-level directory; return its prefix."""
    manifest_name = JsonProjectRepository.MANIFEST_NAME
    manifest_members: list[str] = []
    top_folders: set[str] = set()
    has_root_files = False

    for raw_name in names:
        check_archive_member(raw_name)
        norm = raw_name.replace("\\", "/").strip("/")
        if not norm:
            continue
        parts = norm.split("/")
        if len(parts) == 1:
            has_root_files = True
            if parts[0] == manifest_name:
                manifest_members.append("")
        else:
            top_folders.add(parts[0])
            if len(parts) == 2 and parts[1] == manifest_name:
                manifest_members.append(parts[0])

    if len(manifest_members) != 1:
        raise ValidationError(
            "ARCHIVE_MANIFEST_MISSING",
            f"The archive must contain a single {manifest_name} at the root or inside one top-level folder.",
            recovery_action="choose_another_file",
        )

    prefix = manifest_members[0]
    if prefix != "" and (has_root_files or len(top_folders) > 1):
        raise ValidationError(
            "ARCHIVE_LAYOUT_INVALID",
            "The archive contains files outside the single top-level project folder.",
            recovery_action="choose_another_file",
        )
    return prefix


def import_project(
    zip_path: Path,
    dest_parent: Path,
    *,
    name: Optional[str] = None,
) -> Path:
    """Safely extract and validate a project ZIP into dest_parent/<name>, refusing existing destinations."""
    archive_path = Path(zip_path)
    parent_path = Path(dest_parent)
    if not archive_path.is_file():
        raise ValidationError(
            "ARCHIVE_MISSING",
            f"The archive file {archive_path.name} does not exist.",
            recovery_action="choose_another_file",
        )

    parent_path.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex[:8]
    staging = parent_path / f".pw-import-staging-{token}"
    staging_created = False

    try:
        with zipfile.ZipFile(archive_path, "r") as zf:
            prefix = _locate_manifest_in_zip(zf.namelist())
            staging.mkdir(parents=False, exist_ok=False)
            staging_created = True
            safe_extract_zip(zf, staging)
    except zipfile.BadZipFile as exc:
        if staging_created and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise FileCorruptionError(
            "ARCHIVE_CORRUPT",
            f"The archive {archive_path.name} is not a valid ZIP file.",
            recovery_action="choose_another_file",
            detail=str(exc),
            cause=exc,
        ) from exc
    except (ValidationError, FileCorruptionError, PersistenceError):
        if staging_created and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise
    except Exception as exc:
        if staging_created and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise PersistenceError(
            "IMPORT_FAILED",
            f"Could not extract archive {archive_path.name}.",
            recovery_action="choose_another_file",
            detail=str(exc),
            cause=exc,
        ) from exc

    try:
        extracted_root = staging / prefix if prefix else staging
        manifest_file = extracted_root / JsonProjectRepository.MANIFEST_NAME
        if not manifest_file.is_file():
            raise ValidationError(
                "ARCHIVE_MANIFEST_MISSING",
                f"The archive {archive_path.name} is missing {JsonProjectRepository.MANIFEST_NAME}.",
                recovery_action="choose_another_file",
            )

        manifest_bytes = manifest_file.read_bytes()
        if len(manifest_bytes) > MAX_MANIFEST_BYTES:
            raise ValidationError(
                "MANIFEST_TOO_LARGE",
                "The archived project manifest exceeds the maximum allowed size.",
                recovery_action="choose_another_file",
            )
        try:
            manifest_text = manifest_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise FileCorruptionError(
                "MANIFEST_CORRUPT",
                "The archived project manifest is not valid UTF-8.",
                recovery_action="choose_another_file",
                detail=str(exc),
                cause=exc,
            ) from exc

        manifest, _ = parse_manifest(manifest_text)
        target_name = validate_name(name if name is not None else manifest.name, what="project name")
        final_dest = parent_path / target_name

        if final_dest.exists():
            raise ValidationError(
                "DEST_EXISTS",
                f"The destination folder '{target_name}' already exists.",
                recovery_action="choose_another_file",
            )

        replace_with_retry(extracted_root, final_dest)
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        return final_dest
    except (ValidationError, FileCorruptionError, PersistenceError):
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise
    except Exception as exc:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise PersistenceError(
            "IMPORT_FAILED",
            f"Could not import project from {archive_path.name}.",
            recovery_action="retry",
            detail=str(exc),
            cause=exc,
        ) from exc
