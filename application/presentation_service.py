from __future__ import annotations

import hashlib
import logging
import threading
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Mapping, Optional, Tuple

from application.backend_selector import plan_mode_switch
from application.keep_awake import KeepAwake
from application.presenter_timer import PresenterTimer
from contracts.enums import (
    BackendMode,
    BlankKind,
    CapabilityName,
    CapabilityStatus,
    SessionState,
    TimerMode,
    WindowMode,
)
from contracts.errors import AppError, ComBackendError, ErrorInfo, ErrorClass, ValidationError
from contracts.ports import Clock, Scheduler, StatePublisher, TimerHandle
from contracts.view_states import (
    Capability,
    PresentationViewState,
    SlideSummary,
)
from domain.presentation_state import (
    NavOutcome,
    NavSnapshot,
    NavigationGate,
    SessionEvent,
    SessionMachine,
    classify_navigation,
    step_moves,
)
from infrastructure.powerpoint.aligned_window import (
    capture_window_image,
    child_window_matches,
    child_window_rect,
    embed_child_window,
    place_aligned_window,
    release_child_window,
)
from infrastructure.powerpoint.backend import DeckInfo, PresentationBackend
from infrastructure.powerpoint.static_backend import extract_pptx_slides_stdlib

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PresentationSettings:
    """Presentation runtime settings read from SettingsStore."""

    prevent_sleep: bool = True
    clicker_mode_default: bool = False
    timer_mode: TimerMode = TimerMode.ELAPSED
    timer_target_min: Optional[float] = None


class PresentationService:
    """Orchestrates presentation deck loading, slide show control, polling, timer, and stills."""

    def __init__(
        self,
        *,
        backend: Optional[PresentationBackend],
        clock: Clock,
        scheduler: Scheduler,
        publisher: StatePublisher,
        keep_awake: Optional[KeepAwake] = None,
        deck_changed_probe: Callable[[], bool] = lambda: False,
        on_slide_changed: Callable[[int], None] = lambda _slide: None,
        poll_interval_s: float = 0.15,
    ) -> None:
        self._backend = backend
        self._clock = clock
        self._scheduler = scheduler
        self._publisher = publisher
        self._keep_awake = keep_awake or KeepAwake()
        self._deck_changed_probe = deck_changed_probe
        self._on_slide_changed = on_slide_changed
        self._poll_interval_s = max(0.05, float(poll_interval_s))

        self._machine = SessionMachine(SessionState.CLOSED)
        self._gate = NavigationGate(clock, timeout_s=1.5)
        self._timer = PresenterTimer(clock)

        self._deck_path: Optional[Path] = None
        self._cache_dir: Optional[Path] = None
        self._deck_info: Optional[DeckInfo] = None
        self._slides: Tuple[SlideSummary, ...] = ()
        self._snap: Optional[NavSnapshot] = None
        self._window_mode: WindowMode = WindowMode.SEPARATE
        self._blank: BlankKind = BlankKind.NONE
        self._no_response: bool = False
        self._powerpoint_busy: bool = False
        self._clicker_mode: bool = False
        self._prevent_sleep: bool = True
        self._deck_changed: bool = False
        self._ended_outside_on_slide: int = 0
        self._poll_handle: Optional[TimerHandle] = None
        self._last_notified_slide: int = 0
        self._last_embed: Optional[Tuple[int, int, int, int, int, int]] = None
        self._embed_retries: int = 0
        self._embed_size_fixes: int = 0
        # Bumped by every open and close, so a background open that finishes after the
        # deck was closed or replaced is thrown away instead of overwriting newer state.
        self._open_gen: int = 0
        #: how a background open is started (a daemon thread; tests pass a runner)
        self.background_runner: Optional[Callable[[Callable[[], None]], None]] = None

    @property
    def backend(self) -> Optional[PresentationBackend]:
        """Return currently bound PresentationBackend, if any."""
        return self._backend

    @property
    def deck_path(self) -> Optional[Path]:
        """Return currently opened deck Path, if any."""
        return self._deck_path

    def apply_settings(self, settings: PresentationSettings) -> None:
        """Update timer, sleep-prevention, and default clicker settings."""
        self._prevent_sleep = bool(settings.prevent_sleep)
        self._timer.set_mode(TimerMode(settings.timer_mode))
        target_s = (
            float(settings.timer_target_min) * 60.0
            if settings.timer_target_min is not None and settings.timer_target_min > 0
            else None
        )
        self._timer.set_target(target_s)
        if self._machine.state is not SessionState.RUNNING:
            self._clicker_mode = bool(settings.clicker_mode_default)
        elif self._prevent_sleep:
            self._keep_awake.acquire()
        else:
            self._keep_awake.release()
        self._publish()

    def set_backend(self, backend: Optional[PresentationBackend]) -> None:
        """Swap active backend cleanly, preserving slide position when possible."""
        current_view = self.view_state()
        saved_deck = self._deck_path
        saved_cache = self._cache_dir
        was_running = self._machine.state is SessionState.RUNNING
        self.close_deck()
        if self._backend is not None and self._backend is not backend:
            try:
                self._backend.shutdown()
            except Exception as exc:
                logger.debug("Previous backend shutdown error: %s", exc)
        self._backend = backend
        if saved_deck is not None and backend is not None and saved_deck.is_file():
            plan = plan_mode_switch(current_view, backend.mode)
            self.open_deck(saved_deck, cache_dir=saved_cache)
            if plan.slide_index > 1 and self._machine.state is SessionState.READY:
                self.goto_slide(plan.slide_index)
            if was_running and self._machine.state is SessionState.READY:
                self.start_show(from_current=True, windowed=True)
        else:
            self._publish()

    def open_deck(self, path: Path, *, cache_dir: Optional[Path] = None) -> PresentationViewState:
        """Open a presentation deck read-only, extract summaries & thumbnails, and publish READY."""
        self.close_deck()
        self._open_gen += 1
        target = Path(path)
        self._deck_path = target
        self._cache_dir = cache_dir

        if self._backend is None:
            # Even with no backend, try stdlib outline metadata for clear UI state
            try:
                _, std_slides = extract_pptx_slides_stdlib(target)
                self._slides = std_slides
            except Exception:
                self._slides = ()
            self._publish()
            return self.view_state()

        self._machine.fire(SessionEvent.OPEN_REQUESTED)
        self._publish()

        try:
            info = self._backend.open_deck(target)
            self._deck_info = info
            self._slides = self._build_slide_summaries(target, info, cache_dir)
            self._snap = NavSnapshot(
                slide=1 if info.slide_count > 0 else 0,
                slide_count=info.slide_count,
                click_index=0 if self._supports(CapabilityName.STEP_COUNT) else None,
                click_count=None,
                running=False,
                end_of_show=False,
            )
            self._window_mode = self._compute_ready_window_mode()
            self._blank = BlankKind.NONE
            self._no_response = False
            self._powerpoint_busy = False
            self._last_notified_slide = self._snap.slide
            self._machine.fire(SessionEvent.OPENED)
            # In static/stills modes, render slide 1 still immediately if supported
            self._ensure_current_still()
        except AppError as exc:
            self._machine.fire(SessionEvent.FAULT, error=exc.info)
        except Exception as exc:
            err = ErrorInfo(
                error_class=ErrorClass.INTERNAL,
                code="OPEN_DECK_FAILED",
                safe_message=f"Could not open '{target.name}'.",
                recovery_action="retry",
                detail=repr(exc),
            )
            self._machine.fire(SessionEvent.FAULT, error=err)

        self._publish()
        return self.view_state()

    def open_deck_in_background(
        self,
        path: Path,
        *,
        cache_dir: Optional[Path] = None,
        on_done: Callable[[PresentationViewState], None] = lambda _st: None,
        run: Optional[Callable[[Callable[[], None]], None]] = None,
    ) -> PresentationViewState:
        """Open a deck without blocking the caller's (UI) thread.

        PowerPoint can take seconds to open a deck (far longer on a cold start). The open and
        the slide read run on a background thread while the state is OPENING; the result is
        applied on the scheduler's thread, then ``on_done`` runs there. A deck closed or
        replaced before that point is discarded, and ``on_done`` is not called for it.
        """
        self.close_deck()
        backend = self._backend
        if backend is None:
            st = self.open_deck(path, cache_dir=cache_dir)
            on_done(st)
            return st
        self._open_gen += 1
        gen = self._open_gen
        target = Path(path)
        self._deck_path = target
        self._cache_dir = cache_dir
        self._machine.fire(SessionEvent.OPEN_REQUESTED)
        self._publish()

        def work() -> None:
            info: Optional[DeckInfo] = None
            slides: Tuple[SlideSummary, ...] = ()
            error: Optional[ErrorInfo] = None
            try:
                info = backend.open_deck(target)
                slides = self._build_slide_summaries(target, info, cache_dir, backend=backend)
            except AppError as exc:
                error = exc.info
            except Exception as exc:
                error = ErrorInfo(
                    error_class=ErrorClass.INTERNAL,
                    code="OPEN_DECK_FAILED",
                    safe_message=f"Could not open '{target.name}'.",
                    recovery_action="retry",
                    detail=repr(exc),
                )
            self._scheduler.call_later(0.0, lambda: finish(info, slides, error))

        def finish(info: Optional[DeckInfo], slides: Tuple[SlideSummary, ...], error: Optional[ErrorInfo]) -> None:
            if gen != self._open_gen or self._backend is not backend or self._machine.state is not SessionState.OPENING:
                # Closed or replaced while opening. If nothing newer is using this backend,
                # don't leave the deck open in a hidden PowerPoint.
                if info is not None and self._backend is backend and self._machine.state in (
                    SessionState.CLOSED,
                    SessionState.ERROR,
                ):
                    try:
                        backend.close_deck()
                    except Exception as exc:
                        logger.debug("close after a cancelled open ignored: %s", exc)
                return
            if error is not None or info is None:
                self._machine.fire(SessionEvent.FAULT, error=error)
                self._publish()
                on_done(self.view_state())
                return
            try:
                self._deck_info = info
                self._slides = slides
                self._snap = NavSnapshot(
                    slide=1 if info.slide_count > 0 else 0,
                    slide_count=info.slide_count,
                    click_index=0 if self._supports(CapabilityName.STEP_COUNT) else None,
                    click_count=None,
                    running=False,
                    end_of_show=False,
                )
                self._window_mode = self._compute_ready_window_mode()
                self._blank = BlankKind.NONE
                self._no_response = False
                self._last_notified_slide = self._snap.slide
                self._machine.fire(SessionEvent.OPENED)
                self._ensure_current_still()
            except AppError as exc:
                self._machine.fire(SessionEvent.FAULT, error=exc.info)
            except Exception as exc:
                self._machine.fire(
                    SessionEvent.FAULT,
                    error=ErrorInfo(
                        error_class=ErrorClass.INTERNAL,
                        code="OPEN_DECK_FAILED",
                        safe_message=f"Could not open '{target.name}'.",
                        recovery_action="retry",
                        detail=repr(exc),
                    ),
                )
            self._publish()
            on_done(self.view_state())

        run = run or self.background_runner
        if run is None:
            threading.Thread(target=work, name="deck-open", daemon=True).start()
        else:
            run(work)
        return self.view_state()

    def start_show(
        self,
        *,
        from_current: bool = False,
        windowed: bool = True,
    ) -> PresentationViewState:
        """Start the slide show from slide 1 or the current slide."""
        if self._backend is None or self._machine.state is not SessionState.READY:
            return self.view_state()
        self._ended_outside_on_slide = 0

        start_slide: Optional[int] = None
        if from_current and self._snap is not None and self._snap.slide > 0:
            start_slide = self._snap.slide

        try:
            show_info = self._backend.start_show(from_slide=start_slide, windowed=windowed)
            self._machine.fire(SessionEvent.STARTED)
            if self._backend.mode is BackendMode.COM_LIVE:
                if windowed and show_info.window_handle:
                    self._window_mode = WindowMode.ALIGNED
                else:
                    self._window_mode = WindowMode.SEPARATE
            else:
                self._window_mode = WindowMode.IN_PANE_STILLS

            try:
                self._snap = self._backend.read_state()
            except ComBackendError as busy:
                if busy.info.code != "COM_BUSY":
                    raise
                # PowerPoint is still settling (the show was just re-parented): assume the
                # requested start position; the next poll reads the real one.
                logger.info("PowerPoint busy right after starting the show; polling again.")
                count = self._snap.slide_count if self._snap is not None else 0
                self._snap = NavSnapshot(
                    slide=start_slide or 1,
                    slide_count=show_info.slide_count or count,
                    click_index=None,
                    click_count=None,
                    running=True,
                    end_of_show=False,
                )
            self._blank = BlankKind.NONE
            self._no_response = False
            if self._prevent_sleep:
                self._keep_awake.acquire()
            self._timer.start()
            self._ensure_current_still()
            self._notify_slide_if_changed()
            self._arm_poll()
        except AppError as exc:
            self._machine.fire(SessionEvent.FAULT, error=exc.info)
        except Exception as exc:
            err = ErrorInfo(
                error_class=ErrorClass.COM_BACKEND,
                code="START_SHOW_FAILED",
                safe_message="Could not start the slide show.",
                recovery_action="retry",
                detail=repr(exc),
            )
            self._machine.fire(SessionEvent.FAULT, error=err)

        self._publish()
        return self.view_state()

    def next_step(self) -> Optional[NavOutcome]:
        """Advance one animation build or slide, coalesced via NavigationGate."""
        return self._navigate("next")

    def previous_step(self) -> Optional[NavOutcome]:
        """Move back one animation build or slide, coalesced via NavigationGate."""
        return self._navigate("previous")

    def _navigate(self, direction: str) -> Optional[NavOutcome]:
        if self._backend is None:
            return None
        if self._machine.state is SessionState.READY and self._backend.mode is not BackendMode.COM_LIVE:
            # Allow browsing static slides in READY state as well as RUNNING
            before = self._backend.read_state()
            if direction == "next":
                self._backend.next()
            else:
                self._backend.previous()
            after = self._backend.read_state()
            self._snap = after
            self._ensure_current_still()
            self._notify_slide_if_changed()
            self._publish()
            return classify_navigation(direction, before, after)

        if (
            self._machine.state is SessionState.READY
            and self._backend.mode is BackendMode.COM_LIVE
            and self._snap is not None
            and self._snap.slide_count > 0
        ):
            # Before Present: browse whole slides on the stage so Next/Prev never
            # feel dead; "Present from current" then starts where the user is.
            before = self._snap
            target = before.slide + (1 if direction == "next" else -1)
            if not 1 <= target <= before.slide_count:
                return None
            self.goto_slide(target)
            return classify_navigation(direction, before, self._snap or before)

        if self._machine.state is not SessionState.RUNNING:
            return None
        if (
            direction == "next"
            and self._backend.mode is BackendMode.COM_LIVE
            and self._snap is not None
            and self._snap.end_of_show
        ):
            # On PowerPoint's black "end of slide show" screen: close the show ourselves.
            # Letting PowerPoint exit on its own tears down the windowless deck (and often
            # the whole automation instance), which made the next Present time out.
            self.end_show()
            return NavOutcome.SHOW_GONE
        if not self._gate.begin():
            return None

        try:
            before = self._snap or self._backend.read_state()
            if direction == "next":
                self._backend.next()
            else:
                self._backend.previous()
            after = self._backend.read_state()
            outcome = classify_navigation(direction, before, after)
            self._snap = after
            if not after.running:
                self._stop_runtime_resources()
                self._machine.fire(SessionEvent.END_SHOW)
                self._machine.fire(SessionEvent.SHOW_CLOSED)
                self._window_mode = self._compute_ready_window_mode()
                self._blank = BlankKind.NONE
                self._no_response = False
                self._publish()
                return outcome
            self._no_response = outcome is NavOutcome.NO_RESPONSE
            self._blank = BlankKind.NONE
            self._ensure_current_still()
            self._notify_slide_if_changed()
            self._publish()
            return outcome
        except ComBackendError as exc:
            self._handle_backend_loss(exc)
            return NavOutcome.SHOW_GONE
        except AppError as exc:
            self._machine.fire(SessionEvent.FAULT, error=exc.info)
            self._stop_runtime_resources()
            self._publish()
            return NavOutcome.SHOW_GONE
        finally:
            self._gate.complete()

    def goto_step(self, step: int) -> bool:
        """P3-29: jump to build step ``step`` (0 = slide start) of the current slide.

        COM_LIVE uses ``SlideShowView.GotoClick`` when the backend offers ``goto_click``;
        every other backend (and COM as a fallback) walks single steps, stopping if the slide
        changes. Returns True when the requested step was reached."""
        snap = self._snap
        if self._backend is None or snap is None:
            return False
        slide = snap.slide
        direction, n = step_moves(snap.click_index, step, snap.click_count)
        if not direction:
            return snap.click_index == step
        goto_click = getattr(self._backend, "goto_click", None)
        if callable(goto_click) and self._machine.state is SessionState.RUNNING:
            try:
                goto_click(int(step))
                self._snap = self._backend.read_state()
                self._publish()
                return self._snap.slide == slide and self._snap.click_index == step
            except ComBackendError as exc:
                self._handle_backend_loss(exc)
                return False
            except Exception:
                logger.debug("goto_click failed; walking steps instead", exc_info=True)
        for _ in range(n):
            self._navigate(direction)
            cur = self._snap
            if cur is None or cur.slide != slide:
                return False
        return self._snap is not None and self._snap.click_index == step

    def goto_slide(self, slide: int) -> None:
        """Jump directly to 1-based slide index."""
        if self._backend is None or self._machine.state not in (
            SessionState.READY,
            SessionState.RUNNING,
        ):
            return
        try:
            self._backend.goto(int(slide))
            if self._machine.state is SessionState.RUNNING or self._backend.mode is not BackendMode.COM_LIVE:
                self._snap = self._backend.read_state()
            elif self._snap is not None:
                clamped = max(1, min(int(slide), self._snap.slide_count))
                self._snap = replace(self._snap, slide=clamped, click_index=0)
            self._no_response = False
            self._ensure_current_still()
            self._notify_slide_if_changed()
            self._publish()
        except ComBackendError as exc:
            self._handle_backend_loss(exc)

    def first_slide(self) -> None:
        """Jump to slide 1."""
        self.goto_slide(1)

    def last_slide(self) -> None:
        """Jump to final slide."""
        if self._snap is not None and self._snap.slide_count > 0:
            self.goto_slide(self._snap.slide_count)

    def set_blank(self, kind: BlankKind) -> None:
        """Set or toggle blank screen state."""
        if self._backend is None or self._machine.state is not SessionState.RUNNING:
            return
        target = BlankKind.NONE if self._blank is kind else kind
        try:
            self._backend.set_blank(target)
            self._blank = target
            self._publish()
        except ComBackendError as exc:
            self._handle_backend_loss(exc)

    def set_clicker_mode(self, enabled: bool) -> None:
        """Enable or disable clicker key interception."""
        self._clicker_mode = bool(enabled)
        self._publish()

    def toggle_clicker_mode(self) -> bool:
        """Toggle clicker key interception."""
        self.set_clicker_mode(not self._clicker_mode)
        return self._clicker_mode

    def toggle_timer(self) -> None:
        """Start or pause presenter timer."""
        self._timer.toggle()
        self._publish()

    def reset_timer(self) -> None:
        """Zero and pause presenter timer."""
        self._timer.reset()
        self._publish()

    def end_show(self) -> PresentationViewState:
        """Exit active slide show cleanly and return session to READY."""
        if self._backend is None or self._machine.state is not SessionState.RUNNING:
            return self.view_state()
        self._stop_runtime_resources()
        self._machine.fire(SessionEvent.END_SHOW)
        try:
            self._backend.end_show()
        except Exception as exc:
            logger.debug("end_show backend call ignored: %s", exc)
        self._machine.fire(SessionEvent.SHOW_CLOSED)
        if self._snap is not None:
            self._snap = replace(self._snap, running=False, end_of_show=False)
        self._blank = BlankKind.NONE
        self._no_response = False
        self._powerpoint_busy = False
        self._window_mode = self._compute_ready_window_mode()
        self._publish()
        return self.view_state()

    def retry(self) -> PresentationViewState:
        """Recover from ERROR state by reloading the current deck."""
        if self._machine.state is SessionState.ERROR:
            self._machine.fire(SessionEvent.RETRY)
        if self._deck_path is not None and self._deck_path.is_file():
            return self.open_deck(self._deck_path, cache_dir=self._cache_dir)
        self._publish()
        return self.view_state()

    def reload_deck(self) -> PresentationViewState:
        """Reload current deck from disk, preserving current slide index when possible."""
        saved_path = self._deck_path
        saved_cache = self._cache_dir
        saved_slide = self._snap.slide if self._snap is not None else 1
        if saved_path is None:
            return self.view_state()
        self.open_deck(saved_path, cache_dir=saved_cache)
        self._deck_changed = False
        if saved_slide > 1 and self._machine.state is SessionState.READY:
            self.goto_slide(saved_slide)
        return self.view_state()

    def close_deck(self) -> None:
        """Idempotently stop any running show and close the loaded presentation."""
        self._stop_runtime_resources()
        self._open_gen += 1
        if self._machine.state is SessionState.OPENING:
            # A background open is still running; it sees the newer generation and
            # closes the deck itself, so nothing here waits for PowerPoint.
            self._machine.fire(SessionEvent.CLOSE_DECK)
            self._machine.fire(SessionEvent.CLOSED)
        elif self._machine.state in (SessionState.READY, SessionState.RUNNING):
            self._machine.fire(SessionEvent.CLOSE_DECK)
            if self._backend is not None:
                try:
                    self._backend.close_deck()
                except Exception as exc:
                    logger.debug("close_deck ignored: %s", exc)
            self._machine.fire(SessionEvent.CLOSED)
        elif self._machine.state is SessionState.ERROR:
            self._machine.fire(SessionEvent.CLOSED)

        self._deck_path = None
        self._deck_info = None
        self._slides = ()
        self._snap = None
        self._blank = BlankKind.NONE
        self._no_response = False
        self._powerpoint_busy = False
        self._deck_changed = False
        self._last_notified_slide = 0
        self._publish()

    def window_handle(self) -> Optional[int]:
        """Return live native slideshow HWND if running in COM_LIVE aligned/separate mode."""
        if self._backend is None or self._machine.state is not SessionState.RUNNING:
            return None
        return self._backend.window_handle()

    def align_external_window(self, x: int, y: int, width: int, height: int) -> bool:
        """Align external PowerPoint slideshow window to physical screen coordinates."""
        hwnd = self.window_handle()
        if not hwnd or self._window_mode is not WindowMode.ALIGNED:
            return False
        return place_aligned_window(hwnd, x, y, width, height)

    def embed_external_window(
        self, parent_hwnd: int, x: int, y: int, width: int, height: int
    ) -> bool:
        """Show the live slide show inside a ReplSlide pane (``parent_hwnd``) as a child window.

        Identical requests are skipped: the Stage re-announces its box on every state update,
        and re-placing the window each time is part of what made it flicker."""
        hwnd = self.window_handle()
        if not hwnd or self._window_mode is not WindowMode.ALIGNED:
            self._last_embed = None
            return False
        key = (int(hwnd), int(parent_hwnd), int(x), int(y), max(1, int(width)), max(1, int(height)))
        if key == self._last_embed:
            # Skip only while the window really is still there (PowerPoint can move itself
            # back after an embed). Give up re-checking after a few corrections that did not
            # stick, so a window that cannot take the exact size does not flicker.
            if self._embed_retries >= 3 or child_window_matches(*key):
                return True
            self._embed_retries += 1
        else:
            self._embed_retries = 0
        ok = embed_child_window(hwnd, parent_hwnd, x, y, width, height)
        self._last_embed = key if ok else None
        self._embed_size_fixes = 0
        return ok

    def _keep_embedded_show_in_place(self) -> None:
        """Put the embedded show back where the Stage placed it if PowerPoint moved it.

        In the first second of a windowed show PowerPoint re-centres its window on the
        *screen*; as a child window that lands it far inside its box, so on a 1920x1080
        laptop the Stage showed black with the slide's corner at the bottom right (live
        check 2026-12-10). The embed retries were spent before PowerPoint settled and
        nothing checked again. A moved window is always put back; a size it refuses is
        retried only a few times, so it can't flicker."""
        key = self._last_embed
        if key is None or self._window_mode is not WindowMode.ALIGNED:
            return
        hwnd, parent, x, y, width, height = key
        actual = child_window_rect(hwnd, parent)
        if actual is None:
            return  # hidden or no longer ours: the next embed request handles it
        ax, ay, aw, ah = actual
        moved = (ax, ay) != (x, y)
        resized = abs(aw - width) > 2 or abs(ah - height) > 2
        if not moved and not resized:
            return
        if not moved and self._embed_size_fixes >= 3:
            return
        if resized:
            self._embed_size_fixes += 1
        logger.info("Live show moved to %s inside the Stage; putting it back at %s.", actual, (x, y, width, height))
        embed_child_window(hwnd, parent, x, y, width, height)

    def preview_path(self, slide: int) -> Optional[str]:
        """A 640x360 PNG of 1-based ``slide`` for previews, exported on first use and cached.

        Reuses the sorter thumbnails; decks past the eagerly exported first 24 get theirs here.
        Call on the UI thread only (it may go through the backend's COM worker)."""
        if not (1 <= slide <= len(self._slides)):
            return None
        cur = self._slides[slide - 1]
        if cur.thumbnail_path and Path(cur.thumbnail_path).is_file():
            return cur.thumbnail_path
        if (
            self._backend is None
            or self._cache_dir is None
            or self._deck_path is None
            or not self._supports(CapabilityName.SLIDE_THUMBNAILS)
        ):
            return None
        deck_key = hashlib.sha256(str(self._deck_path.resolve()).encode("utf-8")).hexdigest()[:12]
        dest = self._cache_dir / "thumbs" / deck_key / f"slide_{slide:03d}.png"
        try:
            if not dest.is_file():
                self._backend.thumbnail(slide, 640, 360, dest)
        except Exception as exc:
            logger.debug("Preview export skipped for slide %d: %s", slide, exc)
            return None
        if not dest.is_file():
            return None
        mutable = list(self._slides)
        mutable[slide - 1] = replace(cur, thumbnail_path=str(dest))
        self._slides = tuple(mutable)
        return str(dest)

    def release_external_window(self) -> None:
        """Hand an embedded slide show back to the desktop (before ReplSlide windows close)."""
        hwnd = self.window_handle()
        if not hwnd:
            # A show that ended outside ReplSlide leaves PowerPoint's frame in our host.
            parked = getattr(self._backend, "parked_window_handle", None)
            hwnd = parked() if callable(parked) else None
        self._last_embed = None
        if isinstance(hwnd, int) and hwnd:
            release_child_window(hwnd)

    def capture_live_frame(self) -> Optional[Tuple[int, int, bytes]]:
        """(width, height, BGRA) of exactly what the live slide show shows, builds included."""
        hwnd = self.window_handle()
        if not hwnd or self._window_mode is not WindowMode.ALIGNED:
            return None
        return capture_window_image(hwnd)

    def reconcile_tick(self) -> None:
        """Poll backend state while RUNNING and check external deck modifications."""
        try:
            # The watcher reports a change once; the next poll says "nothing new". Keep the
            # flag until the deck is reloaded or closed, or the Reload button only flashed for
            # one poll (live check 2026-12-10).
            if bool(self._deck_changed_probe()) and not self._deck_changed:
                self._deck_changed = True
                self._publish()
        except Exception as exc:
            logger.debug("Deck change poll ignored: %s", exc)

        if self._backend is None or self._machine.state is not SessionState.RUNNING:
            return
        try:
            latest = self._backend.read_state()
            if self._powerpoint_busy:
                self._powerpoint_busy = False
                logger.info("PowerPoint responded again; resuming normal polling.")
            if self._no_response:
                self._no_response = False  # PowerPoint answered again
            if not latest.running:
                # Esc in PowerPoint, End Show there, or PowerPoint closing or crashing: the
                # teacher was left with no show and no word (live check 2026-12-10).
                self._ended_outside_on_slide = max(1, int(latest.slide or 1))
                self._stop_runtime_resources()
                self._machine.fire(SessionEvent.END_SHOW)
                self._machine.fire(SessionEvent.SHOW_CLOSED)
                self._snap = latest
                self._publish()
                return
            if latest != self._snap:
                self._snap = latest
                self._ensure_current_still()
                self._notify_slide_if_changed()
            self._keep_embedded_show_in_place()
            self._publish()
        except ComBackendError as exc:
            self._handle_backend_loss(exc)

    def shutdown(self) -> None:
        """Release keep-awake, cancel pollers, close deck, and shut down backend."""
        self.close_deck()
        if self._backend is not None:
            try:
                self._backend.shutdown()
            except Exception as exc:
                logger.debug("PresentationService backend shutdown ignored: %s", exc)

    def view_state(self) -> PresentationViewState:
        """Construct immutable PresentationViewState snapshot for UI rendering."""
        mode = self._backend.mode if self._backend is not None else BackendMode.NONE
        caps: Mapping[str, Capability] = (
            self._backend.capabilities() if self._backend is not None else {}
        )
        slide_idx = self._snap.slide if self._snap is not None else 0
        slide_cnt = self._snap.slide_count if self._snap is not None else len(self._slides)
        step_idx = self._snap.click_index if self._snap is not None else None
        step_cnt = self._snap.click_count if self._snap is not None else None
        if step_idx is not None and step_cnt is not None and step_idx > step_cnt:
            # PowerPoint can report more clicks played than the slide has (two click
            # animations playing together, seen on a teacher's deck): never show "Step 3 of 2".
            step_idx = step_cnt
        eos = self._snap.end_of_show if self._snap is not None else False

        badges: list[str] = []
        current_notes = ""
        current_still = ""
        if 1 <= slide_idx <= len(self._slides):
            summary = self._slides[slide_idx - 1]
            current_notes = summary.notes
            current_still = summary.thumbnail_path
            if summary.hidden:
                badges.append("Hidden")
            if summary.has_media:
                badges.append("Contains media")
            if summary.has_timings:
                badges.append("Timed")

        return PresentationViewState(
            deck_name=self._deck_path.name if self._deck_path is not None else "",
            deck_changed_on_disk=self._deck_changed,
            backend_mode=mode,
            session_state=self._machine.state,
            capabilities=caps,
            window_mode=self._window_mode,
            slide_index=slide_idx,
            slide_count=slide_cnt,
            step_index=step_idx,
            step_count=step_cnt,
            end_of_show=eos,
            blank=self._blank,
            timer=self._timer.state(),
            error=self._machine.last_error,
            no_response=self._no_response,
            badges=tuple(badges),
            slides=self._slides,
            current_notes=current_notes,
            current_still_path=current_still,
            clicker_mode=self._clicker_mode,
            ended_outside_on_slide=self._ended_outside_on_slide,
        )

    # -- internal helpers -------------------------------------------------

    def _supports(self, cap: CapabilityName) -> bool:
        if self._backend is None:
            return False
        entry = self._backend.capabilities().get(cap.value)
        return entry is not None and entry.status is CapabilityStatus.SUPPORTED

    def _compute_ready_window_mode(self) -> WindowMode:
        if self._backend is None:
            return WindowMode.SEPARATE
        if self._backend.mode is BackendMode.COM_LIVE:
            return (
                WindowMode.ALIGNED
                if self._supports(CapabilityName.EXTERNAL_WINDOW)
                else WindowMode.SEPARATE
            )
        return WindowMode.IN_PANE_STILLS

    def _build_slide_summaries(
        self,
        deck_path: Path,
        info: DeckInfo,
        cache_dir: Optional[Path],
        *,
        backend: Optional[PresentationBackend] = None,
    ) -> Tuple[SlideSummary, ...]:
        backend = backend if backend is not None else self._backend

        def supports(cap: CapabilityName) -> bool:
            if backend is None:
                return False
            entry = backend.capabilities().get(cap.value)
            return entry is not None and entry.status is CapabilityStatus.SUPPORTED

        std_map: dict[int, SlideSummary] = {}
        try:
            _, std_list = extract_pptx_slides_stdlib(deck_path)
            std_map = {s.index: s for s in std_list}
        except Exception as exc:
            logger.debug("Stdlib slide text extraction skipped: %s", exc)

        titles = ()
        if backend is not None and hasattr(backend, "slide_titles"):
            try:
                titles = tuple(backend.slide_titles())  # type: ignore[attr-defined]
            except Exception:
                titles = ()

        deck_key = hashlib.sha256(str(deck_path.resolve()).encode("utf-8")).hexdigest()[:12]
        thumbs_root = (cache_dir / "thumbs" / deck_key) if cache_dir is not None else None

        built: list[SlideSummary] = []
        for idx in range(1, info.slide_count + 1):
            base = std_map.get(idx)
            title = (
                (titles[idx - 1] if idx <= len(titles) and titles[idx - 1] else "")
                or (base.title if base is not None else "")
                or f"Slide {idx}"
            )
            notes = ""
            if backend is not None and supports(CapabilityName.SPEAKER_NOTES):
                try:
                    notes = backend.speaker_notes(idx) or ""
                except Exception:
                    notes = ""
            if not notes and base is not None:
                notes = base.notes

            thumb_str = ""
            if (
                thumbs_root is not None
                and backend is not None
                and supports(CapabilityName.SLIDE_THUMBNAILS)
                and idx <= 24  # Export initial sorter thumbnails eagerly up to 24 slides
            ):
                dest = thumbs_root / f"slide_{idx:03d}.png"
                try:
                    if not dest.is_file():
                        backend.thumbnail(idx, 640, 360, dest)
                    if dest.is_file():
                        thumb_str = str(dest)
                except Exception as exc:
                    logger.debug("Thumbnail export skipped for slide %d: %s", idx, exc)

            built.append(
                SlideSummary(
                    index=idx,
                    title=title,
                    bullets=base.bullets if base is not None else (),
                    notes=notes,
                    thumbnail_path=thumb_str,
                    hidden=idx in info.hidden_slides,
                    has_media=idx in info.slides_with_media,
                    has_timings=idx in info.slides_with_timed_advance,
                )
            )
        return tuple(built)

    def _ensure_current_still(self) -> None:
        """Ensure high-resolution PNG exists for active slide when in stills/PDF mode."""
        if (
            self._backend is None
            or self._cache_dir is None
            or self._snap is None
            or not (1 <= self._snap.slide <= len(self._slides))
            or not self._supports(CapabilityName.STATIC_EXPORT)
        ):
            return
        idx = self._snap.slide
        cur = self._slides[idx - 1]
        if self._backend.mode in (BackendMode.COM_STILLS, BackendMode.LIBREOFFICE_PDF):
            deck_key = (
                hashlib.sha256(str(self._deck_path.resolve()).encode("utf-8")).hexdigest()[:12]
                if self._deck_path is not None
                else "deck"
            )
            hi_dest = self._cache_dir / "stills" / deck_key / f"slide_{idx:03d}_hd.png"
            try:
                if not hi_dest.is_file():
                    self._backend.thumbnail(idx, 1280, 720, hi_dest)
                if hi_dest.is_file() and cur.thumbnail_path != str(hi_dest):
                    mutable = list(self._slides)
                    mutable[idx - 1] = replace(cur, thumbnail_path=str(hi_dest))
                    self._slides = tuple(mutable)
            except Exception as exc:
                logger.debug("HD still export failed for slide %d: %s", idx, exc)

    def _notify_slide_if_changed(self) -> None:
        cur_slide = self._snap.slide if self._snap is not None else 0
        if cur_slide > 0 and cur_slide != self._last_notified_slide:
            self._last_notified_slide = cur_slide
            self._on_slide_changed(cur_slide)

    def _arm_poll(self) -> None:
        self._cancel_poll()

        def _tick() -> None:
            self._poll_handle = None
            if self._machine.state is SessionState.RUNNING:
                self.reconcile_tick()
                if self._machine.state is SessionState.RUNNING:
                    self._arm_poll()

        self._poll_handle = self._scheduler.call_later(self._poll_interval_s, _tick)

    def _cancel_poll(self) -> None:
        if self._poll_handle is not None:
            self._poll_handle.cancel()
            self._poll_handle = None

    def _stop_runtime_resources(self) -> None:
        self._cancel_poll()
        self._timer.pause()
        self._keep_awake.release()

    def _handle_backend_loss(self, exc: ComBackendError) -> None:
        if exc.info.code == "COM_BUSY":
            # "Call rejected / retry later" means PowerPoint is busy, not gone: keep the show.
            if not self._powerpoint_busy:
                self._powerpoint_busy = True
                logger.info("PowerPoint busy (%s); keeping the show.", exc.info.detail)
            if not self._no_response:
                self._no_response = True
                self._publish()
            return
        self._stop_runtime_resources()
        self._machine.fire(SessionEvent.FAULT, error=exc.info)
        self._publish()

    def _publish(self) -> None:
        if getattr(self, "_quiet", 0):
            return  # probing (Preflight): no slide-change side effects until it ends
        self._publisher.publish(self.view_state())

    @contextmanager
    def quietly(self):
        """Move around the deck without publishing: subscribers (cues, annotations, Spotlight)
        see no slide changes. One state is published at the end."""
        self._quiet = getattr(self, "_quiet", 0) + 1
        try:
            yield self
        finally:
            self._quiet -= 1
            if not self._quiet:
                self._publish()
