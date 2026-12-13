from __future__ import annotations

# NOTE: last_autosave_time() updates whenever a recovery snapshot or file autosave completes through clock.utc_now().
from datetime import datetime
import hashlib
import logging
from typing import Callable, Optional, Protocol, Tuple

from contracts.enums import SaveState
from contracts.errors import PersistenceError
from contracts.ports import Clock, Scheduler, StatePublisher, TimerHandle
from contracts.view_states import ProjectViewState
from infrastructure.persistence.journal import RecoveryJournal

logger = logging.getLogger(__name__)


class BufferProvider(Protocol):
    """Protocol implemented by the UI layer to provide current editor text and revision."""

    def get(self, rel_path: str) -> Tuple[str, int]: ...


class FileWriter(Protocol):
    """Protocol for writing editor buffers atomically to disk."""

    def write(self, rel_path: str, text: str) -> None: ...


class AutosaveService:
    """Service managing dirty buffer tracking, debounced recovery snapshots, and periodic file autosave."""

    def __init__(
        self,
        *,
        journal: RecoveryJournal,
        writer: FileWriter,
        provider: BufferProvider,
        scheduler: Scheduler,
        clock: Clock,
        publisher: StatePublisher,
        project_view: Callable[[SaveState, int], ProjectViewState],
        snapshot_debounce_s: float = 1.5,
        file_interval_s: float = 30.0,
        file_autosave: bool = True,
    ) -> None:
        """Initialize AutosaveService with injected timers, journal, writer, and buffer provider."""
        self._journal = journal
        self._writer = writer
        self._provider = provider
        self._scheduler = scheduler
        self._clock = clock
        self._publisher = publisher
        self._project_view = project_view
        self._snapshot_debounce_s = snapshot_debounce_s
        self._file_interval_s = file_interval_s
        self._file_autosave = file_autosave

        self._dirty_revisions: dict[str, int] = {}
        self._snapshot_revisions: dict[str, int] = {}
        self._failed_sticky: bool = False
        self.last_error: Optional[PersistenceError] = None  # why the latest save failed, for the UI
        self._last_autosave_utc: Optional[datetime] = None

        self._snapshot_timer: Optional[TimerHandle] = None
        self._file_timer: Optional[TimerHandle] = None
        self._last_published: Optional[tuple[SaveState, int]] = None
        self._disposed = False

    def _compute_save_state(self) -> SaveState:
        """Compute current SaveState according to priority: FAILED > UNSAVED > AUTOSAVED > SAVED."""
        if self._failed_sticky:
            return SaveState.FAILED
        if not self._dirty_revisions:
            return SaveState.SAVED
        for rel, rev in self._dirty_revisions.items():
            if self._snapshot_revisions.get(rel) != rev:
                return SaveState.UNSAVED
        return SaveState.AUTOSAVED

    def _publish_if_changed(self) -> None:
        """Publish ProjectViewState whenever (save_state, dirty_count) transitions."""
        state = self._compute_save_state()
        count = len(self._dirty_revisions)
        current = (state, count)
        if self._last_published != current:
            self._last_published = current
            self._publisher.publish(self._project_view(state, count))

    def _cancel_timers_if_clean(self) -> None:
        """Cancel any pending snapshot or file timers once no paths remain dirty."""
        if not self._dirty_revisions:
            if self._snapshot_timer is not None:
                self._snapshot_timer.cancel()
                self._snapshot_timer = None
            if self._file_timer is not None:
                self._file_timer.cancel()
                self._file_timer = None

    def _on_snapshot_timer(self) -> None:
        """Timer callback to write recovery snapshots for all currently dirty buffers."""
        self._snapshot_timer = None
        if self._disposed:
            return
        try:
            self.flush_snapshots()
        except PersistenceError as exc:
            # A timer callback must never raise into Qt (that is the crash dialog); the next
            # save reports the problem in plain words.
            logger.warning("Recovery snapshot failed: %s", exc.info.detail or exc.info.code)

    def _on_file_timer(self) -> None:
        """Timer callback to autosave all dirty files and re-arm only if files remain dirty."""
        self._file_timer = None
        if self._disposed or not self._dirty_revisions:
            return
        for rel in list(self._dirty_revisions.keys()):
            if self.save(rel):
                self._last_autosave_utc = self._clock.utc_now()
        if self._dirty_revisions and self._file_autosave:
            self._file_timer = self._scheduler.call_later(
                self._file_interval_s, self._on_file_timer
            )

    def buffer_changed(self, rel_path: str, revision: int) -> None:
        """Mark rel_path dirty at revision, re-arm snapshot debounce, and arm file autosave timer if needed."""
        if self._disposed:
            return
        self._dirty_revisions[rel_path] = revision

        if self._snapshot_timer is not None:
            self._snapshot_timer.cancel()
        self._snapshot_timer = self._scheduler.call_later(
            self._snapshot_debounce_s, self._on_snapshot_timer
        )

        if self._file_autosave and self._file_timer is None:
            self._file_timer = self._scheduler.call_later(
                self._file_interval_s, self._on_file_timer
            )

        self._publish_if_changed()

    def save(self, rel_path: str) -> bool:
        """Save rel_path via writer; clear dirty only if buffer revision did not advance during write."""
        text, rev_at_read = self._provider.get(rel_path)
        try:
            self._writer.write(rel_path, text)
        except PersistenceError as exc:
            self.last_error = exc
            self._failed_sticky = True
            self._dirty_revisions.setdefault(rel_path, rev_at_read)
            self._publish_if_changed()
            return False

        self._failed_sticky = False
        self.last_error = None
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()

        _, current_rev = self._provider.get(rel_path)
        latest_dirty_rev = self._dirty_revisions.get(rel_path, rev_at_read)
        if current_rev == rev_at_read and latest_dirty_rev == rev_at_read:
            self._journal.discard(rel_path)
            self._dirty_revisions.pop(rel_path, None)
            self._snapshot_revisions.pop(rel_path, None)
        else:
            self._journal.confirm_saved(rel_path, digest)
            self._dirty_revisions[rel_path] = max(current_rev, latest_dirty_rev)

        self._cancel_timers_if_clean()
        self._publish_if_changed()
        return True

    def save_all(self) -> bool:
        """Save all currently dirty buffers, returning True if all succeeded."""
        all_ok = True
        for rel in list(self._dirty_revisions.keys()):
            if not self.save(rel):
                all_ok = False
        self._cancel_timers_if_clean()
        self._publish_if_changed()
        return all_ok

    def discard_file(self, rel_path: str) -> None:
        """Forget rel_path entirely (deleted, trashed, or closed without saving).

        Without this a pending file-autosave tick would ask the provider for a buffer
        that no longer exists and write an empty file back to disk.
        """
        self._dirty_revisions.pop(rel_path, None)
        self._snapshot_revisions.pop(rel_path, None)
        self._cancel_timers_if_clean()
        self._publish_if_changed()

    def dispose(self) -> None:
        """Cancel every timer; the service must not touch disk after its project closes."""
        self._disposed = True
        for timer in (self._snapshot_timer, self._file_timer):
            if timer is not None:
                timer.cancel()
        self._snapshot_timer = None
        self._file_timer = None
        self._dirty_revisions.clear()
        self._snapshot_revisions.clear()

    def dirty_paths(self) -> list[str]:
        """Return the list of currently dirty project-relative file paths."""
        return list(self._dirty_revisions.keys())

    def is_dirty(self, rel_path: str) -> bool:
        """Return True if rel_path has unsaved in-memory edits."""
        return rel_path in self._dirty_revisions

    def save_state(self) -> SaveState:
        """Return the honest aggregate SaveState."""
        return self._compute_save_state()

    def last_autosave_time(self) -> Optional[datetime]:
        """Return the UTC timestamp of the most recent recovery snapshot or file autosave."""
        return self._last_autosave_utc

    def flush_snapshots(self) -> None:
        """Immediately snapshot every dirty buffer to the recovery journal."""
        if self._snapshot_timer is not None:
            self._snapshot_timer.cancel()
            self._snapshot_timer = None

        if not self._dirty_revisions:
            return

        for rel in list(self._dirty_revisions.keys()):
            text, rev = self._provider.get(rel)
            self._dirty_revisions[rel] = rev
            self._journal.snapshot(rel, text)
            self._snapshot_revisions[rel] = rev

        self._last_autosave_utc = self._clock.utc_now()
        self._publish_if_changed()

    def shutdown_decision(self, decision: str) -> bool:
        """Execute user shutdown choice ('save' | 'discard' | 'cancel'); return True if safe to close."""
        if decision == "cancel":
            return False

        if decision == "save":
            return self.save_all()

        if decision == "discard":
            self._dirty_revisions.clear()
            self._snapshot_revisions.clear()
            self._failed_sticky = False
            self._cancel_timers_if_clean()
            self._publish_if_changed()
            return True

        return False
