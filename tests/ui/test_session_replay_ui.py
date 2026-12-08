"""P3-22: recording indicator, replay viewer (read-only, diff, chapters) and export from the app."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from application.session_recorder import RecorderState
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application


def test_record_scrub_chapter_export_delete(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        w.show()
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        c = w.controller
        ind = w.replay.indicator
        assert not ind.isVisible() and c.recorder is None  # off by default
        key = c.tabs.active
        before = c.buffer_text(key)
        w.execute_command("session.record")
        QApplication.processEvents()
        assert c.recorder.state is RecorderState.RECORDING and ind.isVisible() and "REC" in ind.chip.text()
        c.update_buffer(key, before + "\n// step 1\n")
        w.replay.ask_text = lambda *_a: "Bubble sort"
        assert w.replay.add_chapter() is True
        c.update_buffer(key, before + "\n// step 1\n// step 2\n")
        ind.btn_pause.click()
        QApplication.processEvents()
        assert c.recorder.state is RecorderState.PAUSED and "PAUSED" in ind.chip.text()
        ind.btn_pause.click()
        assert c.recorder.state is RecorderState.RECORDING
        assert (c.projects.root / ".pw" / "session_timeline.jsonl").is_file()

        w.replay.exec_dialogs = False
        dlg = w.replay.open_replay()
        assert dlg.view.isReadOnly() and dlg.file_combo.findText(key) >= 0
        dlg.file_combo.setCurrentIndex(dlg.file_combo.findText(key))
        dlg.slider.setValue(0)
        assert dlg.view.toPlainText() == before
        assert "+// step 2" in dlg.diff.toPlainText()
        dlg.search.setText("bubble")
        assert dlg.chapters.count() == 1
        dlg.chapters.itemClicked.emit(dlg.chapters.item(0))
        assert "// step 1" in dlg.view.toPlainText() and "// step 2" not in dlg.view.toPlainText()

        out = tmp_path / "replay.html"
        w.replay.pick_save_path = lambda _n: str(out)
        assert w.replay.export(dlg.session) == str(out)
        page = out.read_text(encoding="utf-8")
        assert "Bubble sort" in page and "https://" not in page
        dlg.close()

        w.replay.confirm = lambda *_a: True
        assert w.replay.delete_current() is True
        QApplication.processEvents()
        assert c.recorder.state is RecorderState.OFF and not ind.isVisible()
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()
