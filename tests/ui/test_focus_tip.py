"""P4-33: one-time Focus Assist tip before presenting."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from application.focus_tip import SETTING, settings_uri, should_show, windows_build
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application


@pytest.mark.parametrize("plat,ver,uri", [("win32", "10.0.19045", "ms-settings:quiethours"),
                                          ("win32", "10.0.22631", "ms-settings:notifications"),
                                          ("win32", "", "ms-settings:quiethours"), ("linux", "x", None)])
def test_settings_uri_by_windows_build(plat, ver, uri):
    assert settings_uri(plat, ver) == uri


def test_should_show_once_and_never_in_safe_mode():
    assert should_show({SETTING: False}.get) and not should_show({SETTING: True}.get)
    assert not should_show({SETTING: False}.get, safe_mode=True)
    assert windows_build("10.0.22631") == 22631 and windows_build("") is None


def test_tip_shows_once_on_first_present_and_on_demand(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        w.show()
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        tip = w.focus_tip
        assert tip.safe_mode is True and tip.maybe_show() is False  # --safe: never
        tip.safe_mode = False
        opened = []
        tip.banner._open_url = lambda u: opened.append(u) or True
        tip.banner.uri = "ms-settings:quiethours"
        tip.banner.btn_open.setVisible(True)
        w.execute_command("present.start")
        QApplication.processEvents()
        assert tip.banner.isVisible() and w.controller.settings.get(SETTING) is True
        tip.banner.btn_open.click()
        assert opened == ["ms-settings:quiethours"] and not tip.banner.isVisible()
        assert tip.maybe_show() is False  # one time only
        w.execute_command("help.focus_tip")
        assert tip.banner.isVisible()
        tip.banner.btn_ok.click()
        assert not tip.banner.isVisible()
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()
