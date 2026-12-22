"""Stage 4 (v2.7.0) Batch C UI tests: gutter breakpoint toggle & ExecutionLens Continue."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _flush() -> None:
    for _ in range(4):
        QApplication.processEvents()


def test_gutter_click_toggles_breakpoint_and_lens_has_continue() -> None:
    from application.execution_lens import LensState, LensViewState
    from domain.language_profile import PYTHON_PROFILE
    from domain.trace_model import TraceStep
    from ui.execution_lens import ExecutionLensPanel
    from ui.widgets.code_editor import CodeEditor

    _app()
    ed = CodeEditor(PYTHON_PROFILE)
    panel = ExecutionLensPanel()
    toggled: list[int] = []
    cont_clicks: list[bool] = []
    try:
        ed.setPlainText("a = 1\nb = 2\nc = 3\n")
        ed.resize(400, 200)
        ed.show()
        _flush()

        ed.line_area.breakpoint_toggled.connect(toggled.append)
        QTest.mouseClick(ed.line_area, Qt.MouseButton.LeftButton, pos=QPoint(6, 8))
        _flush()
        assert toggled == [1]
        assert 1 in ed.line_area.breakpoints
        QTest.mouseClick(ed.line_area, Qt.MouseButton.LeftButton, pos=QPoint(6, 8))
        _flush()
        assert 1 not in ed.line_area.breakpoints

        panel.continue_requested.connect(lambda: cont_clicks.append(True))
        panel.show()
        panel.apply(
            LensViewState(
                state=LensState.READY,
                file="loop.py",
                adapter="python",
                pos=1,
                count=5,
                step=TraceStep(1, "loop.py", 3, "f", 0),
                hit_count=2,
            )
        )
        assert hasattr(panel, "btn_continue")
        assert panel.btn_continue.isEnabled()
        assert "hit 2" in panel.lbl_pos.text().lower()
        panel.btn_continue.click()
        assert cont_clicks == [True]
    finally:
        panel.close()
        panel.deleteLater()
        ed.close()
        ed.deleteLater()
        _flush()
