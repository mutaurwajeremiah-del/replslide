"""P2-13: the packager dialog previews before writing and exports a zip."""
from __future__ import annotations

import os
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application


def test_packager_from_sample_project(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        w.show()
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        dlg = w._open_lesson_packager(exec_dialog=False)
        assert dlg is not None and dlg.slide_list.count() > 0 and dlg.starter_list.count() >= 2
        assert not dlg.chk_notes.isChecked()
        names = dlg.plan.names()
        assert "README.md" in names and not any(n.startswith("notes/") for n in names)
        dlg.slide_list.item(0).setCheckState(Qt.CheckState.Unchecked)
        dlg.chk_end.setChecked(True)
        names2 = dlg.refresh_preview().names()
        assert any(n.startswith("final/") for n in names2) and "notes/notes.html" in names2
        assert dlg.preview.topLevelItemCount() > 0 and "files" in dlg.lbl_total.text()
        out = dlg.export_to(tmp_path / "pack.zip")
        with zipfile.ZipFile(out) as zf:
            assert "pack/README.md" in zf.namelist()
        dlg.close()
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()
