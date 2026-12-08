"""P3-29: jump to a build step (dots) via GotoClick or single steps; Stage maximise toggle."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from application.presentation_service import PresentationService
from domain.presentation_state import step_moves
from infrastructure.powerpoint.fake_backend import FakeDeck, FakePresentationBackend, FakeSlide
from application.workspace_controller import write_minimal_pptx
from contracts.testing import FakeClock, FakeScheduler, RecordingPublisher


@pytest.mark.parametrize(
    "cur,target,count,expected",
    [(0, 3, 5, ("next", 3)), (4, 1, 5, ("previous", 3)), (2, 2, 5, ("", 0)), (None, 1, 5, ("", 0)),
     (0, 6, 5, ("", 0)), (0, -1, 5, ("", 0)), (0, 1, 0, ("", 0)), (9, 5, 5, ("", 0))],
)
def test_step_moves(cur, target, count, expected):
    assert step_moves(cur, target, count) == expected


def _svc(tmp_path: Path, backend):
    clock = FakeClock()
    deck = tmp_path / "d.pptx"
    write_minimal_pptx(deck, [("S1", (), ""), ("S2", (), "")])
    svc = PresentationService(backend=backend, clock=clock, scheduler=FakeScheduler(clock), publisher=RecordingPublisher())
    svc.open_deck(deck, cache_dir=tmp_path / "cache")
    svc.start_show(from_current=False, windowed=True)
    return svc


def _fake():
    return FakePresentationBackend(deck=FakeDeck(slides=(FakeSlide(clicks=4), FakeSlide(clicks=0))))


def test_goto_step_walks_forward_and_back_without_leaving_the_slide(tmp_path: Path) -> None:
    svc = _svc(tmp_path, _fake())
    assert svc.goto_step(3) is True
    vs = svc.view_state()
    assert (vs.slide_index, vs.step_index, vs.step_count) == (1, 3, 4)
    assert svc.goto_step(1) is True and svc.view_state().step_index == 1
    assert svc.goto_step(1) is True  # already there: no movement
    assert svc.goto_step(9) is False and svc.view_state().step_index == 1  # out of range ignored
    svc.shutdown()


def test_goto_step_prefers_goto_click_when_the_backend_has_it(tmp_path: Path) -> None:
    fake = _fake()
    calls = []

    def goto_click(n):
        calls.append(n)
        fake._click_index = n  # what PowerPoint's SlideShowView.GotoClick does

    fake.goto_click = goto_click
    svc = _svc(tmp_path, fake)
    assert svc.goto_step(4) is True and calls == [4] and svc.view_state().step_index == 4
    svc.shutdown()


def test_goto_click_failure_falls_back_to_walking(tmp_path: Path) -> None:
    fake = _fake()

    def broken(n):
        raise RuntimeError("COM hiccup")

    fake.goto_click = broken
    svc = _svc(tmp_path, fake)
    assert svc.goto_step(2) is True and svc.view_state().step_index == 2
    svc.shutdown()


def test_dots_widget_and_stage_maximise_toggle(tmp_path: Path) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from application.workspace_controller import WorkspacePaths
    from bootstrap import create_application
    from ui.widgets.step_dots import MAX_DOTS, StepDots

    QApplication.instance() or QApplication([])
    d = StepDots()
    d.set_steps(4, 1)
    d.resize(d.sizeHint())
    d.show()
    assert d.isVisible() and d.dot_count == 5 and "1 of 4" in d.accessibleName()
    got = []
    d.step_clicked.connect(got.append)
    QTest.mouseClick(d, Qt.MouseButton.LeftButton, pos=d.dot_rect(3).center().toPoint())
    QTest.mouseClick(d, Qt.MouseButton.LeftButton, pos=d.dot_rect(1).center().toPoint())  # current: ignored
    d.setFocus()
    QTest.keyClick(d, Qt.Key.Key_Left)
    QTest.keyClick(d, Qt.Key.Key_Return)
    assert got == [3, 0]
    d.set_steps(0, 0)
    assert not d.isVisible()
    d.set_steps(MAX_DOTS + 1, 0)
    assert not d.isVisible()
    d.set_steps(3, None)
    assert not d.isVisible()
    d.close()

    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        w.show()
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        before = w.h_splitter.sizes()
        w.stage.btn_max_stage.click()
        assert w.workbench.isHidden() and not w.stage.isHidden()
        assert "Restore" in w.stage.btn_max_stage.toolTip()
        w.stage.btn_max_stage.click()
        assert not w.workbench.isHidden() and "Maximise" in w.stage.btn_max_stage.toolTip()
        assert abs(sum(w.h_splitter.sizes()) - sum(before)) < 5
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()
