"""AI Studio background calls finish on a real thread (not only with run_sync in tests)."""
from __future__ import annotations

import gc
import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from application.ai_studio.service import AIStudioService
from ui.dialogs.ai_studio_dialog import AIStudioDialog


def _app():
    return QApplication.instance() or QApplication([])


def test_ask_ai_finishes_on_a_worker_thread(tmp_path: Path) -> None:
    """The worker used to be garbage-collected before it ran: Ask AI hung on "Choosing features..."."""
    _app()
    svc = AIStudioService()
    svc.bind_project(tmp_path)
    dlg = AIStudioDialog(svc, output_dir=tmp_path)
    try:
        assert dlg.run_sync is False
        dlg.show()
        dlg.ed_ask.setPlainText("Compare bubble sort and merge sort with timing measurements and a poll")
        dlg.btn_ask.click()
        gc.collect()  # what Python may do at any moment in the real app
        deadline = time.monotonic() + 10
        while dlg.list_advice.count() == 0 and time.monotonic() < deadline:
            QTest.qWait(50)
            gc.collect()
        assert dlg.list_advice.count() > 0, dlg.lbl_status.text()
        assert "suggested" in dlg.lbl_status.text()
        QTest.qWait(100)
        assert all(t.isFinished() for t, _w in dlg._threads)
    finally:
        dlg.close()
