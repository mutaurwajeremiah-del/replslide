"""A12 Stage header honesty (Build File 3.2.14): the Stage says in words whether it is only a
preview or live on the projector (named by its output), and how slides are drawn."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from application.presenter_view import ScreenInfo
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import BackendMode
from ui.labels import presenter as L
from ui.presenter_window import PresenterCoordinator

LAPTOP = ScreenInfo("laptop", True, (0, 0, 1366, 768))
PROJ = ScreenInfo("proj", False, (1366, 0, 1280, 720))


def _pump() -> None:
    for _ in range(3):
        QApplication.processEvents()


@pytest.fixture()
def app(tmp_path: Path):
    paths = WorkspacePaths(config_dir=tmp_path / "cfg", data_dir=tmp_path / "data",
                           cache_dir=tmp_path / "cache", log_dir=tmp_path / "logs")
    boot = create_application(["--safe"], paths=paths)
    win = boot.window
    win.show()
    win.home_view.btn_sample.click()
    _pump()
    try:
        yield boot, win
    finally:
        win._confirm_unsaved_before_close = lambda: True
        win.presenter.view.close()
        win.stage_mode_window.close()
        win.close()
        boot.uninstall_crash_hook()


def test_preview_until_the_projector_is_live_then_named_by_its_output(app) -> None:
    boot, win = app
    stage = win.stage
    assert stage.lbl_projection.isVisible()
    assert stage.lbl_projection.text() == L.STAGE_PREVIEW and stage.lbl_projection.objectName() == "chip"
    assert stage.lbl_projection.toolTip() == L.STAGE_PREVIEW_TIP

    win.presenter.view.close()
    coord = PresenterCoordinator(win, screens=lambda: [LAPTOP, PROJ], stage_screen=lambda: "proj",
                                 output_names=lambda: {"proj": "HDMI-1"})
    win.presenter = coord
    win.stage_mode_window.enter_on_geometry(QRect(1366, 0, 1280, 720))
    _pump()
    assert stage.lbl_projection.text() == "LIVE on Projector - HDMI-1"
    assert stage.lbl_projection.objectName() == "chipLive"

    win.stage_mode_window.close()
    _pump()
    assert stage.lbl_projection.text() == L.STAGE_PREVIEW


def test_backend_is_named_in_words_and_outline_says_approximate(app) -> None:
    _boot, win = app
    combo = win.stage.mode_combo
    names = {combo.itemData(i): combo.itemText(i) for i in range(combo.count())}
    assert names[BackendMode.COM_LIVE] == L.BACKEND_POWERPOINT
    assert names[BackendMode.COM_STILLS] == L.BACKEND_PICTURES
    assert names[BackendMode.OUTLINE_ONLY] == L.BACKEND_OUTLINE
    i = combo.findData(BackendMode.OUTLINE_ONLY)
    assert "approximate" in combo.itemData(i, 3).lower()  # Qt.ToolTipRole


def test_deck_open_problem_banner_offers_the_fix(app) -> None:
    """A13: the plain reason stays on the Stage after the fall back; Unblock only for MotW."""
    from application.deck_open_problem import DeckOpenProblem
    from contracts.enums import ErrorClass
    from contracts.errors import ErrorInfo

    boot, win = app
    stage, c = win.stage, boot.controller
    assert not stage.open_banner.isVisible()
    calls: list[str] = []
    c.retry_powerpoint = lambda: calls.append("retry")
    c.unblock_deck = lambda: calls.append("unblock") or True

    info = ErrorInfo(ErrorClass.COM_BACKEND, "DECK_UNREADABLE", "Windows couldn't read this deck just now.", "retry", "d")
    c.bus.publish(DeckOpenProblem(info, r"C:\deck.pptx", BackendMode.OUTLINE_ONLY))
    _pump()
    assert stage.open_banner.isVisible() and stage.lbl_open.text().startswith("Windows couldn't read")
    assert stage.btn_try_powerpoint.isVisible() and not stage.btn_unblock.isVisible()
    stage.btn_try_powerpoint.click()
    assert calls == ["retry"]

    blocked = ErrorInfo(ErrorClass.COM_BACKEND, "DECK_BLOCKED", "Windows blocked it.", "unblock", "d")
    c.bus.publish(DeckOpenProblem(blocked, r"C:\deck.pptx", BackendMode.OUTLINE_ONLY))
    _pump()
    assert stage.btn_unblock.isVisible()
    stage.btn_unblock.click()
    assert calls == ["retry", "unblock"]

    c.bus.publish(DeckOpenProblem())
    _pump()
    assert not stage.open_banner.isVisible()
