"""During a running show, PageDown/PageUp drive the presentation from the code editor;
arrow keys keep moving the caret there."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import SessionState, WorkbenchMode


def _position(c) -> tuple:
    st = c.presentation.view_state()
    return st.slide_index, st.step_index


def test_page_keys_drive_the_show_from_the_editor(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    c = w.controller
    try:
        w.show()
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        assert c.presentation.view_state().deck_name, "the sample project should open its deck"
        ed = w.workbench.editor
        w.workbench.set_mode(WorkbenchMode.CODE)
        ed.setFocus()
        QApplication.processEvents()

        # No show running yet: PageDown belongs to the editor.
        before = _position(c)
        QTest.keyClick(ed, Qt.Key.Key_PageDown)
        QApplication.processEvents()
        assert _position(c) == before

        c.presentation.start_show(from_current=False)
        QApplication.processEvents()
        assert c.presentation.view_state().session_state is SessionState.RUNNING
        ed.setFocus()
        QApplication.processEvents()

        start = _position(c)
        QTest.keyClick(ed, Qt.Key.Key_PageDown)
        QApplication.processEvents()
        advanced = _position(c)
        assert advanced != start  # next build or next slide

        # Arrow keys stay with the editor: the caret moves, the show does not.
        caret = ed.textCursor().position()
        QTest.keyClick(ed, Qt.Key.Key_Right)
        QApplication.processEvents()
        assert _position(c) == advanced
        assert ed.textCursor().position() != caret or ed.document().characterCount() <= 1

        QTest.keyClick(ed, Qt.Key.Key_PageUp)
        QApplication.processEvents()
        assert _position(c) == start
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()
