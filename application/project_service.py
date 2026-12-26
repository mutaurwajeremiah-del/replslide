from __future__ import annotations

import logging

# NOTE: In attach_reference(..., copy=False), if path is inside root its project-relative path is stored, otherwise its resolved path is stored with link=True.
from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import stat
from typing import Any, Callable, Collection, Mapping, Optional, Tuple

from contracts.commands import ProjectSpec
from contracts.enums import SaveState
from contracts.errors import PersistenceError, ValidationError
from contracts.ports import Clock, StatePublisher
from contracts.view_states import ProjectViewState
from core.atomicio import sha256_file
from core.pathsafe import is_within, resolve_inside, to_project_relative, validate_name
from core.recents import RecentProjects
from core.settings import ProjectSettingsPort
from domain.project import Manifest, PresentationRef, ReferenceRef, UiState
from domain.workspace_state import sanitize_ui
from infrastructure.persistence.atomic_file_store import AtomicFileStore
from infrastructure.persistence.journal import RecoveryCandidate, RecoveryJournal
from infrastructure.persistence.project_lock import LockResult, ProjectLock
from infrastructure.persistence.project_repository import JsonProjectRepository, LoadedProject
from infrastructure.powerpoint.deck_files import DeckFingerprint, DeckWatcher, inspect_deck

_EXT_TO_LANGUAGE: dict[str, str] = {
    ".c": "c",
    ".h": "c",
    ".py": "python",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".java": "java",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".md": "markdown",
    ".txt": "text",
}

logger = logging.getLogger(__name__)


class _ManifestSettingsPort:
    """Manifest-backed implementation of ProjectSettingsPort."""

    def __init__(self, service: ProjectService) -> None:
        """Bind settings port to the owning ProjectService."""
        self._service = service

    def read(self) -> Mapping[str, Any]:
        """Return a read-only copy of the current project settings dictionary."""
        manifest = self._service.manifest
        if manifest is None:
            return {}
        return dict(manifest.settings)

    def write(self, key: str, value: Any) -> None:
        """Write a project-scoped setting key and persist the manifest."""
        self._service._require_writable()
        manifest = self._service.manifest
        root = self._service.root
        assert manifest is not None and root is not None
        manifest.settings[key] = value
        self._service._save_current_manifest()

    def clear(self, key: str) -> None:
        """Remove a project-scoped setting key if present and persist the manifest."""
        self._service._require_writable()
        manifest = self._service.manifest
        root = self._service.root
        assert manifest is not None and root is not None
        if key in manifest.settings:
            del manifest.settings[key]
            self._service._save_current_manifest()


@dataclass(frozen=True)
class OpenResult:
    """Outcome of creating or opening a project in ProjectService."""

    view: ProjectViewState
    lock: LockResult
    recovery: Tuple[RecoveryCandidate, ...]
    read_only: bool


class ProjectService:
    """Application service orchestrating project lifecycle, asset attachment, and crash recovery."""

    def __init__(
        self,
        *,
        repository: JsonProjectRepository,
        recents: RecentProjects,
        clock: Clock,
        publisher: StatePublisher,
        lock_factory: Callable[[Path, str], ProjectLock],
        journal_factory: Callable[[Path, str], RecoveryJournal],
        app_version: str = "dev",
    ) -> None:
        """Initialize ProjectService with injected persistence, clock, and state publisher."""
        self._repo = repository
        self._recents = recents
        self._clock = clock
        self._publisher = publisher
        self._lock_factory = lock_factory
        self._journal_factory = journal_factory
        self._app_version = app_version

        self._root: Optional[Path] = None
        self._manifest: Optional[Manifest] = None
        self._lock: Optional[ProjectLock] = None
        self._journal: Optional[RecoveryJournal] = None
        self._watcher: Optional[DeckWatcher] = None
        self._read_only: bool = False
        self._read_only_reason: Optional[str] = None
        self._missing_assets: Tuple[str, ...] = ()
        self.open_warnings: tuple[str, ...] = ()
        self._recovery_available: bool = False
        self._stale_lock_detected: bool = False

    @property
    def root(self) -> Optional[Path]:
        """Return the root directory of the currently open project, or None."""
        return self._root

    @property
    def manifest(self) -> Optional[Manifest]:
        """Return the manifest of the currently open project, or None."""
        return self._manifest

    @property
    def read_only(self) -> bool:
        """True when the open project was opened read-only (lock held elsewhere, etc.)."""
        return bool(self._read_only)

    @property
    def journal(self) -> Optional[RecoveryJournal]:
        """Return the recovery journal of the currently open project, or None."""
        return self._journal

    def _require_open(self) -> tuple[Path, Manifest]:
        """Ensure a project is open and return (root, manifest)."""
        if self._root is None or self._manifest is None:
            raise ValidationError(
                "NO_PROJECT_OPEN",
                "No project is currently open.",
            )
        return self._root, self._manifest

    def _require_writable(self) -> tuple[Path, Manifest]:
        """Ensure a project is open and not in read-only mode."""
        root, manifest = self._require_open()
        if self._read_only:
            raise ValidationError(
                "READ_ONLY_PROJECT",
                self._read_only_reason or "This project is open in read-only mode.",
            )
        return root, manifest

    def _save_current_manifest(self) -> None:
        """Save the active manifest to disk via the repository."""
        root, manifest = self._require_writable()
        self._repo.save_manifest(root, manifest)

    def _read_disk_sha(self, rel_path: str) -> Optional[str]:
        """Compute the SHA-256 of rel_path inside the open project, or None if missing."""
        if self._root is None:
            return None
        try:
            target = resolve_inside(self._root, rel_path)
        except ValidationError:
            return None
        if not target.is_file():
            return None
        try:
            return sha256_file(target)
        except OSError:
            return None

    def _read_disk_mtime(self, rel_path: str) -> Optional[float]:
        """Return the modification timestamp (mtime) of rel_path inside the open project, or None."""
        if self._root is None:
            return None
        try:
            target = resolve_inside(self._root, rel_path)
        except ValidationError:
            return None
        if not target.is_file():
            return None
        try:
            return target.stat().st_mtime
        except OSError:
            return None

    def _compute_pending_recovery(self) -> list[RecoveryCandidate]:
        """Query the journal for pending recovery candidates."""
        if self._journal is None:
            return []
        return self._journal.pending(
            self._read_disk_sha,
            stale_lock=self._stale_lock_detected,
            read_current_mtime=self._read_disk_mtime,
        )

    def pending_recovery_candidates(self) -> list[RecoveryCandidate]:
        """Return detailed pending recovery candidates with direction and timestamps."""
        if self._root is None or self._journal is None:
            return []
        return self._compute_pending_recovery()

    def _activate_loaded(self, loaded: LoadedProject, *, is_create: bool) -> OpenResult:
        """Bind lock, journal, recents, and view state for a newly loaded or created project."""
        if self._root is not None:
            self.close()

        root = loaded.root
        manifest = loaded.manifest
        lock = self._lock_factory(root, manifest.project_id)
        lock_res = lock.acquire()

        read_only = loaded.read_only
        read_only_reason = loaded.read_only_reason
        stale_detected = False

        if lock_res == LockResult.HELD_BY_LIVE:
            read_only = True
            read_only_reason = (
                "Another ReplSlide window appears to be editing this project."
            )
        elif lock_res == LockResult.STALE:
            lock.take_over()
            stale_detected = True

        journal = self._journal_factory(root / ".pw" / "journal", manifest.project_id)

        self._root = root
        self._manifest = manifest
        self._lock = lock if lock_res != LockResult.HELD_BY_LIVE else None
        self._journal = journal
        self._watcher = None
        self._read_only = read_only
        self._read_only_reason = read_only_reason
        self._missing_assets = loaded.missing_assets
        self._stale_lock_detected = stale_detected
        self.open_warnings = tuple(loaded.warnings)  # shown once by the window

        candidates = self._compute_pending_recovery()
        self._recovery_available = stale_detected or (len(candidates) > 0)

        try:
            if not read_only and not is_create:
                try:
                    self._repo.touch_last_opened(root)
                    manifest.last_opened_utc = self._clock.utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")
                except PersistenceError as exc:
                    # project.pw.json is read-only or held open by another program: open the
                    # project read-only and say why, rather than failing half-open (HPB-002).
                    read_only = True
                    read_only_reason = (
                        "ReplSlide can't write this project's file (project.pw.json): it is "
                        "read-only, or another program has it open. The project is open "
                        "read-only; close it and open it again once the file can be written."
                    )
                    logger.warning("Opening read-only: %s (%s)", exc.info.code, exc.info.detail)
                    self._read_only = True
                    self._read_only_reason = read_only_reason

            try:
                self._recents.add(str(root), manifest.name)
            except PersistenceError as exc:  # the recent-projects list is a convenience only
                logger.warning("Could not update recent projects: %s", exc.info.detail)
        except BaseException:
            self.close()  # never leave a half-open project holding the lock
            raise
        vs = self.view_state()
        self._publisher.publish(vs)
        return OpenResult(
            view=vs,
            lock=lock_res,
            recovery=tuple(candidates),
            read_only=read_only,
        )

    def create(self, spec: ProjectSpec) -> OpenResult:
        """Create a new project on disk, acquire its lock, update recents, and publish view state."""
        if spec.presentation_path:
            report = inspect_deck(Path(spec.presentation_path))
            if report.error is not None:
                raise ValidationError(
                    report.error.code,
                    report.error.safe_message,
                    recovery_action=report.error.recovery_action,
                    detail=report.error.detail,
                )
        loaded = self._repo.create(spec)
        return self._activate_loaded(loaded, is_create=True)

    def open(self, root: Path) -> OpenResult:
        """Open an existing project at root, handling live/stale locks and pending recovery."""
        loaded = self._repo.load(Path(root))
        return self._activate_loaded(loaded, is_create=False)

    def close(self) -> None:
        """Release the project lock if held and clear active project references; idempotent."""
        if self._lock is not None:
            try:
                self._lock.release()
            finally:
                self._lock = None
        self._watcher = None
        self._root = None
        self._manifest = None
        self._journal = None
        self._read_only = False
        self._read_only_reason = None
        self._missing_assets = ()
        self.open_warnings = ()
        self._recovery_available = False
        self._stale_lock_detected = False

    def attach_presentation(self, path: Path, mode: str) -> ProjectViewState:
        """Inspect and attach a PowerPoint deck in 'link' or 'copy' mode without modifying the original."""
        root, manifest = self._require_writable()
        if mode not in ("link", "copy"):
            raise ValidationError(
                "PRESENTATION_MODE_INVALID",
                f"Presentation mode must be 'link' or 'copy', not '{mode}'.",
                recovery_action="choose_another_file",
            )

        src = Path(path)
        report = inspect_deck(src)
        if report.error is not None:
            raise ValidationError(
                report.error.code,
                report.error.safe_message,
                recovery_action=report.error.recovery_action,
                detail=report.error.detail,
            )

        if mode == "copy":
            safe_name = validate_name(src.name, what="presentation filename")
            rel_dest = f"presentation/{safe_name}"
            dest_path = resolve_inside(root, rel_dest)
            try:
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest_path)
            except OSError as exc:
                raise PersistenceError(
                    "PRESENTATION_COPY_FAILED",
                    f"Could not copy {src.name} into the project.",
                    recovery_action="retry",
                    detail=str(exc),
                    cause=exc,
                ) from exc
            st = dest_path.stat()
            digest = sha256_file(dest_path)
            mtime_utc = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
            manifest.presentation = PresentationRef(
                mode="copy",
                path=rel_dest,
                sha256=digest,
                size_bytes=st.st_size,
                last_modified_utc=mtime_utc,
            )
        else:
            manifest.presentation = PresentationRef(
                mode="link",
                path=str(src.resolve()),
                sha256=report.fingerprint.sha256,
                size_bytes=report.size_bytes,
                last_modified_utc=report.mtime_utc,
            )

        self._watcher = None
        self._save_current_manifest()
        reloaded = self._repo.load(root)
        self._missing_assets = reloaded.missing_assets
        vs = self.view_state()
        self._publisher.publish(vs)
        return vs

    def attach_reference(self, path: Path, *, copy: bool = True) -> ReferenceRef:
        """Copy (or link) a reference file into the project, setting read-only and recording its hash."""
        root, manifest = self._require_writable()
        src = Path(path)
        if not src.is_file():
            raise ValidationError(
                "REFERENCE_MISSING",
                f"The reference file {src.name} was not found.",
                recovery_action="choose_another_file",
            )

        lang = _EXT_TO_LANGUAGE.get(src.suffix.lower(), "")

        if copy:
            safe_name = validate_name(src.name, what="reference filename")
            rel_dest = f"references/{safe_name}"
            dest_path = resolve_inside(root, rel_dest)
            try:
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                if dest_path.exists():
                    try:
                        os.chmod(dest_path, stat.S_IWRITE | stat.S_IREAD)
                    except OSError:
                        pass
                shutil.copy2(src, dest_path)
                try:
                    os.chmod(dest_path, stat.S_IREAD)
                except OSError:
                    pass
            except OSError as exc:
                raise PersistenceError(
                    "REFERENCE_COPY_FAILED",
                    f"Could not copy reference file {src.name}.",
                    recovery_action="retry",
                    detail=str(exc),
                    cause=exc,
                ) from exc
            digest = sha256_file(dest_path)
            ref = ReferenceRef(
                path=rel_dest,
                language=lang,
                sha256=digest,
                read_only=True,
                link=False,
            )
        else:
            digest = sha256_file(src)
            if is_within(root, src):
                rec_path = to_project_relative(root, src)
            else:
                rec_path = str(src.resolve())
            ref = ReferenceRef(
                path=rec_path,
                language=lang,
                sha256=digest,
                read_only=True,
                link=True,
            )

        manifest.references = [r for r in manifest.references if r.path != ref.path]
        manifest.references.append(ref)
        self._save_current_manifest()
        vs = self.view_state()
        self._publisher.publish(vs)
        return ref

    def presentation_changed_on_disk(self) -> bool:
        """Poll a lazily created DeckWatcher (in link mode) to report if the attached deck changed on disk."""
        _, manifest = self._require_open()
        pres = manifest.presentation
        if pres is None or pres.mode != "link" or not pres.path:
            return False

        deck_path = Path(pres.path)
        if self._watcher is None:
            if deck_path.is_file():
                st = deck_path.stat()
                if st.st_size != pres.size_bytes or sha256_file(deck_path) != pres.sha256:
                    # Changed since manifest was saved before watcher was created
                    base_fp = DeckFingerprint(
                        size_bytes=pres.size_bytes,
                        mtime_ns=0,
                        sha256=pres.sha256,
                    )
                else:
                    base_fp = DeckFingerprint(
                        size_bytes=st.st_size,
                        mtime_ns=st.st_mtime_ns,
                        sha256=pres.sha256,
                    )
            else:
                base_fp = DeckFingerprint(
                    size_bytes=pres.size_bytes,
                    mtime_ns=0,
                    sha256=pres.sha256,
                )
            self._watcher = DeckWatcher(deck_path, base_fp)

        change = self._watcher.poll()
        return change is not None

    def update_ui_state(self, ui: UiState) -> None:
        """Sanitize and persist the given UiState to the project manifest."""
        _, manifest = self._require_writable()
        manifest.ui = sanitize_ui(ui)
        self._save_current_manifest()
        vs = self.view_state()
        self._publisher.publish(vs)

    def settings_port(self) -> ProjectSettingsPort:
        """Return a ProjectSettingsPort backed by the active manifest's settings dictionary."""
        return _ManifestSettingsPort(self)

    def view_state(
        self,
        *,
        save_state: SaveState = SaveState.SAVED,
        dirty_count: int = 0,
    ) -> ProjectViewState:
        """Construct an immutable ProjectViewState representing current project state."""
        root, manifest = self._require_open()
        return ProjectViewState(
            name=manifest.name,
            path=str(root),
            save_state=save_state,
            dirty_count=dirty_count,
            recovery_available=self._recovery_available,
            missing_assets=self._missing_assets,
            read_only_reason=self._read_only_reason,
        )

    def recover(self, choice: str, *, only: Optional[Collection[str]] = None) -> list[str]:
        """Handle crash recovery: 'review', 'restore_all' (snapping current disk file first), or 'discard'.

        ``only`` restores just those files; the rest stay on offer."""
        root, _ = self._require_open()
        assert self._journal is not None

        if choice == "review":
            candidates = self._compute_pending_recovery()
            return [c.rel_path for c in candidates]

        if choice == "discard":
            self._require_writable()
            self._journal.discard()
            self._stale_lock_detected = False
            self._recovery_available = False
            vs = self.view_state()
            self._publisher.publish(vs)
            return []

        if choice == "restore_all":
            self._require_writable()
            candidates = self._compute_pending_recovery()
            left = [c for c in candidates if only is not None and c.rel_path not in only and c.reason != "file_newer_than_snapshot"]
            store = AtomicFileStore(root, backup_dir=".pw/backups")
            restored: list[str] = []
            for cand in candidates:
                if cand in left:
                    continue
                if cand.reason == "file_newer_than_snapshot":
                    if store.exists(cand.rel_path):
                        current_disk_text = store.read_text(cand.rel_path)
                        self._journal.snapshot(cand.rel_path, current_disk_text)
                    continue
                snap_text = self._journal.read_snapshot(cand.entry)
                if store.exists(cand.rel_path):
                    current_disk_text = store.read_text(cand.rel_path)
                    self._journal.snapshot(cand.rel_path, current_disk_text)
                store.write_text(cand.rel_path, snap_text, keep_backup=True)
                self._journal.snapshot(cand.rel_path, snap_text)
                restored.append(cand.rel_path)

            self._stale_lock_detected = False
            self._recovery_available = bool(left)
            reloaded = self._repo.load(root)
            self._missing_assets = reloaded.missing_assets
            vs = self.view_state()
            self._publisher.publish(vs)
            return restored

        raise ValidationError(
            "RECOVERY_CHOICE_INVALID",
            f"Unknown recovery choice '{choice}'.",
        )
