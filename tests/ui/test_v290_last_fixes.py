"""v2.9.0: the last small bugs from the live round and issue 1.

* A show started while another program was in front brought the taskbar up over the slides:
  Windows flashes the taskbar button of a program that asks to come forward and may not.
* With one screen, a waiting cue message and the one-time tip stayed behind the full-screen slide.
* A minimised window hid the message that the projector was lost.
"""
from __future__ import annotations

import os

import pytest
from PySide6.QtWidgets import QWidget

import ui.foreground as foreground
from application.focus_tip import SETTING
from tests.ui.test_cue_ui import _settle, sample  # noqa: F401 - fixture
from tests.ui.test_presenter_console_ui import LAPTOP, _pump, show  # noqa: F401 - fixture
from contracts.enums import WorkbenchMode
from domain.cues import Cue, CueKind


# -- asking to come forward ------------------------------------------------------------------------

@pytest.mark.parametrize("front, allowed", [
    ((os.getpid(), "Qt692QWindowIcon"), True),       # ReplSlide itself
    ((os.getpid() + 1, "Chrome_WidgetWin_1"), False),  # the teacher is in another program
    ((os.getpid() + 1, "screenClass"), True),        # the show we just started took the front
    ((os.getpid() + 1, "PPTFrameClass"), True),
    (None, True),                                    # nothing in front, or not Windows
])
def test_only_asks_when_windows_would_let_it(monkeypatch, front, allowed) -> None:
    monkeypatch.setattr(foreground, "_front_window", lambda: front)
    assert foreground.may_come_forward() is allowed


class _Window(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.asked = 0

    def activateWindow(self) -> None:  # noqa: N802 - Qt API
        self.asked += 1


@pytest.mark.parametrize("allowed, asked", [(True, 1), (False, 0)])
def test_come_forward_leaves_the_taskbar_alone(show, monkeypatch, allowed, asked) -> None:  # noqa: F811
    monkeypatch.setattr(foreground, "may_come_forward", lambda: allowed)
    w = _Window()
    foreground.come_forward(w)
    assert w.asked == asked


@pytest.mark.parametrize("start", ["projector", "presenter", "mode"])
def test_starting_a_show_behind_another_program_does_not_ask(show, monkeypatch, start) -> None:  # noqa: F811
    _boot, win, coord = show
    asked: list[str] = []
    monkeypatch.setattr(foreground, "may_come_forward", lambda: False)
    monkeypatch.setattr(win, "activateWindow", lambda: asked.append("main"))
    monkeypatch.setattr(coord.view, "activateWindow", lambda: asked.append("presenter"))
    if start == "projector":
        win._reactivate_after_projector()
    elif start == "presenter":
        coord.open_for_present()
    else:
        coord.set_mode("app")
        coord.set_mode("slides")
    _pump()
    assert asked == []


# -- one screen: messages behind the full-screen slide ---------------------------------------------

def _cue_waiting(boot, win):
    boot.controller.cues.add(Cue(id="", slide=2, kind=CueKind.OPEN_FILE, file="src/main.c", line_start=3, line_end=5))
    win.workbench.set_mode(WorkbenchMode.NOTES)
    boot.controller.presentation.goto_slide(2)
    _settle()
    assert win.cue_ui.pill.isVisible()
    return win.cue_ui.pill


def test_a_waiting_cue_follows_the_slide_to_full_screen_and_back(sample) -> None:  # noqa: F811
    boot, win = sample
    pill = _cue_waiting(boot, win)
    smw = win.stage_mode_window
    win._toggle_stage_mode()
    _settle()
    assert pill.window() is smw and pill.isVisible(), "it stayed behind the full-screen slide"
    win._toggle_stage_mode()
    _settle()
    assert pill.window() is win and pill.isVisible(), "it went away with the full-screen slide"


def test_a_dismissed_cue_does_not_come_back_with_full_screen(sample) -> None:  # noqa: F811
    boot, win = sample
    pill = _cue_waiting(boot, win)
    assert win.execute_command("cue.dismiss")
    win._toggle_stage_mode()
    _settle()
    assert not pill.isVisible()
    win._toggle_stage_mode()


def test_the_tip_waits_while_the_slide_covers_it(sample) -> None:  # noqa: F811
    _boot, win = sample
    tip = win.focus_tip
    tip.safe_mode = False
    win.controller.settings.set(SETTING, False)
    win._toggle_stage_mode()  # full screen on the only screen
    _settle()
    assert not tip.banner.isVisible() and not win.controller.settings.get(SETTING), "used up unseen"
    win._toggle_stage_mode()
    _settle()
    assert tip.maybe_show() is True and tip.banner.isVisible()


# -- the projector goes while a window is minimised ------------------------------------------------

@pytest.mark.parametrize("minimised", ["presenter", "main"])
def test_the_lost_projector_message_comes_up(show, minimised) -> None:  # noqa: F811
    _boot, win, coord = show
    _pump()
    (coord.view if minimised == "presenter" else win).showMinimized()
    _pump()
    coord._fake.update(screens=[LAPTOP], stage="laptop")
    win.display_manager.screens_changed.emit()
    _pump()
    assert coord.disconnected and coord.view.banner.isVisible()
    assert not coord.view.isMinimized() and not win.isMinimized(), "Windows hides it with a minimised main window"
