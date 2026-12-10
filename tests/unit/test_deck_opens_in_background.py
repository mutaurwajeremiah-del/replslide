"""Opening a deck in real PowerPoint must not freeze the window.

Found in the recorded click run (2026-12-10): opening a project blocked the UI thread
for 4.6 s while PowerPoint opened the deck. The open now runs in the background with
the Stage showing "Opening the slides in PowerPoint…".
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, List

from application.presentation_service import PresentationService
from application.workspace_controller import WorkspaceController, WorkspacePaths, write_minimal_pptx
from contracts.enums import SessionState
from contracts.errors import ComBackendError
from contracts.testing import FakeClock, FakeScheduler, RecordingPublisher
from infrastructure.powerpoint.fake_backend import FakeDeck, FakePresentationBackend, FakeSlide


class SlowFake(FakePresentationBackend):
    opens_slowly = True

    def __init__(self, *a, fail: bool = False, **kw) -> None:
        super().__init__(*a, **kw)
        self.fail = fail
        self.opens = 0
        self.closes = 0

    def open_deck(self, path):
        self.opens += 1
        if self.fail:
            raise ComBackendError("COM_OPEN_FAILED", "PowerPoint could not open the file.", "retry")
        return super().open_deck(path)

    def close_deck(self) -> None:
        self.closes += 1
        super().close_deck()


def _svc(tmp_path: Path, **kw):
    deck = tmp_path / "talk.pptx"
    write_minimal_pptx(deck, [("One", (), ""), ("Two", (), ""), ("Three", (), "")])
    fake = SlowFake(deck=FakeDeck(slides=tuple(FakeSlide(clicks=0) for _ in range(3))), **kw)
    clock = FakeClock()
    sched = FakeScheduler(clock)
    svc = PresentationService(backend=fake, clock=clock, scheduler=sched, publisher=RecordingPublisher())
    pending: List[Callable[[], None]] = []
    svc.background_runner = pending.append  # the "thread" runs when the test says so
    return svc, fake, sched, deck, pending


def test_the_caller_gets_control_back_while_the_deck_opens(tmp_path: Path) -> None:
    svc, fake, sched, deck, pending = _svc(tmp_path)
    done = []
    st = svc.open_deck_in_background(deck, cache_dir=tmp_path / "c", on_done=done.append)
    assert st.session_state is SessionState.OPENING and fake.opens == 0 and not done
    pending.pop()()  # PowerPoint finishes opening on the worker
    assert svc.view_state().session_state is SessionState.OPENING  # applied on the UI thread only
    sched.advance(0)
    assert svc.view_state().session_state is SessionState.READY
    assert svc.view_state().slide_count == 3
    assert [d.session_state for d in done] == [SessionState.READY]


def test_a_failed_open_ends_in_error_and_still_reports_back(tmp_path: Path) -> None:
    svc, _fake, sched, deck, pending = _svc(tmp_path, fail=True)
    done = []
    svc.open_deck_in_background(deck, on_done=done.append)
    pending.pop()()
    sched.advance(0)
    assert svc.view_state().session_state is SessionState.ERROR
    assert done and done[0].error is not None and done[0].error.code == "COM_OPEN_FAILED"


def test_closing_while_opening_never_waits_and_leaves_no_deck_open(tmp_path: Path) -> None:
    svc, fake, sched, deck, pending = _svc(tmp_path)
    done = []
    svc.open_deck_in_background(deck, on_done=done.append)
    svc.close_deck()  # e.g. the project is closed straight away
    assert svc.view_state().session_state is SessionState.CLOSED and fake.closes == 0
    pending.pop()()
    sched.advance(0)
    assert svc.view_state().session_state is SessionState.CLOSED
    assert not done
    assert fake.closes == 1  # the late deck is closed, not left in a hidden PowerPoint


def test_a_newer_open_wins_over_an_older_one(tmp_path: Path) -> None:
    svc, fake, sched, deck, pending = _svc(tmp_path)
    first, second = [], []
    svc.open_deck_in_background(deck, on_done=first.append)
    svc.open_deck_in_background(deck, on_done=second.append)
    for job in list(pending):
        job()
    sched.advance(0)
    assert not first and [d.session_state for d in second] == [SessionState.READY]
    assert svc.view_state().session_state is SessionState.READY
    assert fake.closes == 0  # the newer, open deck is not closed by the stale result


def test_opening_a_project_does_not_wait_for_powerpoint_and_resumes_after(tmp_path: Path) -> None:
    clock = FakeClock()
    sched = FakeScheduler(clock)
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg", data_dir=tmp_path / "data", cache_dir=tmp_path / "cache", log_dir=tmp_path / "log"
    )
    fake = SlowFake(deck=FakeDeck(slides=tuple(FakeSlide(clicks=0) for _ in range(6))))
    ctrl = WorkspaceController(clock=clock, scheduler=sched, paths=paths, backend_override=fake)
    pending: List[Callable[[], None]] = []
    ctrl.presentation.background_runner = pending.append
    ctrl.probe_environment(run_com_probe=False)
    ctrl.create_or_open_sample_project(tmp_path / "samples")
    root = ctrl.projects.root
    # leave the talk on slide 3, close, reopen
    for job in list(pending):
        job()
    pending.clear()
    sched.advance(0)
    assert ctrl.presentation.view_state().session_state is SessionState.READY
    ctrl.presentation.goto_slide(3)
    ctrl.close_project()
    ctrl.open_project(root)
    assert ctrl.presentation.view_state().session_state is SessionState.OPENING  # returned at once
    assert ctrl.tabs.active  # the code is already usable
    for job in list(pending):
        job()
    sched.advance(0)
    st = ctrl.presentation.view_state()
    assert st.session_state is SessionState.READY and st.slide_index == 3


def test_reopening_a_project_brings_back_every_open_tab(tmp_path: Path) -> None:
    """Found in the recorded click run: only the starter tabs came back, not what was open."""
    clock = FakeClock()
    sched = FakeScheduler(clock)
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg", data_dir=tmp_path / "data", cache_dir=tmp_path / "cache", log_dir=tmp_path / "log"
    )
    ctrl = WorkspaceController(clock=clock, scheduler=sched, paths=paths, backend_override=FakePresentationBackend())
    ctrl.probe_environment(run_com_probe=False)
    ctrl.create_or_open_sample_project(tmp_path / "samples")
    root = ctrl.projects.root
    (root / "src" / "extra.py").write_text("print('extra')\n", encoding="utf-8")
    ctrl.open_file("src/extra.py")
    ctrl.close_tab("src/main.c")
    ctrl.open_file("src/sort_demo.py")  # activate it
    before = (list(ctrl.tabs.order), ctrl.tabs.active)
    assert before == (["src/sort_demo.py", "src/extra.py"], "src/sort_demo.py")
    ctrl.close_project()
    ctrl.open_project(root)
    assert (list(ctrl.tabs.order), ctrl.tabs.active) == before
    ctrl.close_project()
    (root / "src" / "extra.py").unlink()  # a file deleted between sessions is simply skipped
    ctrl.open_project(root)
    assert list(ctrl.tabs.order) == ["src/sort_demo.py"]
