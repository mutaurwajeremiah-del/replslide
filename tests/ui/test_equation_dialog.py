"""P2-21: equation dialog is keyboard-driven, palette clicks work, and Insert lands in Notes."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QToolButton

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import WorkbenchMode
from ui.dialogs.equation_dialog import EquationDialog


def _app():
    return QApplication.instance() or QApplication([])


def test_keyboard_typing_builds_latex_and_preview() -> None:
    _app()
    dlg = EquationDialog()
    try:
        QTest.keyClicks(dlg.input, "x^2")
        QTest.keyClick(dlg.input, Qt.Key.Key_Tab)
        QTest.keyClicks(dlg.input, "+1/2")
        assert dlg.latex() == "x^{2}+\\frac{1}{2}"
        assert "▮" in dlg.lbl_latex.text()
        assert dlg.wrapped() == "$x^{2}+\\frac{1}{2}$"
        dlg.rad_display.setChecked(True)
        assert dlg.wrapped().startswith("$$") and dlg.wrapped().endswith("$$")
        QTest.keyClicks(dlg.input, "\\al")
        assert "press Space" in dlg.lbl_latex.text()
    finally:
        dlg.close()


def test_palette_buttons_insert_and_do_not_steal_focus() -> None:
    _app()
    dlg = EquationDialog()
    try:
        buttons = {b.toolTip(): b for b in dlg.findChildren(QToolButton)}
        buttons["\\alpha"].click()
        buttons["Sum with limits"].click()
        assert dlg.latex().startswith("\\alpha\\sum")
        assert all(b.focusPolicy() == Qt.FocusPolicy.NoFocus for b in buttons.values())
    finally:
        dlg.close()


def test_renderer_failure_does_not_break_editing() -> None:
    _app()

    def boom(*_a, **_k):
        raise RuntimeError("no renderer")

    dlg = EquationDialog(renderer=boom)
    try:
        QTest.keyClicks(dlg.input, "y")
        assert dlg.latex() == "y" and "no renderer" in dlg.lbl_render.text()
    finally:
        dlg.close()


def test_insert_equation_command_lands_in_notes(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        w.show()
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        dlg = w._insert_equation(exec_dialog=False)
        assert w.workbench.mode == WorkbenchMode.NOTES
        QTest.keyClicks(dlg.input, "a/b")
        notes = w.workbench.notes_view.editor
        notes.moveCursor(notes.textCursor().MoveOperation.End)
        notes.insertPlainText("Result")
        w.insert_equation_text(dlg.wrapped())
        assert notes.toPlainText().endswith("Result$\\frac{a}{b}$")
        dlg.rad_display.setChecked(True)
        w.insert_equation_text(dlg.wrapped())
        assert notes.toPlainText().endswith("\n$$\\frac{a}{b}$$")
        dlg.close()
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()
