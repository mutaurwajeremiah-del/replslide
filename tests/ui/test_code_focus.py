"""P2-16: Full-screen Code Focus toggles with Ctrl+Shift+C and restores everything."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from application.keyboard_router import default_bindings
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import WorkbenchMode


def test_code_focus_round_trip(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        w.resize(1400, 900)
        w.show()
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        assert default_bindings().get("Ctrl+Shift+C") == "view.code_focus"
        w.workbench.set_mode(WorkbenchMode.NOTES)
        w.bottom_panel.set_collapsed(False)
        sizes = w.h_splitter.sizes()
        font_before = w.workbench.editor.font().pixelSize()

        assert w.execute_command("view.code_focus")
        QApplication.processEvents()
        assert w.code_focus.active
        assert w.workbench.mode is WorkbenchMode.CODE
        assert not w.stage.isVisible() and not w.command_bar.isVisible()
        assert w.bottom_panel.is_collapsed
        assert w.workbench.editor.font().pixelSize() >= 22 > font_before - 100
        assert w.isFullScreen()

        assert w.execute_command("view.code_focus")
        QApplication.processEvents()
        assert not w.code_focus.active
        assert w.workbench.mode is WorkbenchMode.NOTES
        assert w.stage.isVisible() and w.command_bar.isVisible()
        assert not w.bottom_panel.is_collapsed
        assert w.workbench.editor.font().pixelSize() == font_before
        assert not w.isFullScreen()
        assert abs(w.h_splitter.sizes()[0] - sizes[0]) <= 2
    finally:
        w.close()
        boot.uninstall_crash_hook()
