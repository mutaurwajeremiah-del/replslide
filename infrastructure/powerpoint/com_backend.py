from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Tuple

from contracts.enums import BackendMode, BlankKind, CapabilityName, CapabilityStatus
from contracts.errors import ComBackendError, MissingDependencyError, ValidationError
from contracts.ports import Clock
from contracts.view_states import Capability
from domain.presentation_state import NavSnapshot
from infrastructure.powerpoint.aligned_window import (
    find_slideshow_hwnd,
    is_hwnd_valid,
    snapshot_visible_hwnds,
)
from infrastructure.powerpoint.backend import DeckInfo, ShowInfo
from infrastructure.powerpoint.com_worker import BUSY_HRESULTS, ComWorker, hresult_of
from infrastructure.powerpoint.open_diagnosis import open_with_retry

logger = logging.getLogger(__name__)

_PP_SHOW_SPEAKER = 1
_PP_SHOW_WINDOW = 2
_PP_ADVANCE_MANUAL = 1
_PP_ADVANCE_TIMINGS = 2
_PP_STATE_RUNNING = 1
_PP_STATE_PAUSED = 2
_PP_STATE_BLACK = 3
_PP_STATE_WHITE = 4
_PP_STATE_DONE = 5
_MSO_FORCE_DISABLE = 3  # msoAutomationSecurityForceDisable
# A show refused right after another ended is tried again this often before recovery.
_RERUN_ATTEMPTS = 4
_RERUN_WAIT_S = 0.4
_MSO_TRUE = -1  # msoTrue
_MACRO_CAPABLE_SUFFIXES = frozenset({".pptm", ".ppsm", ".potm", ".ppt", ".pps", ".pot"})


def _wrap(val: Any, win32_client: Any) -> Any:
    if hasattr(val, "Invoke") and not hasattr(val, "_oleobj_"):
        return win32_client.Dispatch(val)
    return val


def _cget(obj: Any, attr: str, pythoncom_mod: Any, win32_client: Any) -> Any:
    ole = getattr(obj, "_oleobj_", None)
    if ole is not None:
        dispid = ole.GetIDsOfNames(0, attr)
        return _wrap(ole.Invoke(dispid, 0, pythoncom_mod.DISPATCH_PROPERTYGET, 1), win32_client)
    if hasattr(obj, "Invoke"):
        dispid = obj.GetIDsOfNames(0, attr)
        return _wrap(obj.Invoke(dispid, 0, pythoncom_mod.DISPATCH_PROPERTYGET, 1), win32_client)
    val = getattr(obj, attr)
    return _wrap(val() if callable(val) else val, win32_client)


def _ccall(obj: Any, attr: str, pythoncom_mod: Any, win32_client: Any, *args: Any) -> Any:
    ole = getattr(obj, "_oleobj_", None)
    flags = pythoncom_mod.DISPATCH_METHOD | pythoncom_mod.DISPATCH_PROPERTYGET
    if ole is not None:
        dispid = ole.GetIDsOfNames(0, attr)
        return _wrap(ole.Invoke(dispid, 0, flags, 1, *args), win32_client)
    if hasattr(obj, "Invoke"):
        dispid = obj.GetIDsOfNames(0, attr)
        return _wrap(obj.Invoke(dispid, 0, flags, 1, *args), win32_client)
    return _wrap(getattr(obj, attr)(*args), win32_client)


def fit_slide_size(box_w: int, box_h: int, slide_w: float, slide_h: float) -> tuple[int, int]:
    """Largest size with the slide's own shape that fits in box_w x box_h.

    Slide.Export stretches to whatever size it is given: a 4:3 deck exported at 640x360
    came out squashed sideways in previews, phones and picture mode (live check 2026-12-10)."""
    if slide_w <= 0 or slide_h <= 0 or box_w <= 0 or box_h <= 0:
        return max(1, box_w), max(1, box_h)
    aspect = slide_w / slide_h
    if box_w / box_h > aspect:
        return max(1, int(round(box_h * aspect))), box_h
    return box_w, max(1, int(round(box_w / aspect)))


class ComPresentationBackend:
    """PowerPoint STA COM backend supporting both Mode A (COM_LIVE) and Mode B (COM_STILLS)."""

    #: Opening a deck takes PowerPoint seconds: callers open it off the UI thread.
    opens_slowly = True

    def __init__(
        self,
        clock: Clock,
        *,
        mode: BackendMode = BackendMode.COM_LIVE,
        honour_timings: bool = False,
        show_presenter_view: bool = False,
        verified_capabilities: Optional[Mapping[str, Capability]] = None,
    ) -> None:
        if mode not in (BackendMode.COM_LIVE, BackendMode.COM_STILLS):
            raise ValidationError(
                "INVALID_COM_MODE",
                f"ComPresentationBackend requires COM_LIVE or COM_STILLS, got '{mode.value}'.",
            )
        if sys.platform != "win32":
            raise MissingDependencyError(
                "COM_WINDOWS_ONLY",
                "PowerPoint COM automation is only available on Windows.",
            )
        try:
            import pythoncom
            import win32com.client
        except ImportError as exc:
            raise MissingDependencyError(
                "NO_PYWIN32",
                "pywin32 is required for PowerPoint COM automation.",
                cause=exc,
            ) from exc

        self._pythoncom = pythoncom
        self._win32_client = win32com.client
        self._clock = clock
        self._mode = mode
        self._honour_timings = bool(honour_timings)
        self._show_presenter_view = bool(show_presenter_view)
        self._verified_caps = dict(verified_capabilities) if verified_capabilities else None
        self._waiter = threading.Event()

        # Worker-thread-only COM state (never accessed outside _worker!)
        self._app: Any = None
        self._preexisting: bool = False
        self._pres: Any = None
        self._ssw: Any = None
        self._deck_path: Optional[Path] = None
        self._hwnd: Optional[int] = None
        # PowerPoint reuses one frame window for every show of a deck. After a show ends outside
        # ReplSlide the frame stays parked in our (hidden) host, and the next show's
        # SlideShowWindow.HWND answers "Member not found": remember the frame across shows.
        self._frame_hwnd: Optional[int] = None
        self._slide_count: int = 0
        self._stills_slide: int = 0
        self._stills_running: bool = False
        self._stills_end: bool = False
        self._at_end_or_last_slide: bool = False
        self._last_pos: int = 1
        # Jump to the start slide, running on the COM worker after Run() returned (see start_show).
        self._pending_start: Optional[int] = None
        self._positioning: Any = None  # Future of that jump while it runs
        self._notes_cache: Tuple[Optional[str], ...] = ()
        self._slide_titles: Tuple[str, ...] = ()

        self._worker = ComWorker(
            init=self._pythoncom.CoInitialize,
            uninit=self._pythoncom.CoUninitialize,
            pump=self._pythoncom.PumpWaitingMessages,
            clock=clock,
            name=f"pw-{mode.value}",
        )
        self._worker.start()

    @property
    def mode(self) -> BackendMode:
        """Return COM_LIVE or COM_STILLS."""
        return self._mode

    def slide_titles(self) -> Tuple[str, ...]:
        """Return extracted slide titles in 1-based order."""
        return self._slide_titles

    def _ensure_app_sta(self) -> Any:
        if self._app is not None:
            try:
                # A real round-trip: a PowerPoint that is shutting down (e.g. after its last
                # windowless show ended) can still answer cached properties like Version.
                _ = int(self._app.Presentations.Count)
                return self._app
            except Exception:
                self._app = None
        try:
            self._app = self._win32_client.GetActiveObject("PowerPoint.Application")
            self._preexisting = True
        except Exception:
            self._preexisting = False
            self._app = self._win32_client.DispatchEx("PowerPoint.Application")
        return self._app

    def _open_hardened_sta(self, app: Any, path: Path) -> Any:
        """Open ``path`` read-only with macros force-disabled; fail closed for macro decks.

        Runs before *every* Presentations.Open — fresh, pre-existing (GetActiveObject)
        and reconnected instances alike (R-131). DisplayAlerts and AutomationSecurity
        are applied independently so a failure of one never skips the other, and the
        security level is read back. If it cannot be confirmed for a macro-capable
        format the deck is not opened.
        """
        try:
            app.DisplayAlerts = 1  # ppAlertsNone
        except Exception as exc:
            logger.debug("Could not set DisplayAlerts: %s", exc)
        applied: Optional[int] = None
        try:
            app.AutomationSecurity = _MSO_FORCE_DISABLE
            applied = int(app.AutomationSecurity)
        except Exception as exc:
            logger.warning("Could not apply AutomationSecurity: %s", exc)
        if applied != _MSO_FORCE_DISABLE:
            if path.suffix.lower() in _MACRO_CAPABLE_SUFFIXES:
                raise ValidationError(
                    "MACRO_GUARD_FAILED",
                    "PowerPoint would not confirm that macros are disabled, so this "
                    "macro-enabled deck was not opened. Use the static fallback or "
                    "save a .pptx copy.",
                    recovery_action="choose_another_file",
                    detail=f"AutomationSecurity read back as {applied!r}",
                )
            logger.warning(
                "AutomationSecurity read back as %r; opening %s (format cannot hold macros).",
                applied,
                path.suffix,
            )
        else:
            logger.info("PowerPoint macro guard applied (AutomationSecurity=%d).", applied)
        return app.Presentations.Open(str(path), True, False, False)

    def _ensure_pres_sta(self) -> Any:
        """Re-open deck read-only if PowerPoint disposed windowless Presentation on show exit."""
        if self._pres is not None:
            try:
                _ = self._pres.Slides.Count
                return self._pres
            except Exception:
                self._pres = None
        if self._deck_path is None:
            raise ValidationError("NO_DECK_OPEN", "No presentation deck is open.")
        app = self._ensure_app_sta()
        try:
            self._pres = self._open_hardened_sta(app, self._deck_path)
        except ValidationError:
            raise
        except Exception as exc:
            # PowerPoint quit underneath us (common after the show runs past the last slide):
            # start a fresh instance once and reopen the deck — with the same macro guard.
            logger.info("PowerPoint instance went away (%s); reconnecting.", type(exc).__name__)
            self._app = None
            self._preexisting = False
            self._app = self._win32_client.DispatchEx("PowerPoint.Application")
            self._pres = self._open_hardened_sta(self._app, self._deck_path)
        return self._pres

    def open_deck(self, path: Path) -> DeckInfo:
        """Open deck ReadOnly=True, WithWindow=False and extract plain metadata."""
        target = Path(path).resolve()
        if not target.is_file():
            raise ValidationError("DECK_NOT_FOUND", f"Presentation file '{target.name}' was not found.")

        def _op() -> DeckInfo:
            self._close_deck_sta()
            app = self._ensure_app_sta()
            # v2.1 A13 (3.1.10): one retry for passing errors, then a plain diagnosis.
            pres = open_with_retry(lambda p: self._open_hardened_sta(app, p), target)
            self._pres = pres
            self._deck_path = target

            count = int(pres.Slides.Count)
            hidden: list[int] = []
            media: list[int] = []
            timed: list[int] = []
            notes: list[Optional[str]] = []
            titles: list[str] = []

            for i in range(1, count + 1):
                sld = pres.Slides(i)
                try:
                    if int(sld.SlideShowTransition.Hidden):
                        hidden.append(i)
                    if int(sld.SlideShowTransition.AdvanceOnTime):
                        timed.append(i)
                except Exception as exc:
                    logger.debug("Transition inspect failed on slide %d: %s", i, exc)

                s_title = ""
                has_med = False
                try:
                    if int(sld.Shapes.HasTitle):
                        s_title = str(sld.Shapes.Title.TextFrame.TextRange.Text or "").strip()
                    for sh_idx in range(1, int(sld.Shapes.Count) + 1):
                        shp = sld.Shapes(sh_idx)
                        # msoMedia = 16
                        if int(getattr(shp, "Type", 0)) == 16:
                            has_med = True
                        if not s_title and int(getattr(shp, "HasTextFrame", 0)):
                            cand = str(shp.TextFrame.TextRange.Text or "").strip()
                            if cand:
                                s_title = cand.splitlines()[0].strip()
                except Exception as exc:
                    logger.debug("Shape inspect failed on slide %d: %s", i, exc)
                if has_med:
                    media.append(i)
                titles.append(s_title or f"Slide {i}")

                note_text: Optional[str] = None
                try:
                    raw_note = str(
                        sld.NotesPage.Shapes.Placeholders(2).TextFrame.TextRange.Text or ""
                    ).strip()
                    if raw_note:
                        note_text = raw_note
                except Exception:
                    note_text = None
                notes.append(note_text)

            self._slide_count = count
            self._stills_slide = 1 if count > 0 else 0
            self._stills_running = False
            self._stills_end = False
            self._notes_cache = tuple(notes)
            self._slide_titles = tuple(titles)

            deck_title = titles[0] if titles and titles[0] else target.stem
            return DeckInfo(
                slide_count=count,
                title=deck_title,
                hidden_slides=tuple(hidden),
                slides_with_media=tuple(media),
                slides_with_timed_advance=tuple(timed),
                slides_with_interactive_triggers=(),
            )

        # Cold starts (first launch after boot, Office updates) can take well over 20 s.
        return self._worker.call(_op, timeout_s=45.0, op="open_deck")

    def start_show(self, *, from_slide: Optional[int], windowed: bool) -> ShowInfo:
        """Start COM_LIVE show or COM_STILLS session."""
        if self._mode is BackendMode.COM_STILLS:
            def _start_stills() -> ShowInfo:
                if self._slide_count <= 0:
                    raise ValidationError("EMPTY_DECK", "Presentation deck has no slides.")
                self._stills_slide = (
                    1 if from_slide is None else max(1, min(int(from_slide), self._slide_count))
                )
                self._stills_running = True
                self._stills_end = False
                return ShowInfo(
                    slide_count=self._slide_count,
                    window_handle=None,
                    applied_settings={"mode": "com_stills"},
                )

            return self._worker.call(_start_stills, timeout_s=10.0, op="start_stills")

        def _start_live() -> ShowInfo:
            pres = self._ensure_pres_sta()
            count = int(pres.Slides.Count)
            if count <= 0:
                raise ValidationError("EMPTY_DECK", "Presentation deck has no slides.")
            start_idx = 1 if from_slide is None else max(1, min(int(from_slide), count))

            applied: dict[str, str] = {}

            def _configure_and_run(p: Any) -> Any:
                sss = p.SlideShowSettings
                show_type = _PP_SHOW_WINDOW if windowed else _PP_SHOW_SPEAKER
                sss.ShowType = show_type
                applied["ShowType"] = "window" if windowed else "speaker"
                sss.LoopUntilStopped = False
                applied["LoopUntilStopped"] = "False"
                sss.AdvanceMode = _PP_ADVANCE_TIMINGS if self._honour_timings else _PP_ADVANCE_MANUAL
                applied["AdvanceMode"] = "timings" if self._honour_timings else "manual"
                try:
                    sss.ShowPresenterView = bool(self._show_presenter_view)
                    applied["ShowPresenterView"] = str(bool(self._show_presenter_view))
                except Exception as exc:
                    logger.debug("ShowPresenterView not supported: %s", exc)
                try:
                    # A windowed show otherwise draws PowerPoint's own scrollbar inside the Stage box.
                    sss.ShowScrollbar = 0
                    applied["ShowScrollbar"] = "False"
                except Exception as exc:
                    logger.debug("ShowScrollbar not supported: %s", exc)
                try:
                    # These settings mark the read-only copy as changed; when the show then ends
                    # in PowerPoint (Esc) it closes the windowless deck and asks to save it.
                    p.Saved = _MSO_TRUE
                except Exception as exc:
                    logger.debug("Presentation.Saved not set: %s", exc)
                return sss.Run()

            self._end_leftover_shows_sta(pres)
            before_hwnds = snapshot_visible_hwnds()
            try:
                self._ssw = _configure_and_run(pres)
            except Exception as exc:
                if hresult_of(exc) in BUSY_HRESULTS:
                    raise
                # Right after a show ends PowerPoint can refuse a new one (E_FAIL) while it
                # tears the old window down (2.0.3 hardware check: Present straight after End
                # Show). Give it a moment before the heavy recovery, which closes the deck and
                # may restart PowerPoint.
                before_hwnds = snapshot_visible_hwnds()
                ssw, exc = self._rerun_after_refusal_sta(_configure_and_run, exc)
                if ssw is not None:
                    self._ssw = ssw
                    pres = self._pres or pres
                else:
                    logger.info("Slide show would not start (%s); clearing PowerPoint and retrying once.", exc)
                    pres = self._clear_stuck_show_sta(pres, exc)
                    before_hwnds = snapshot_visible_hwnds()
                    self._ssw = _configure_and_run(pres)
            self._waiter.wait(0.20)
            self._pythoncom.PumpWaitingMessages()

            # Jumping to the start slide here (GotoSlide right after Run) blocked for 6-15 s
            # while the UI thread waited for this call, ending in "PowerPoint isn't responding".
            # The jump is queued after Run() returns instead (start_show below).
            self._pending_start = start_idx if start_idx > 1 else None

            hwnd: Optional[int] = None
            # PowerPoint rejects calls for about a second after Run(). Without the handle the
            # show is treated as a separate window and never embedded, and the window search
            # below finds nothing when PowerPoint reuses a frame from an earlier show.
            for _ in range(40):
                try:
                    hwnd = int(_cget(self._ssw, "HWND", self._pythoncom, self._win32_client))
                    break
                except Exception as exc:
                    if hresult_of(exc) not in BUSY_HRESULTS:
                        break
                    self._waiter.wait(0.1)
                    self._pythoncom.PumpWaitingMessages()
            if not hwnd and is_hwnd_valid(self._frame_hwnd):
                hwnd = self._frame_hwnd
            if not hwnd:
                deck_name = self._deck_path.name if self._deck_path else ""
                hwnd = find_slideshow_hwnd(before_hwnds, deck_name=deck_name)
            self._hwnd = hwnd
            if hwnd:
                self._frame_hwnd = hwnd

            return ShowInfo(
                slide_count=count,
                window_handle=hwnd,
                applied_settings=applied,
            )

        info = self._worker.call(_start_live, timeout_s=15.0, op="start_show")
        if self._pending_start:
            target = self._pending_start
            self._pending_start = None

            def _goto_start() -> None:
                if self._ssw is None:
                    return
                for _ in range(100):  # PowerPoint rejects calls for about a second after Run()
                    try:
                        view = _cget(self._ssw, "View", self._pythoncom, self._win32_client)
                        view.GotoSlide(target)
                        self._last_pos = target
                        return
                    except Exception as exc:
                        if hresult_of(exc) not in BUSY_HRESULTS:
                            raise
                        self._waiter.wait(0.1)
                        self._pythoncom.PumpWaitingMessages()

            # Not awaited: the UI thread stays free while PowerPoint finishes opening the show.
            self._positioning = self._worker.submit(_goto_start, op="start_goto")
        return info

    def _rerun_after_refusal_sta(self, run: Callable[[Any], Any], first: BaseException) -> tuple[Optional[Any], BaseException]:
        """Try Run again a few times, a moment apart: (show window, _) or (None, last error).

        A busy PowerPoint is re-raised at once: the caller reports it as busy, not stuck."""
        exc = first
        for attempt in range(1, _RERUN_ATTEMPTS + 1):
            self._waiter.wait(_RERUN_WAIT_S)
            self._pythoncom.PumpWaitingMessages()
            try:
                ssw = run(self._ensure_pres_sta())
            except Exception as again:
                if hresult_of(again) in BUSY_HRESULTS:
                    raise
                exc = again
                continue
            logger.info("Slide show started on try %d after: %s", attempt + 1, first)
            return ssw, exc
        return None, exc

    def _end_leftover_shows_sta(self, pres: Any) -> None:
        """End a show of this deck that is still running from an earlier ReplSlide.

        If ReplSlide crashed or was killed mid-show, PowerPoint keeps that show running but its
        window went with the old app. Run() then hands back the dead show: "running" on the
        old slide with no window, so the Stage stayed empty (live check 2026-12-10)."""
        try:
            app = pres.Application
            name = str(pres.FullName).lower()
            count = int(app.SlideShowWindows.Count)
        except Exception as exc:
            logger.debug("Could not list running shows: %s", exc)
            return
        ended = 0
        for i in range(count, 0, -1):
            try:
                ssw = app.SlideShowWindows(i)
                if str(ssw.Presentation.FullName).lower() == name:
                    ssw.View.Exit()
                    ended += 1
            except Exception as exc:
                logger.debug("Could not end leftover show %d: %s", i, exc)
        if ended:
            logger.info("Ended %d leftover slide show(s) of %s before starting.", ended, name)
            self._waiter.wait(0.3)
            self._pythoncom.PumpWaitingMessages()

    def _clear_stuck_show_sta(self, pres: Any, cause: BaseException) -> Any:
        """Recover from a show PowerPoint can no longer start ("SlideShowSettings.Run: Object
        does not exist"), as left by a ReplSlide that crashed mid-show (live check 2026-12-10).

        Ends every show window (dead ones too) and closes ReplSlide's read-only copy of the
        deck. PowerPoint is restarted only when it then holds no presentation at all, so a
        teacher's own open decks are never touched; otherwise the teacher is told what to do."""
        app = None
        try:
            app = pres.Application
            ours = str(pres.FullName).lower()
            for i in range(int(app.SlideShowWindows.Count), 0, -1):
                try:
                    ssw = app.SlideShowWindows(i)
                    try:
                        owner = str(ssw.Presentation.FullName).lower()
                    except Exception:
                        owner = ""  # a dead show: "no slide show view for this presentation"
                    if owner and owner != ours:
                        continue  # the teacher's own show of another deck: leave it alone
                    ssw.View.Exit()
                except Exception as exc:
                    logger.debug("Leftover show %d would not end: %s", i, exc)
        except Exception as exc:
            logger.debug("Could not list shows: %s", exc)
        try:
            pres.Close()
        except Exception as exc:
            logger.debug("Closing the stuck deck failed: %s", exc)
        self._pres = None
        self._ssw = None
        self._hwnd = None
        others = 1
        try:
            others = int(app.Presentations.Count) if app is not None else 0
        except Exception:
            others = 0  # PowerPoint itself is gone: a fresh one is started below
        if others == 0:
            try:
                if app is not None:
                    app.Quit()
            except Exception as exc:
                logger.debug("Quitting the stuck PowerPoint failed: %s", exc)
            self._app = None
            self._waiter.wait(1.0)
            self._app = self._win32_client.DispatchEx("PowerPoint.Application")
            self._preexisting = False
        try:
            return self._ensure_pres_sta()
        except Exception as exc:
            raise ComBackendError(
                "SHOW_STUCK",
                "PowerPoint is stuck on an earlier slide show and won't start a new one. Save any "
                "decks you have open in PowerPoint, close PowerPoint, then press F5 again.",
                recovery_action="close_other_program",
                detail=repr(cause),
                cause=exc,
            ) from exc

    def _check_positioning(self) -> None:
        """While the queued jump to the start slide runs, report busy instead of queueing behind it."""
        fut = self._positioning
        if fut is None:
            return
        if not fut.done():
            raise ComBackendError("COM_BUSY", "PowerPoint is still opening the slide show.", recovery_action="retry")
        self._positioning = None
        exc = fut.exception()
        if exc is not None:
            logger.info("Jump to the start slide failed: %s", exc)

    def read_state(self) -> NavSnapshot:
        """Query PowerPoint as the authoritative source of current slide & step position."""
        if self._mode is BackendMode.COM_STILLS:
            return NavSnapshot(
                slide=self._stills_slide,
                slide_count=self._slide_count,
                click_index=None,
                click_count=None,
                running=self._stills_running,
                end_of_show=self._stills_end,
            )

        def _read() -> NavSnapshot:
            if self._ssw is None:
                return NavSnapshot(
                    slide=max(1, self._stills_slide) if self._slide_count else 0,
                    slide_count=self._slide_count,
                    click_index=None,
                    click_count=None,
                    running=False,
                    end_of_show=False,
                )
            try:
                view = _cget(self._ssw, "View", self._pythoncom, self._win32_client)
                st = int(_cget(view, "State", self._pythoncom, self._win32_client))
                end_of_show = st == _PP_STATE_DONE
                pos = (
                    self._slide_count
                    if end_of_show
                    else int(_cget(view, "CurrentShowPosition", self._pythoncom, self._win32_client))
                )
                cc: Optional[int] = None
                ci: Optional[int] = None
                if not end_of_show:
                    try:
                        cc = int(_ccall(view, "GetClickCount", self._pythoncom, self._win32_client))
                        ci = int(_ccall(view, "GetClickIndex", self._pythoncom, self._win32_client))
                    except Exception:
                        cc = None
                        ci = None
                if end_of_show:
                    pass  # also reported for a moment while the show closes: not a real position
                elif pos <= 0:
                    pos = self._last_pos  # PowerPoint reports 0 for a moment during transitions
                else:
                    self._last_pos = pos
                return NavSnapshot(
                    slide=pos,
                    slide_count=self._slide_count,
                    click_index=ci,
                    click_count=cc,
                    running=True,
                    end_of_show=end_of_show,
                )
            except Exception as exc:
                if hresult_of(exc) in BUSY_HRESULTS:
                    # PowerPoint is busy (re-parenting, resizing, a dialog): the show is still
                    # there. Keep the handles and let the caller try again on the next poll.
                    raise ComBackendError(
                        "COM_BUSY",
                        "PowerPoint is busy.",
                        recovery_action="retry",
                        detail=repr(exc),
                        cause=exc,
                    ) from exc
                # The show window is gone (Esc in PowerPoint, End Show, or PowerPoint closed):
                # report a stopped show, not a fault. The next start reopens the deck if needed.
                self._ssw = None
                self._hwnd = None
                at_end = self._at_end_or_last_slide
                self._at_end_or_last_slide = False
                last = self._slide_count if at_end else max(1, min(self._last_pos, self._slide_count or 1))
                logger.info("Slide show ended outside ReplSlide (%s).", type(exc).__name__)
                return NavSnapshot(
                    slide=last if self._slide_count else 0,
                    slide_count=self._slide_count,
                    click_index=None,
                    click_count=None,
                    running=False,
                    end_of_show=False,
                )

        self._check_positioning()
        return self._worker.call(_read, timeout_s=5.0, op="read_state")

    def next(self) -> None:
        """Advance one animation build or slide (cleanly handling last-slide show exit)."""
        if self._mode is BackendMode.COM_STILLS:
            if self._stills_slide < self._slide_count:
                self._stills_slide += 1
                self._stills_end = False
            elif not self._stills_end:
                self._stills_end = True
            else:
                self._stills_running = False
                self._stills_end = False
            return

        def _op() -> None:
            if self._ssw is None:
                raise ComBackendError("COM_BACKEND_GONE", "Slide show is not running.", "restart")
            view = _cget(self._ssw, "View", self._pythoncom, self._win32_client)
            try:
                st = int(_cget(view, "State", self._pythoncom, self._win32_client))
                pos = int(_cget(view, "CurrentShowPosition", self._pythoncom, self._win32_client))
                self._at_end_or_last_slide = (st == _PP_STATE_DONE) or (pos >= self._slide_count)
            except Exception:
                self._at_end_or_last_slide = False
            try:
                view.Next()
            except Exception:
                if self._at_end_or_last_slide:
                    self._ssw = None
                    self._hwnd = None
                    return
                raise

        self._check_positioning()
        self._worker.call(_op, timeout_s=5.0, op="next")

    def previous(self) -> None:
        """Reverse one animation build or slide."""
        if self._mode is BackendMode.COM_STILLS:
            if self._stills_end:
                self._stills_end = False
                return
            self._stills_slide = max(1, self._stills_slide - 1)
            return

        def _op() -> None:
            if self._ssw is None:
                raise ComBackendError("COM_BACKEND_GONE", "Slide show is not running.", "restart")
            view = _cget(self._ssw, "View", self._pythoncom, self._win32_client)
            view.Previous()

        self._check_positioning()
        self._worker.call(_op, timeout_s=5.0, op="previous")

    def goto(self, slide: int) -> None:
        """Jump directly to 1-based slide."""
        if self._slide_count <= 0:
            return
        clamped = max(1, min(int(slide), self._slide_count))
        if self._mode is BackendMode.COM_STILLS:
            self._stills_slide = clamped
            self._stills_end = False
            return

        def _op() -> None:
            if self._ssw is None:
                self._stills_slide = clamped
                return
            view = _cget(self._ssw, "View", self._pythoncom, self._win32_client)
            view.GotoSlide(clamped)

        self._check_positioning()
        self._worker.call(_op, timeout_s=5.0, op="goto")

    def goto_click(self, click: int) -> None:
        """P3-29: jump to build step ``click`` of the current slide (SlideShowView.GotoClick)."""
        if self._mode is BackendMode.COM_STILLS:
            raise NotImplementedError("stills mode has no click model")

        def _op() -> None:
            if self._ssw is None:
                raise ComBackendError("COM_BACKEND_GONE", "Slide show is not running.", "restart")
            view = _cget(self._ssw, "View", self._pythoncom, self._win32_client)
            view.GotoClick(max(0, int(click)))

        self._check_positioning()
        self._worker.call(_op, timeout_s=5.0, op="goto_click")

    def first(self) -> None:
        """Jump to first slide."""
        self.goto(1)

    def last(self) -> None:
        """Jump to last slide."""
        if self._slide_count > 0:
            self.goto(self._slide_count)

    def set_blank(self, kind: BlankKind) -> None:
        """Toggle black/white blank screen on running COM_LIVE show."""
        if self._mode is BackendMode.COM_STILLS:
            return

        def _op() -> None:
            if self._ssw is None:
                return
            view = _cget(self._ssw, "View", self._pythoncom, self._win32_client)
            target = (
                _PP_STATE_BLACK
                if kind is BlankKind.BLACK
                else _PP_STATE_WHITE
                if kind is BlankKind.WHITE
                else _PP_STATE_RUNNING
            )
            view.State = target

        self._check_positioning()
        self._worker.call(_op, timeout_s=5.0, op="set_blank")

    def end_show(self) -> None:
        """Exit active slide show while keeping deck ready."""
        if self._mode is BackendMode.COM_STILLS:
            self._stills_running = False
            self._stills_end = False
            return

        def _op() -> None:
            if self._ssw is not None:
                try:
                    view = _cget(self._ssw, "View", self._pythoncom, self._win32_client)
                    view.Exit()
                except Exception as exc:
                    logger.debug("SlideShowView.Exit ignored: %s", exc)
                self._ssw = None
            self._hwnd = None

        self._worker.call(_op, timeout_s=8.0, op="end_show")

    def _close_deck_sta(self) -> None:
        if self._ssw is not None:
            try:
                view = _cget(self._ssw, "View", self._pythoncom, self._win32_client)
                view.Exit()
            except Exception as exc:
                logger.debug("Exit on close_deck ignored: %s", exc)
            self._ssw = None
        self._hwnd = None
        self._frame_hwnd = None
        if self._pres is not None:
            try:
                self._pres.Close()
            except Exception as exc:
                logger.debug("Presentation.Close ignored: %s", exc)
            self._pres = None

    def close_deck(self) -> None:
        """Close the open presentation without modifying disk files."""
        def _op() -> None:
            self._close_deck_sta()
            self._deck_path = None
            self._slide_count = 0
            self._stills_slide = 0
            self._stills_running = False
            self._stills_end = False
            self._notes_cache = ()
            self._slide_titles = ()

        self._worker.call(_op, timeout_s=10.0, op="close_deck")

    def window_handle(self) -> Optional[int]:
        """Return live external slideshow HWND if valid."""
        if self._mode is BackendMode.COM_STILLS or not self._hwnd:
            return None
        # An embedded show is invisible while its host pane is hidden, yet still alive.
        return self._hwnd if is_hwnd_valid(self._hwnd) else None

    def parked_window_handle(self) -> Optional[int]:
        """The show frame of an earlier show, possibly still parked in a ReplSlide window."""
        return self._frame_hwnd if is_hwnd_valid(self._frame_hwnd) else None

    def thumbnail(self, slide: int, width: int, height: int, dest: Path) -> Path:
        """Export a 1-based slide PNG thumbnail via PowerPoint Slide.Export."""
        if not (1 <= slide <= self._slide_count):
            raise ValidationError("INVALID_SLIDE", f"Slide {slide} is out of range.")
        target = Path(dest)
        target.parent.mkdir(parents=True, exist_ok=True)

        def _op() -> str:
            pres = self._ensure_pres_sta()
            try:
                sw, sh = float(pres.PageSetup.SlideWidth), float(pres.PageSetup.SlideHeight)
            except Exception:
                sw, sh = 16.0, 9.0
            w, h = fit_slide_size(int(width), int(height), sw, sh)
            pres.Slides(int(slide)).Export(str(target), "PNG", max(64, w), max(36, h))
            return str(target)

        written = self._worker.call(_op, timeout_s=15.0, op="thumbnail")
        return Path(written)

    def speaker_notes(self, slide: int) -> Optional[str]:
        """Return cached speaker notes for 1-based slide."""
        if not (1 <= slide <= self._slide_count):
            raise ValidationError("INVALID_SLIDE", f"Slide {slide} is out of range.")
        return self._notes_cache[slide - 1]

    def capabilities(self) -> Mapping[str, Capability]:
        """Return capabilities supported by COM_LIVE or COM_STILLS."""
        if self._mode is BackendMode.COM_STILLS:
            caps = {
                cap.value: Capability(
                    CapabilityStatus.UNSUPPORTED,
                    "Static slide image mode does not run live animations.",
                )
                for cap in CapabilityName
            }
            for sup in (
                CapabilityName.SLIDE_SELECTION,
                CapabilityName.STATIC_EXPORT,
                CapabilityName.SLIDE_THUMBNAILS,
                CapabilityName.SPEAKER_NOTES,
                CapabilityName.BLANK_SCREEN,
            ):
                caps[sup.value] = Capability(CapabilityStatus.SUPPORTED, "")
            return caps

        if self._verified_caps is not None:
            return dict(self._verified_caps)

        return {cap.value: Capability(CapabilityStatus.SUPPORTED, "") for cap in CapabilityName}

    def shutdown(self) -> None:
        """Idempotently close show/deck, quit owned PowerPoint if idle, and stop worker."""
        if not self._worker.is_stuck:
            try:
                def _quit() -> None:
                    self._close_deck_sta()
                    if self._app is not None and not self._preexisting:
                        try:
                            if int(self._app.Presentations.Count) == 0:
                                self._app.Quit()
                        except Exception as exc:
                            logger.debug("PowerPoint.Quit ignored: %s", exc)
                    self._app = None

                self._worker.call(_quit, timeout_s=8.0, op="shutdown")
            except Exception as exc:
                logger.debug("ComPresentationBackend shutdown call error: %s", exc)
        self._worker.stop(join_timeout_s=3.0)
