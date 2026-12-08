"""P3-25: start a poll from the app; the Stage panel hides bars until Reveal; Stop sharing ends the poll."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application


def test_poll_panel_reveal_and_end(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    c = w.controller
    try:
        w.show()
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        assert w.polls_ui.start() is False  # needs Classroom Share
        c.share.start("127.0.0.1", port=0)

        def fill(dlg):
            dlg.question.setText("What does it print?")
            dlg.options.setPlainText("3\n6\n9")
            return True

        w.polls_ui.choose = fill
        assert w.polls_ui.start() is True
        QApplication.processEvents()
        panel = w.polls_ui.panel
        assert panel.isVisible() and "0 answers" in panel.lbl.text() and panel.bars.bar_count() == 0
        poll = c.polls.poll
        poll.vote("devA", 1)
        poll.vote("devB", 1)
        c.polls.reveal()
        QApplication.processEvents()
        assert panel.bars.bar_count() == 3 and "2 answers" in panel.lbl.text()
        panel.btn_close.click()
        assert not c.polls.poll.open and not panel.btn_close.isEnabled()
        panel.btn_save.click()
        assert (c.projects.root / ".pw" / "poll_results.jsonl").is_file()
        w.share_ui.stop()  # stopping the share ends the poll
        QApplication.processEvents()
        assert c.polls.poll is None and not panel.isVisible()
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()
