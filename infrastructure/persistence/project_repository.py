from __future__ import annotations

# NOTE: If the primary manifest is corrupt JSON (not only invalid UTF-8), load() also attempts the .bak manifest and records a warning when used.
from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
from typing import Callable, Optional, Tuple
import uuid

from contracts.commands import ProjectSpec
from contracts.errors import FileCorruptionError, PersistenceError, ValidationError
from contracts.ports import Clock
from core.atomicio import replace_with_retry, sha256_file
from core.pathsafe import resolve_inside, validate_name
from domain.manifest_schema import (
    MAX_MANIFEST_BYTES,
    SchemaCompat,
    dump_manifest,
    parse_manifest,
)
from domain.project import Manifest, PresentationRef, new_manifest
from infrastructure.persistence.atomic_file_store import AtomicFileStore


@dataclass(frozen=True)
class LoadedProject:
    """Result of creating or loading a project from disk."""

    root: Path
    manifest: Manifest
    compat: SchemaCompat
    read_only: bool
    read_only_reason: Optional[str]
    missing_assets: Tuple[str, ...]
    warnings: Tuple[str, ...]


class JsonProjectRepository:
    """Filesystem repository for creating, loading, and saving ReplSlide projects."""

    MANIFEST_NAME: str = "project.pw.json"
    LAYOUT_DIRS: Tuple[str, ...] = (
        "src",
        "notes",
        "whiteboards",
        "assets",
        "references",
        "benchmarks",
        ".pw/journal",
        ".pw/checkpoints",
        ".pw/cache",
        ".pw/logs",
    )

    def __init__(
        self,
        clock: Clock,
        *,
        starter_provider: Optional[Callable[[str], Optional[Tuple[str, str]]]] = None,
        uuid_factory: Optional[Callable[[], str]] = None,
    ) -> None:
        """Initialize repository with an injected clock and optional starter file / UUID providers."""
        self._clock = clock
        self._starter_provider = starter_provider
        self._uuid_factory = uuid_factory or (lambda: str(uuid.uuid4()))

    def _build_presentation_ref(
        self, src_path_str: str, mode: str, staging_root: Path
    ) -> PresentationRef:
        """Copy (if copy mode) and fingerprint the presentation deck."""
        src = Path(src_path_str)
        if not src.is_file():
            raise ValidationError(
                "PRESENTATION_MISSING",
                f"The presentation file {src.name} could not be found.",
                recovery_action="choose_another_file",
            )
        if mode not in ("link", "copy"):
            raise ValidationError(
                "PRESENTATION_MODE_INVALID",
                f"Invalid presentation mode '{mode}'.",
                recovery_action="choose_another_file",
            )

        if mode == "copy":
            safe_filename = validate_name(src.name, what="presentation filename")
            rel_dest = f"presentation/{safe_filename}"
            dest_file = resolve_inside(staging_root, rel_dest)
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest_file)
            stat = dest_file.stat()
            digest = sha256_file(dest_file)
            recorded_path = rel_dest
        else:
            stat = src.stat()
            digest = sha256_file(src)
            recorded_path = str(src.resolve())

        mtime_utc = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        return PresentationRef(
            mode=mode,
            path=recorded_path,
            sha256=digest,
            size_bytes=stat.st_size,
            last_modified_utc=mtime_utc,
        )

    def create(self, spec: ProjectSpec) -> LoadedProject:
        """Create a new project via an adjacent staging folder and atomic rename."""
        clean_name = validate_name(spec.name, what="project name")
        parent = Path(spec.location)
        dest = parent / clean_name

        if dest.exists():
            if not dest.is_dir() or any(dest.iterdir()):
                raise ValidationError(
                    "DEST_NOT_EMPTY",
                    f"The destination folder '{clean_name}' already exists and is not empty.",
                    recovery_action="choose_another_file",
                )

        hex_token = self._uuid_factory().replace("-", "")[:8]
        staging = parent / f".{clean_name}.pw-staging-{hex_token}"
        staging_created = False

        try:
            parent.mkdir(parents=True, exist_ok=True)
            staging.mkdir(parents=False, exist_ok=False)
            staging_created = True

            for rel_dir in self.LAYOUT_DIRS:
                resolve_inside(staging, rel_dir).mkdir(parents=True, exist_ok=True)

            manifest = new_manifest(
                clean_name,
                language=spec.language,
                workspace_type=spec.workspace_type,
                clock=self._clock,
                uuid_factory=self._uuid_factory,
            )

            if spec.language and self._starter_provider is not None:
                starter = self._starter_provider(spec.language)
                if starter is not None:
                    filename, content = starter
                    safe_file = validate_name(filename, what="starter filename")
                    rel_starter = f"src/{safe_file}"
                    store = AtomicFileStore(staging)
                    store.write_text(rel_starter, content, keep_backup=False)
                    manifest.files.open = [rel_starter]
                    manifest.files.active = rel_starter

            if spec.presentation_path:
                manifest.presentation = self._build_presentation_ref(
                    spec.presentation_path, spec.presentation_mode, staging
                )

            store = AtomicFileStore(staging)
            manifest_text = dump_manifest(manifest)
            store.write_text(self.MANIFEST_NAME, manifest_text, keep_backup=False)

            # Re-parse manifest from staging to verify validity before moving into place
            verify_text = store.read_text(self.MANIFEST_NAME, max_bytes=MAX_MANIFEST_BYTES)
            parse_manifest(verify_text)

            if dest.exists():
                dest.rmdir()
            replace_with_retry(staging, dest)
            staging_created = False
        except ValidationError:
            if staging_created and staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            raise
        except Exception as exc:
            if staging_created and staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            raise PersistenceError(
                "CREATE_FAILED",
                f"Could not create project '{clean_name}'.",
                recovery_action="retry",
                detail=str(exc),
                cause=exc,
            ) from exc

        return self.load(dest)

    def _read_and_parse_manifest(self, root: Path) -> tuple[Manifest, SchemaCompat, list[str]]:
        """Read and parse project.pw.json from root, falling back to .bak on byte or JSON corruption."""
        store = AtomicFileStore(root)
        warnings: list[str] = []
        text, used_backup = store.read_text_or_backup(
            self.MANIFEST_NAME, max_bytes=MAX_MANIFEST_BYTES
        )
        if used_backup:
            warnings.append(
                f"Primary {self.MANIFEST_NAME} was unreadable; restored from backup."
            )
            try:
                manifest, compat = parse_manifest(text)
                return manifest, compat, warnings
            except (FileCorruptionError, ValidationError):
                raise

        try:
            manifest, compat = parse_manifest(text)
            return manifest, compat, warnings
        except FileCorruptionError as primary_corrupt:
            bak_rel = self.MANIFEST_NAME + ".bak"
            if store.exists(bak_rel):
                try:
                    bak_text = store.read_text(bak_rel, max_bytes=MAX_MANIFEST_BYTES)
                    manifest, compat = parse_manifest(bak_text)
                    warnings.append(
                        f"Primary {self.MANIFEST_NAME} was corrupt; restored from backup."
                    )
                    return manifest, compat, warnings
                except (FileCorruptionError, PersistenceError, ValidationError):
                    raise primary_corrupt
            raise

    def _compute_missing_assets(self, root: Path, manifest: Manifest) -> tuple[str, ...]:
        """Collect missing open files, references, and attached presentation paths."""
        missing: list[str] = []

        if isinstance(manifest.files.open, list):
            for rel in manifest.files.open:
                if isinstance(rel, str):
                    try:
                        p = resolve_inside(root, rel)
                        if not p.is_file():
                            missing.append(rel)
                    except ValidationError:
                        missing.append(rel)

        if isinstance(manifest.references, list):
            for ref in manifest.references:
                rel = ref.path
                if isinstance(rel, str) and rel:
                    try:
                        p = resolve_inside(root, rel)
                        if not p.is_file():
                            missing.append(rel)
                    except ValidationError:
                        missing.append(rel)

        pres = manifest.presentation
        if pres is not None and isinstance(pres.path, str) and pres.path:
            if pres.mode == "copy":
                try:
                    p = resolve_inside(root, pres.path)
                    if not p.is_file():
                        missing.append(pres.path)
                except ValidationError:
                    missing.append(pres.path)
            else:
                p = Path(pres.path)
                if not p.is_Absolute() if hasattr(p, "is_Absolute") else not p.is_absolute():
                    p = root / pres.path
                if not p.is_file():
                    missing.append(pres.path)

        return tuple(missing)

    def load(self, root: Path) -> LoadedProject:
        """Load and validate a project from root, reporting compatibility and missing assets."""
        root_path = Path(root)
        manifest, compat, warnings = self._read_and_parse_manifest(root_path)

        read_only = False
        read_only_reason: Optional[str] = None
        if compat == SchemaCompat.NEWER:
            read_only = True
            read_only_reason = (
                "This project was saved by a newer version of ReplSlide."
            )

        missing = self._compute_missing_assets(root_path, manifest)
        return LoadedProject(
            root=root_path,
            manifest=manifest,
            compat=compat,
            read_only=read_only,
            read_only_reason=read_only_reason,
            missing_assets=missing,
            warnings=tuple(warnings),
        )

    def save_manifest(self, root: Path, manifest: Manifest) -> None:
        """Save manifest atomically with .bak backup, refusing if on-disk schema is NEWER."""
        root_path = Path(root)
        store = AtomicFileStore(root_path)
        if store.exists(self.MANIFEST_NAME) or store.exists(self.MANIFEST_NAME + ".bak"):
            _, on_disk_compat, _ = self._read_and_parse_manifest(root_path)
            if on_disk_compat == SchemaCompat.NEWER:
                raise ValidationError(
                    "READ_ONLY_PROJECT",
                    "Cannot save changes because this project was created by a newer version of ReplSlide.",
                    recovery_action="choose_another_file",
                )

        if manifest.schema_version > SchemaCompat.CURRENT.value if isinstance(SchemaCompat.CURRENT.value, int) else False:
            pass
        text = dump_manifest(manifest)
        store.write_text(self.MANIFEST_NAME, text, keep_backup=True)

    def touch_last_opened(self, root: Path) -> None:
        """Update only last_opened_utc on the on-disk manifest if writable."""
        loaded = self.load(root)
        if loaded.compat == SchemaCompat.NEWER:
            raise ValidationError(
                "READ_ONLY_PROJECT",
                "Cannot modify a project saved by a newer version of ReplSlide.",
                recovery_action="choose_another_file",
            )
        loaded.manifest.last_opened_utc = self._clock.utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")
        self.save_manifest(root, loaded.manifest)

    def is_project(self, root: Path) -> bool:
        """Return True if root contains a project.pw.json file."""
        return (Path(root) / self.MANIFEST_NAME).is_file()
