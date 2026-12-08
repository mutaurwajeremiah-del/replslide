"""P2-9: ink box, recognise → review → correct → insert, and the equation-editor fallback."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from application.math_ink_service import MathInkService
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import WorkbenchMode
from domain.math_ink import Candidate, Ink
from ui.dialogs.math_ink_dialog import MathInkDialog


class _Fake:
    name = "fake"

    def availability(self):
        return True, ""

    def recognise(self, ink):
        return (Candidate("\\frac{1}{2}", 0.91), Candidate("1/2", 0.55), Candidate("\\frac{l}{2}", 0.2))


def _app():
    return QApplication.instance() or QApplication([])


def _draw(canvas, a, b):
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=a)
    QTest.mouseMove(canvas, b)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=b)


def test_draw_recognise_review_and_correct() -> None:
    _app()
    dlg = MathInkDialog(MathInkService([_Fake()]))
    try:
        dlg.show()
        assert not dlg.btn_recognise.isEnabled()  # no ink yet
        _draw(dlg.canvas, QPoint(20, 20), QPoint(120, 60))
        _draw(dlg.canvas, QPoint(30, 90), QPoint(110, 90))
        assert dlg.canvas.stroke_count == 2 and dlg.btn_recognise.isEnabled()
        dlg.canvas.undo_stroke()
        assert dlg.canvas.stroke_count == 1
        res = dlg.recognise()
        assert res.ok and dlg.candidates.count() == 3
        assert dlg.latex() == "\\frac{1}{2}" and dlg.chip_conf.objectName() == "chipSuccess"
        dlg.candidates.setCurrentRow(2)
        assert dlg.chip_conf.objectName() == "chipError"
        dlg.edit.setText("\\frac{1}{2")
        assert not dlg.btn_insert.isEnabled() and "Braces" in dlg.lbl_problems.text()
        dlg.edit.setText("\\frac{1}{2}")
        assert dlg.btn_insert.isEnabled() and dlg.wrapped() == "$\\frac{1}{2}$"
    finally:
        dlg.close()


def test_whiteboard_ink_is_fitted_into_the_box() -> None:
    _app()
    ink = Ink.from_points([[(1000, 1000), (3000, 1500)], [(1000, 2000), (3000, 2000)]])
    dlg = MathInkDialog(MathInkService([_Fake()]), whiteboard_ink=lambda: ink)
    try:
        assert dlg.use_whiteboard_ink() == 2
        x0, y0, x1, y1 = dlg.canvas.ink().bbox()
        assert x0 >= 0 and y0 >= 0 and x1 <= dlg.canvas.minimumWidth() and y1 <= dlg.canvas.minimumHeight()
        empty = MathInkDialog(MathInkService([_Fake()]), whiteboard_ink=lambda: Ink())
        assert empty.use_whiteboard_ink() == 0 and "no pen strokes" in empty.lbl_status.text()
        empty.close()
    finally:
        dlg.close()


def test_command_opens_gated_dialog_with_editor_fallback(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        w.show()
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        dlg = w._open_math_ink(exec_dialog=False)
        assert w.workbench.mode == WorkbenchMode.NOTES
        assert dlg.banner.objectName() == "bannerWarning" and "licence" in dlg.lbl_status.text()
        _draw(dlg.canvas, QPoint(10, 10), QPoint(90, 40))
        assert not dlg.btn_recognise.isEnabled()  # gated: no recogniser shipped
        assert not dlg.btn_editor.isHidden() and not dlg.btn_board.isHidden()
        dlg.rad_display.setChecked(True)
        dlg.btn_editor.click()  # closes this dialog and opens the P2-21 editor (non-modal in tests)
        assert dlg.recognition is None
        dlg.close()
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()
