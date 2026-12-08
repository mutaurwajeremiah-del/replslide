"""Session recorder for Live Coding Time-Travel & Replay (P3-22). Qt-free.

Off by default; started per session from the UI. Records edit deltas (from the
controller's buffer updates) plus slide, run, checkpoint, whiteboard and manual chapter
markers to ``.pw/session_timeline.jsonl``. Events are buffered in memory and written in
batches (every ``flush_interval_s`` or ``max_batch`` events), so typing does no file I/O.

Privacy: only the lecturer's own code buffers and lecture events. Speaker/private notes are
not recorded at all. Nothing about students. Pausable and deletable.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Callable, Mapping, Optional

from domain.session_timeline import (
    Delta,
    Marker,
    SessionStart,
    Snap,
    compute_delta,
    encode,
    jsonl_lines,
    parse_text,
    without_session,
)

_log = logging.getLogger(__name__)
WHITEBOARD_MARK_GAP_S = 30.0


class RecorderState(str, Enum):
    OFF = "off"
    RECORDING = "recording"
    PAUSED = "paused"


@dataclass(frozen=True)
class RecordingViewState:
    state: RecorderState = RecorderState.OFF
    session_id: str = ""
    elapsed_s: float = 0.0
    events: int = 0
    write_error: str = ""


class SessionRecorder:
    def __init__(
        self,
        store,
        clock,
        scheduler,
        publish: Callable[[object], None] = lambda _s: None,
        *,
        flush_interval_s: float = 1.0,
        max_batch: int = 200,
        now_iso: Callable[[], str] = lambda: datetime.now().astimezone().isoformat(timespec="seconds"),
    ) -> None:
        self.store = store
        self._clock = clock
        self._scheduler = scheduler
        self._publish = publish
        self._flush_interval = flush_interval_s
        self._max_batch = max_batch
        self._now_iso = now_iso
        self._state = RecorderState.OFF
        self._session = ""
        self._t0 = 0.0
        self._pending: list[str] = []
        self._known: set[str] = set()
        self._events = 0
        self._timer = None
        self._error = ""
        self._last_slide = 0
        self._last_run = ""
        self._last_board = -1e9

    # ------------------------------------------------------------------ state
    @property
    def state(self) -> RecorderState:
        return self._state

    @property
    def session_id(self) -> str:
        return self._session

    def view_state(self) -> RecordingViewState:
        el = self._t() if self._state is not RecorderState.OFF else 0.0
        return RecordingViewState(self._state, self._session, el, self._events, self._error)

    def _t(self) -> float:
        return max(0.0, self._clock.monotonic() - self._t0)

    def _emit(self, ev) -> None:
        self._pending.append(encode(ev))
        self._events += 1
        if len(self._pending) >= self._max_batch:
            self.flush()

    def _announce(self) -> None:
        self._publish(self.view_state())

    # ------------------------------------------------------------------ lifecycle
    def start(self, open_buffers: Mapping[str, str] = {}) -> str:  # noqa: B006 - read-only default
        if self._state is not RecorderState.OFF:
            return self._session
        self._session = uuid.uuid4().hex[:12]
        self._t0 = self._clock.monotonic()
        self._events = 0
        self._known = set()
        self._error = ""
        self._state = RecorderState.RECORDING
        self._emit(SessionStart(self._session, self._now_iso()))
        for f, text in open_buffers.items():
            self._emit(Snap(0.0, f, text))
            self._known.add(f)
        self.flush()
        self._schedule()
        self._announce()
        return self._session

    def pause(self) -> None:
        if self._state is RecorderState.RECORDING:
            self._emit(Marker(self._t(), "pause", "Recording paused"))
            self._state = RecorderState.PAUSED
            self._known = set()  # edits made while paused are not recorded: re-snapshot on resume
            self.flush()
            self._announce()

    def resume(self) -> None:
        if self._state is RecorderState.PAUSED:
            self._state = RecorderState.RECORDING
            self._emit(Marker(self._t(), "resume", "Recording resumed"))
            self._schedule()
            self._announce()

    def stop(self) -> None:
        if self._state is RecorderState.OFF:
            return
        self._emit(Marker(self._t(), "stop", "Recording stopped"))
        self.flush()
        self._cancel_timer()
        self._state = RecorderState.OFF
        self._announce()

    def delete_session(self, session_id: Optional[str] = None) -> bool:
        """Delete one session's recording (the current one by default) from the file."""
        sid = session_id or self._session
        if not sid:
            return False
        if sid == self._session and self._state is not RecorderState.OFF:
            self._pending.clear()
            self._cancel_timer()
            self._state = RecorderState.OFF
        lines = jsonl_lines(self.store.read_text())
        kept = without_session(lines, sid)
        self.store.rewrite(kept)
        if sid == self._session:
            self._session = ""
            self._events = 0
        self._announce()
        return True

    def sessions(self):
        return parse_text(self.store.read_text())

    # ------------------------------------------------------------------ capture
    def on_buffer_change(self, file: str, old: str, new: str) -> None:
        """Hot path (every keystroke): pure string work + an in-memory append."""
        if self._state is not RecorderState.RECORDING:
            return
        t = self._t()
        if file not in self._known:
            self._emit(Snap(t, file, old))
            self._known.add(file)
        d = compute_delta(old, new)
        if d is not None:
            self._emit(Delta(t, file, d[0], d[1], d[2]))

    def mark(self, kind: str, label: str) -> bool:
        if self._state is not RecorderState.RECORDING:
            return False
        self._emit(Marker(self._t(), kind, label))
        if kind == "chapter":
            self.flush()
        return True

    def on_slide(self, index: int, title: str = "") -> None:
        if index and index != self._last_slide:
            self._last_slide = index
            self.mark("slide", f"Slide {index}" + (f": {title}" if title else ""))

    def on_run(self, run_id: str, label: str) -> None:
        if run_id and run_id != self._last_run:
            self._last_run = run_id
            self.mark("run", label or "Run")

    def on_whiteboard(self) -> None:
        t = self._t()
        if t - self._last_board >= WHITEBOARD_MARK_GAP_S:
            if self.mark("whiteboard", "Whiteboard"):
                self._last_board = t

    # ------------------------------------------------------------------ writing
    def flush(self) -> int:
        if not self._pending:
            return 0
        batch, self._pending = self._pending, []
        try:
            n = self.store.append_lines(batch)
            self._error = ""
            return n
        except OSError as exc:
            _log.warning("session timeline write failed", exc_info=True)
            self._error = str(exc)
            self._pending = batch[-5000:] + self._pending  # keep a bounded backlog for a retry
            self._announce()
            return 0

    def _schedule(self) -> None:
        self._cancel_timer()
        if self._scheduler is None:
            return

        def tick() -> None:
            self._timer = None
            if self._state is RecorderState.OFF:
                return
            self.flush()
            self._announce()
            if self._state is RecorderState.RECORDING:
                self._schedule()

        self._timer = self._scheduler.call_later(self._flush_interval, tick)

    def _cancel_timer(self) -> None:
        if self._timer is not None:
            try:
                self._timer.cancel()
            except Exception:
                _log.debug("timer cancel failed", exc_info=True)
            self._timer = None
