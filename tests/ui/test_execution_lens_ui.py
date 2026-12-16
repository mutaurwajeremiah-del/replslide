"""P3-23: Execution Lens tab traces the active Python file in a child process and the editor follows the steps."""
from __future__ import annotations

import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from application.execution_lens import LensState
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application

CODE = "data = [4, 3, 1]\nfor i in range(len(data)):\n    data[i] = data[i] * 2\nprint(data)\n"


def _pump(pred, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if pred():
            return True
        time.sleep(0.03)
    return False


def test_trace_step_back_and_editor_sync(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    c = w.controller
    try:
        w.show()
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        bp = w.bottom_panel
        # v2.0 (spec 2.7): the Lens is a Lab tool tab, not a bottom-panel tab.
        assert bp.tabs.indexOf(bp.lens) < 0
        root = c.projects.root
        (root / "lens_demo.py").write_text(CODE, encoding="utf-8")
        c.open_file("lens_demo.py")
        QApplication.processEvents()
        assert c.tabs.active == "lens_demo.py"
        if not c.environment_view().python.found:
            import sys
            from dataclasses import replace

            c._environment = replace(c._environment, python=replace(c._environment.python, found=True, path=sys.executable))
        w.execute_command("run.trace")
        assert w.workbench.active_tool == "lens" and bp.lens.isVisible()
        assert _pump(lambda: c.lens.view_state().state in (LensState.READY, LensState.FAILED))
        st = c.lens.view_state()
        assert st.state is LensState.READY, st.message
        panel = bp.lens
        assert panel.btn_step.isEnabled() and not panel.btn_back.isEnabled()
        panel.btn_step.click()
        panel.btn_step.click()
        QApplication.processEvents()
        st = c.lens.view_state()
        assert w.workbench.editor.textCursor().blockNumber() + 1 == st.step.line
        assert panel.locals.topLevelItemCount() >= 1 and "Step 3 /" in panel.lbl_pos.text()
        panel.btn_back.click()
        assert c.lens.view_state().pos == 1
        w.workbench.editor.goto_line(4)
        panel.btn_cursor.click()
        assert c.lens.view_state().step.line == 4
        assert st.viz is None or st.viz.array  # array drawn when data is a list of numbers
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()
