"""P4-31: Clip Studio drafts scenes from the sample lesson, edits them and exports through the service."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application


def test_draft_edit_and_export(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    c = w.controller
    try:
        w.show()
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        c.settings.set("clip.narration", False)
        dlg = w._open_clip_studio(exec_dialog=False)
        kinds = [s.kind for s in dlg.plan.scenes]
        assert kinds[0] == "title" and "code" in kinds
        notes = [s for s in dlg.plan.scenes if s.kind == "notes"]
        assert all(not s.enabled for s in notes)  # private by default
        dlg.list.setCurrentRow(0)
        dlg.ed_narr.setPlainText("Today we time two sorting programs.")
        assert dlg.plan.scenes[0].narration.startswith("Today") and "scenes" in dlg.lbl_total.text()
        dlg.chk_auto.setChecked(False)
        dlg.spin_dur.setValue(4.0)
        assert dlg.plan.scenes[0].duration_s == 4.0
        assert dlg.preview.pixmap() is not None and not dlg.preview.pixmap().isNull()
        dlg.rad_tall.setChecked(True)
        assert dlg.plan.size == (1080, 1920)
        dlg._move(1)
        assert dlg.plan.scenes[1].kind == "title" and dlg.list.currentRow() == 1
        dlg._move(-1)
        # keep the clip short: only the title and the code card
        for i in range(dlg.list.count()):
            keep = dlg.plan.scenes[i].kind in ("title", "code")
            dlg.list.item(i).setCheckState(Qt.CheckState.Checked if keep else Qt.CheckState.Unchecked)
        cards = dlg.render_cards()
        assert len(cards) == 2 and QImage(cards[0]).size().width() == 1080
        out = tmp_path / "clip.mp4"
        dlg.pick_path = lambda: str(out)
        if shutil.which("ffmpeg"):
            assert dlg.export()
            c.clips.join(120)
            for _ in range(20):
                QApplication.processEvents()
            assert out.is_file() and (tmp_path / "clip.srt").is_file(), dlg.lbl_state.text()
            assert "Exported" in dlg.lbl_state.text()
        else:
            assert not dlg.export() and "ffmpeg was not found" in dlg.lbl_state.text()
        QImage(cards[1]).save(str(tmp_path / "themed_card.png"))
        dlg.close()
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()
