"""Classroom Share join slide: projected QR + PIN, hidden from the laptop, Presenter View or Next."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.commands import COMMAND_TABLE


@pytest.fixture()
def shared(tmp_path: Path):
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    w.show()
    w.home_view.btn_sample.click()
    QApplication.processEvents()
    ui = w.share_ui
    ui.exec_dialogs = False

    def accept(dlg):
        dlg.net.setCurrentIndex(dlg.net.findData("127.0.0.1"))  # loopback only: no LAN listener
        return True

    ui.choose = accept
    try:
        yield boot, w, ui
    finally:
        if w.controller.share.active:
            w.controller.share.stop()
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()


def test_command_is_registered_with_a_shortcut() -> None:
    spec = next(c for c in COMMAND_TABLE if c.id == "share.join_slide")
    assert spec.shortcut == "Ctrl+Alt+J"


def test_starting_share_projects_the_join_slide_not_a_laptop_dialog(shared) -> None:
    _boot, w, ui = shared
    shown = []
    ui.show_info = lambda: shown.append("dialog")  # the old big laptop dialog must not open
    assert ui.start() is True
    QApplication.processEvents()
    st = w.controller.share.view_state()
    assert ui.join_visible and shown == []
    assert ui.join.lbl_url.text() in st.url and ui.join.lbl_url.accessibleName() == st.url and st.pin[:3] in ui.join.lbl_pin.text()
    assert ui.join.qr is not None
    rect, follow = ui._join_target()
    assert ui.join.geometry() == rect and follow is None  # projector closed: its screen
    assert ui.indicator.btn_join.text() == "Hide Join Slide"
    pv = w.presenter.view
    assert not pv.btn_join.isHidden() and pv.btn_join.isChecked()


def test_hide_and_show_from_the_laptop_keep_sharing(shared) -> None:
    _boot, w, ui = shared
    ui.start()
    ui.indicator.btn_join.click()
    assert not ui.join_visible and w.controller.share.active
    assert ui.indicator.btn_join.text() == "Show Join Slide"
    assert not w.presenter.view.btn_join.isChecked()
    w.execute_command("share.join_slide")  # Ctrl+Alt+J
    assert ui.join_visible
    w.presenter.view.btn_join.click()  # the Presenter View button
    assert not ui.join_visible


def test_next_takes_the_join_slide_off_first(shared) -> None:
    _boot, w, ui = shared
    ui.start()
    calls = []
    w.controller.presentation.next_step = lambda: calls.append("next")
    w.execute_command("present.next")
    assert not ui.join_visible and calls == []  # first Next only reveals the lesson
    w.execute_command("present.next")
    assert calls == ["next"]


def test_keys_and_click_on_the_projector_hide_it(shared) -> None:
    _boot, _w, ui = shared
    ui.start()
    QTest.keyClick(ui.join, Qt.Key.Key_Escape)
    assert not ui.join_visible and ui.indicator.btn_join.text() == "Show Join Slide"
    ui.show_join_slide()
    QTest.mouseClick(ui.join, Qt.MouseButton.LeftButton)
    assert not ui.join_visible


def test_stopping_share_removes_it_and_toggle_needs_a_share(shared) -> None:
    _boot, w, ui = shared
    ui.start()
    ui.stop()
    QApplication.processEvents()
    assert not ui.join_visible and w.presenter.view.btn_join.isHidden()
    toasts = []
    w.toast.show_toast = lambda m, *a, **k: toasts.append(m)
    assert ui.toggle_join_slide() is False and "Start Classroom Share" in toasts[-1]


def test_it_covers_and_follows_the_open_projector(shared) -> None:
    _boot, w, ui = shared
    stage = w.stage_mode_window
    stage.setGeometry(QRect(50, 60, 640, 360))
    stage.show()
    QApplication.processEvents()
    ui.start()
    assert ui.join.geometry() == stage.geometry()
    stage.setGeometry(QRect(80, 90, 700, 400))
    QApplication.processEvents()
    assert ui.join.geometry() == stage.geometry()
    stage.hide()  # projector closed: the join slide goes too
    QApplication.processEvents()
    assert not ui.join_visible
