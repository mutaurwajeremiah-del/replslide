"""v2.9.0 live round, 24 December 2026: two ways the room lost the slides mid-show.

* Minimising the main window hid the projector: Windows hides windows owned by a minimised one.
* A pulled projector cable closed the projector window, and PowerPoint's show, which lives inside
  it as a child window, was destroyed with it. After a reconnect the room saw black.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

import pytest
from PySide6.QtCore import QRect

import ui.stage_mode as stage_mode
from tests.ui.test_presenter_console_ui import LAPTOP, PROJ, _pump, show  # noqa: F401 - fixture
from ui.overlays.stage_overlay_window import set_window_owner

BESIDE = QRect(5000, 0, 1280, 720)  # no part of it on the laptop


# -- the projector stays up when the main window is minimised -----------------------------------

@pytest.fixture()
def owners(monkeypatch):
    calls: list[tuple[int, int]] = []
    monkeypatch.setattr(stage_mode, "set_window_owner", lambda hwnd, owner: calls.append((hwnd, owner)) or True)
    return calls


def test_a_projector_on_another_screen_does_not_belong_to_the_main_window(show, owners) -> None:  # noqa: F811
    _boot, win, _coord = show
    smw = win.stage_mode_window
    smw.enter_on_geometry(BESIDE)
    assert owners and owners[-1] == (int(smw.winId()), 0)


def test_it_is_set_free_again_each_time_it_opens(show, owners) -> None:  # noqa: F811
    _boot, win, _coord = show
    smw = win.stage_mode_window
    smw.enter_on_geometry(BESIDE)
    smw.close()
    owners.clear()
    smw.enter_on_geometry(BESIDE)
    assert owners and owners[-1] == (int(smw.winId()), 0), "Qt makes a new, owned window on every open"


def test_full_screen_on_the_only_screen_still_belongs_to_the_main_window(show, owners) -> None:  # noqa: F811
    _boot, win, _coord = show
    smw = win.stage_mode_window
    smw.enter_on_geometry(win.screen().geometry())
    assert owners[-1] == (int(smw.winId()), int(win.winId())), "the main window must not cover it"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows window ownership")
def test_set_window_owner_on_real_windows() -> None:
    user32 = ctypes.windll.user32
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.GetWindow.restype = wintypes.HWND
    popup = 0x80000000  # never shown

    def make(owner=None):
        return user32.CreateWindowExW(0, "Static", "replslide-test", popup, 0, 0, 10, 10, owner, None, None, None)

    owner = make()
    owned = make(wintypes.HWND(owner))
    try:
        assert user32.GetWindow(wintypes.HWND(owned), 4) == owner
        assert set_window_owner(owned, 0) is True
        assert not user32.GetWindow(wintypes.HWND(owned), 4)
        assert set_window_owner(owned, owner) is True
        assert user32.GetWindow(wintypes.HWND(owned), 4) == owner
        assert set_window_owner(0, owner) is False
    finally:
        user32.DestroyWindow(wintypes.HWND(owned))
        user32.DestroyWindow(wintypes.HWND(owner))


# -- PowerPoint's show outlives the projector window ----------------------------------------------

@pytest.fixture()
def handed_back(show, monkeypatch):  # noqa: F811
    """What the projector window looked like each time PowerPoint's window was handed back."""
    _boot, win, _coord = show
    seen: list[bool] = []
    monkeypatch.setattr(win.controller.presentation, "release_external_window",
                        lambda: seen.append(win.stage_mode_window.isVisible()))
    return seen


def test_a_lost_projector_hands_the_show_back_before_its_window_goes(show, handed_back) -> None:  # noqa: F811
    _boot, win, coord = show
    win._set_projector_source("slides")
    _pump()
    coord._fake.update(screens=[LAPTOP], stage="laptop")
    win.display_manager.screens_changed.emit()
    assert handed_back == [True], "too late once the window is gone: PowerPoint's show goes with it"
    assert not win.stage_mode_window.isVisible()
    assert win.stage._live_elsewhere is False, "the show waits in the Stage pane"

    coord._fake.update(screens=[LAPTOP, PROJ], stage="proj")
    win.display_manager.screens_changed.emit()
    _pump()
    assert win.stage_mode_window.isVisible()


def test_closing_the_projector_window_itself_puts_the_show_in_the_pane(show, handed_back) -> None:  # noqa: F811
    _boot, win, _coord = show
    win._set_projector_source("slides")
    _pump()
    win.stage.set_live_elsewhere(True)
    win.stage_mode_window.close()  # Alt+F4, or Close on its taskbar button
    _pump()
    assert handed_back == [True]
    assert win.stage._live_elsewhere is False


def test_nothing_is_handed_back_when_the_projector_had_no_slides(show, handed_back) -> None:  # noqa: F811
    _boot, win, _coord = show
    win._set_projector_source("code")
    _pump()
    win.stage_mode_window.close()
    _pump()
    assert handed_back == [], "the show is already in the Stage pane: moving it would only flicker"
