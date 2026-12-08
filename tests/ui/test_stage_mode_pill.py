"""P1-6: F11 pill Annotate button, live-PowerPoint topmost hosting, and fade (S-02/S-03/S-05)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.testing import FakeClock, FakeScheduler
from ui.overlays.stage_overlay_window import raise_topmost
from ui.stage_mode import StageModeWindow


@pytest.fixture()
def boot(tmp_path: Path):
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg", data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache", log_dir=tmp_path / "logs",
    )
    b = create_application(["--safe"], paths=paths)
    b.window.show()
    try:
        yield b
    finally:
        b.window.close()
        b.uninstall_crash_hook()


def _wait(ms: int) -> None:
    from PySide6.QtCore import QEventLoop, QTimer

    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def test_pill_has_annotate_button_that_arms_stage_overlay(boot) -> None:
    win = boot.window
    smw = win.stage_mode_window
    win.home_view.btn_sample.click()
    QApplication.processEvents()
    smw.enter_on_geometry(QRect(0, 0, 800, 600))
    try:
        assert smw.btn_annot.isCheckable()
        assert not smw.overlay.armed
        smw.btn_annot.click()
        assert smw.overlay.armed and smw.btn_annot.isChecked()
        assert win._active_annotation_overlay() is smw.overlay
        smw.btn_annot.click()
        assert not smw.overlay.armed and not smw.btn_annot.isChecked()
    finally:
        smw.close()


def test_live_mode_hosts_pill_in_topmost_tool_window(app) -> None:
    clock = FakeClock()
    smw = StageModeWindow(clock, FakeScheduler(clock))
    smw.enter_on_geometry(QRect(0, 0, 800, 600))
    try:
        assert smw.pill.parentWidget() is smw
        smw.set_live_mode(True)
        host = smw.pill.parentWidget()
        assert host is smw._pill_host and host.isWindow()
        from PySide6.QtCore import Qt

        flags = host.windowFlags()
        assert flags & Qt.WindowType.WindowStaysOnTopHint
        assert flags & Qt.WindowType.WindowDoesNotAcceptFocus
        assert smw.pill.isVisible()
        # Pill sits bottom-centre over the Stage Mode window.
        g = host.geometry()
        assert abs((g.x() + g.width() // 2) - 400) <= 2 and g.bottom() <= 600
        smw._on_idle_timeout()  # live mode never auto-hides (PowerPoint swallows mouse moves)
        assert smw.pill.isVisible()
        smw.set_live_mode(False)
        assert smw.pill.parentWidget() is smw and not host.isVisible()
    finally:
        smw.close()


def test_pill_fades_out_and_back_in(app) -> None:
    clock = FakeClock()
    smw = StageModeWindow(clock, FakeScheduler(clock))
    smw.fade_ms = 60
    smw.enter_on_geometry(QRect(0, 0, 640, 480))
    try:
        _wait(120)
        assert smw._pill_opacity.opacity() == pytest.approx(1.0)
        smw._on_idle_timeout()
        assert smw.pill.isVisible()  # still fading
        _wait(150)
        assert not smw.pill.isVisible()
        smw._wake_controls()
        assert smw.pill.isVisible() and smw._pill_opacity.opacity() < 1.0
        _wait(150)
        assert smw._pill_opacity.opacity() == pytest.approx(1.0)
        smw.fade_ms = 0  # reduced motion: instant
        smw._on_idle_timeout()
        assert not smw.pill.isVisible()
    finally:
        smw.close()


def test_raise_topmost_is_noop_off_windows() -> None:
    if sys.platform == "win32":
        pytest.skip("Windows calls SetWindowPos")
    assert raise_topmost(1234) is False
