"""What the projector shows, found with real PowerPoint in the slide checks of 2026-12-10.

Each test pins one fix: the live show drifting inside the Stage, "Step 3 of 2", 4:3 decks
squashed into 16:9 pictures, a show closed outside ReplSlide leaving no word, a dead show
blocking F5 after a crash, and the Reload button flashing for one poll.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

import application.presentation_service as ps_mod
from application.presentation_service import PresentationService
from contracts.enums import SessionState, WindowMode
from contracts.errors import ComBackendError
from contracts.testing import FakeClock, FakeScheduler, RecordingPublisher
from domain.presentation_state import NavSnapshot
from infrastructure.powerpoint.fake_backend import FakeDeck, FakePresentationBackend, FakeSlide
from application.workspace_controller import write_minimal_pptx


def _service(tmp_path: Path, *, probe=lambda: False, clicks=(2, 0, 1)) -> tuple[PresentationService, FakePresentationBackend]:
    deck = tmp_path / "slides.pptx"
    write_minimal_pptx(deck, [(f"S{i}", (), "") for i in range(1, len(clicks) + 1)])
    fake = FakePresentationBackend(deck=FakeDeck(slides=tuple(FakeSlide(clicks=c) for c in clicks)))
    clock = FakeClock()
    svc = PresentationService(
        backend=fake, clock=clock, scheduler=FakeScheduler(clock), publisher=RecordingPublisher(),
        deck_changed_probe=probe,
    )
    svc.open_deck(deck, cache_dir=tmp_path / "cache")
    return svc, fake


# --- the live show drifting inside the Stage --------------------------------------------------

def _embedded(svc: PresentationService, monkeypatch: pytest.MonkeyPatch, rect) -> list[tuple]:
    calls: list[tuple] = []
    svc._window_mode = WindowMode.ALIGNED
    svc._last_embed = (11, 22, 0, 0, 1200, 675)
    svc._embed_size_fixes = 0
    monkeypatch.setattr(ps_mod, "child_window_rect", lambda hwnd, parent: rect[0])
    monkeypatch.setattr(ps_mod, "embed_child_window", lambda *a: calls.append(a) or True)
    return calls


def test_show_that_powerpoint_moved_is_put_back_every_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    svc, _ = _service(tmp_path)
    rect = [(560, 315, 1200, 675)]  # PowerPoint re-centred itself on the 1920x1080 screen
    calls = _embedded(svc, monkeypatch, rect)
    for _ in range(5):
        svc._keep_embedded_show_in_place()
    assert calls == [(11, 22, 0, 0, 1200, 675)] * 5


def test_show_in_place_is_left_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    svc, _ = _service(tmp_path)
    calls = _embedded(svc, monkeypatch, [(0, 0, 1201, 674)])  # within 2 px
    svc._keep_embedded_show_in_place()
    assert calls == []


def test_size_powerpoint_refuses_is_retried_only_three_times(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    svc, _ = _service(tmp_path)
    calls = _embedded(svc, monkeypatch, [(0, 0, 1180, 664)])
    for _ in range(10):
        svc._keep_embedded_show_in_place()
    assert len(calls) == 3  # no endless re-embedding, so no flicker


def test_hidden_or_foreign_window_is_not_touched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    svc, _ = _service(tmp_path)
    calls = _embedded(svc, monkeypatch, [None])
    svc._keep_embedded_show_in_place()
    svc._window_mode = WindowMode.SEPARATE
    svc._keep_embedded_show_in_place()
    assert calls == []


# --- "Step 3 of 2" ------------------------------------------------------------------------------

def test_step_never_shows_past_the_slides_step_count(tmp_path: Path) -> None:
    svc, _ = _service(tmp_path)
    # A teacher's deck: an automatic animation, then 3 clicks; PowerPoint said click 3 of 2.
    svc._snap = NavSnapshot(slide=1, slide_count=3, click_index=3, click_count=2, running=True, end_of_show=False)
    vs = svc.view_state()
    assert (vs.step_index, vs.step_count) == (2, 2)


# --- 4:3 decks squashed into 16:9 pictures ---------------------------------------------------------

def test_slide_pictures_keep_the_decks_own_shape() -> None:
    from infrastructure.powerpoint.com_backend import fit_slide_size

    assert fit_slide_size(640, 360, 960, 540) == (640, 360)   # 16:9 deck
    assert fit_slide_size(640, 360, 720, 540) == (480, 360)   # 4:3 deck, not stretched sideways
    assert fit_slide_size(1280, 720, 720, 540) == (960, 720)
    assert fit_slide_size(640, 360, 540, 720) == (270, 360)   # portrait
    assert fit_slide_size(640, 360, 0, 0) == (640, 360)       # PowerPoint gave no size


# --- a show closed outside ReplSlide ---------------------------------------------------------------

def test_show_closed_outside_replslide_remembers_the_slide(tmp_path: Path) -> None:
    svc, fake = _service(tmp_path)
    svc.start_show()
    svc.next_step(); svc.next_step(); svc.next_step()  # slide 2
    assert svc.view_state().slide_index == 2
    fake._running = False  # Esc in PowerPoint, or PowerPoint crashed
    svc.reconcile_tick()
    vs = svc.view_state()
    assert vs.session_state is SessionState.READY
    assert vs.ended_outside_on_slide == 2
    svc.start_show(from_current=True)
    assert svc.view_state().ended_outside_on_slide == 0
    assert svc.view_state().slide_index == 2


def test_show_ended_in_replslide_is_not_reported_as_outside(tmp_path: Path) -> None:
    svc, _ = _service(tmp_path)
    svc.start_show()
    svc.end_show()
    svc.reconcile_tick()
    assert svc.view_state().ended_outside_on_slide == 0


# --- the Reload button flashing for one poll ---------------------------------------------------------

def test_deck_changed_on_disk_stays_flagged_until_reloaded(tmp_path: Path) -> None:
    answers = iter([True])  # the watcher reports a change once, then "nothing new"
    svc, _ = _service(tmp_path, probe=lambda: next(answers, False))
    svc.start_show()
    for _ in range(5):
        svc.reconcile_tick()
    assert svc.view_state().deck_changed_on_disk is True
    svc.end_show()
    svc.reconcile_tick()
    assert svc.view_state().deck_changed_on_disk is True
    svc.reload_deck()
    assert svc.view_state().deck_changed_on_disk is False


# --- a dead show blocking F5 after ReplSlide crashed mid-show ---------------------------------------

class _View:
    def __init__(self, log: list[str], name: str) -> None:
        self._log, self._name = log, name

    def Exit(self) -> None:
        self._log.append(f"exit {self._name}")


class _Show:
    def __init__(self, log: list[str], deck: str | None) -> None:
        self._deck = deck
        self.View = _View(log, deck or "dead")

    @property
    def Presentation(self) -> Any:
        if self._deck is None:
            raise RuntimeError("There is currently no slide show view for this presentation.")
        return type("P", (), {"FullName": self._deck})()


class _Shows:
    def __init__(self, shows: list[_Show]) -> None:
        self._shows = shows

    @property
    def Count(self) -> int:
        return len(self._shows)

    def __call__(self, i: int) -> _Show:
        return self._shows[i - 1]


class _Presentations:
    def __init__(self, n: int) -> None:
        self.Count = n


class _App:
    def __init__(self, shows: list[_Show], open_decks: int) -> None:
        self.SlideShowWindows = _Shows(shows)
        self.Presentations = _Presentations(open_decks)
        self.quit_called = False

    def Quit(self) -> None:
        self.quit_called = True


class _Pres:
    def __init__(self, app: _App, name: str, log: list[str]) -> None:
        self.Application = app
        self.FullName = name
        self._log = log

    def Close(self) -> None:
        self._log.append("close ours")
        self.Application.Presentations.Count -= 1


def _bare_backend(app: _App, reopened: Any) -> Any:
    from infrastructure.powerpoint.com_backend import ComPresentationBackend

    be = object.__new__(ComPresentationBackend)
    be._waiter = threading.Event()
    be._pythoncom = type("PC", (), {"PumpWaitingMessages": staticmethod(lambda: None)})()
    started: list[str] = []
    be._win32_client = type("W", (), {"DispatchEx": staticmethod(lambda prog: started.append(prog) or "fresh-app")})()
    be._app, be._pres, be._ssw, be._hwnd, be._preexisting = app, None, "old", 5, True
    be._ensure_pres_sta = lambda: reopened
    be.started = started
    return be


def test_leftover_show_of_our_deck_is_ended_before_starting() -> None:
    log: list[str] = []
    app = _App([_Show(log, "C:\\Teacher\\other.pptx"), _Show(log, "C:\\Lesson\\deck.pptx")], open_decks=2)
    be = _bare_backend(app, None)
    be._end_leftover_shows_sta(_Pres(app, "C:\\lesson\\DECK.pptx", log))
    assert log == ["exit C:\\Lesson\\deck.pptx"]  # the teacher's other show keeps running


def test_stuck_show_is_cleared_without_touching_the_teachers_decks() -> None:
    log: list[str] = []
    app = _App([_Show(log, None), _Show(log, "C:\\Teacher\\other.pptx"), _Show(log, "C:\\Lesson\\deck.pptx")], open_decks=2)
    be = _bare_backend(app, "reopened-deck")
    got = be._clear_stuck_show_sta(_Pres(app, "C:\\Lesson\\deck.pptx", log), RuntimeError("Object does not exist"))
    assert got == "reopened-deck"
    assert log == ["exit C:\\Lesson\\deck.pptx", "exit dead", "close ours"]
    assert app.quit_called is False and be.started == []  # the teacher's deck is still open


def test_stuck_powerpoint_with_nothing_else_open_is_restarted() -> None:
    log: list[str] = []
    app = _App([_Show(log, None)], open_decks=1)
    be = _bare_backend(app, "reopened-deck")
    assert be._clear_stuck_show_sta(_Pres(app, "C:\\Lesson\\deck.pptx", log), RuntimeError("x")) == "reopened-deck"
    assert app.quit_called is True and be.started == ["PowerPoint.Application"]
    assert be._preexisting is False


def test_stuck_show_that_cannot_be_cleared_says_what_to_do() -> None:
    log: list[str] = []
    app = _App([], open_decks=2)
    be = _bare_backend(app, None)

    def fail() -> Any:
        raise RuntimeError("still stuck")

    be._ensure_pres_sta = fail
    with pytest.raises(ComBackendError) as err:
        be._clear_stuck_show_sta(_Pres(app, "C:\\Lesson\\deck.pptx", log), RuntimeError("x"))
    assert "close PowerPoint, then press F5 again" in str(err.value)


# --- 2.0.3: Present straight after End Show -----------------------------------------------

def _e_fail() -> Exception:
    import pywintypes  # noqa: F401  (the error PowerPoint raises through pywin32)

    return pywintypes.com_error(-2147352567, "Exception occurred.", (0, None, None, None, 0, -2147467259), None)


def test_show_refused_right_after_another_ended_is_tried_again_before_recovery() -> None:
    pytest.importorskip("pywintypes")
    app = _App([], open_decks=1)
    be = _bare_backend(app, "deck")
    tries: list[str] = []

    def run(pres: Any) -> Any:
        tries.append(pres)
        if len(tries) < 3:
            raise _e_fail()  # PowerPoint still tearing the old show down
        return "show-window"

    ssw, _ = be._rerun_after_refusal_sta(run, _e_fail())
    assert ssw == "show-window"
    assert tries == ["deck", "deck", "deck"]
    assert app.quit_called is False and be.started == [], "no restart of PowerPoint"


def test_show_still_refused_after_the_retries_falls_back_to_recovery() -> None:
    pytest.importorskip("pywintypes")
    be = _bare_backend(_App([], open_decks=1), "deck")

    def run(_pres: Any) -> Any:
        raise _e_fail()

    ssw, last = be._rerun_after_refusal_sta(run, _e_fail())
    assert ssw is None and last is not None


def test_busy_powerpoint_during_the_retry_is_reported_as_busy() -> None:
    pywintypes = pytest.importorskip("pywintypes")
    from infrastructure.powerpoint.com_backend import BUSY_HRESULTS

    be = _bare_backend(_App([], open_decks=1), "deck")
    busy = next(iter(BUSY_HRESULTS))

    def run(_pres: Any) -> Any:
        raise pywintypes.com_error(busy, "busy", None, None)

    with pytest.raises(pywintypes.com_error):
        be._rerun_after_refusal_sta(run, _e_fail())
