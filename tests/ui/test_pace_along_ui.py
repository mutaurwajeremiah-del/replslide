"""P2-12: Ctrl+Shift+Space types from the reference; any key interrupts; one undo step."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from application.keyboard_router import default_bindings
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application


def _wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def test_pace_along_types_interrupts_and_undoes(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        w.show()
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        assert default_bindings().get("Ctrl+Shift+Space") == "edit.pace_along"
        ref = "int main(void) {\n    int total = 0;\n    return total;\n}\n"
        boot.controller.reference_sources = lambda: [("ref.c", ref)]
        ed = w.workbench.editor
        ed.setPlainText("int main(void) {\n    ")
        cur = ed.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        ed.setTextCursor(cur)
        w.pace_along._base_ms = lambda: 10
        assert w.execute_command("edit.pace_along")
        # Wait for typing to finish rather than a fixed 600 ms: on a busy machine the
        # 10 ms timer ticks run late (HP-005).
        for _ in range(100):
            _wait(50)
            if not w.pace_along.active:
                break
        assert ed.toPlainText().endswith("int total = 0;")
        assert not w.pace_along.active
        ed.undo()
        assert ed.toPlainText() == "int main(void) {\n    "  # one undo step

        # Interrupt: any key stops typing.
        ed.moveCursor(ed.textCursor().MoveOperation.End)
        w.pace_along._base_ms = lambda: 60
        assert w.pace_along.start()
        _wait(150)
        QTest.keyClick(ed, Qt.Key.Key_Shift)
        typed = ed.toPlainText()
        _wait(300)
        assert not w.pace_along.active and ed.toPlainText() == typed
        assert len(typed) < len("int main(void) {\n    int total = 0;")
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()
