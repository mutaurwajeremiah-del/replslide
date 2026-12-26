"""P1-4: Preflight dialog renders cards with severity chips and fix buttons."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from application.preflight_service import Display, Severity
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from ui.dialogs.preflight_dialog import open_preflight


def test_preflight_from_home_with_fake_single_display(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    win = boot.window
    try:
        win.show()
        # v2.0: Preflight lives in the Machine Readiness popover on the rail (spec 2.2).
        win.home_view.toggle_readiness_popover()
        assert win.home_view.btn_preflight.isVisible()
        win.home_view.readiness_popover.close_popover()
        win.home_view.btn_sample.click()
        QApplication.processEvents()
        ran: list[str] = []
        dlg = open_preflight(win, displays=lambda: [Display("Laptop", 1920, 1080, 1.0, True)], exec_dialog=False)
        dlg._run_command = ran.append
        results = dlg.run()
        ids = [r.id for r in results]
        # P1-7 merged: the PowerPoint diagnosis comes first (CHECK_ORDER), then the deck.
        assert ids[:3] == ["powerpoint", "deck", "displays"] and ids[-1] == "unplug"
        cards = dlg.card_widgets()
        assert len(cards) == len(results)
        displays = next(c for c in cards if c.result.id == "displays")
        assert displays.chip.objectName() == "chipWarning"
        timer = next(c for c in cards if c.result.id == "timer")
        assert timer.result.severity is Severity.AMBER and timer.btn_fix is not None
        timer.btn_fix.click()
        assert ran == ["file.settings"]
        assert "need a look" in dlg.lbl_summary.text()
        assert boot.controller.presentation.view_state().slide_index == 1  # stepping came back
        dlg.close()
    finally:
        win.close()
        boot.uninstall_crash_hook()
