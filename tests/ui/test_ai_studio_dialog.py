"""Headless Qt UI tests for AIStudioDialog, MainWindow integration, and MathInkDialog Stage 5."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from application.ai_studio.service import AIStudioService
from application.math_ink_stage5_service import MathInkStage5Pipeline, create_stage5_math_ink_service
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from ui.dialogs.ai_studio_dialog import AIStudioDialog
from ui.dialogs.math_ink_dialog import MathInkDialog


def _app():
    return QApplication.instance() or QApplication([])


def test_ai_studio_dialog_tabs_plan_build_revise_and_consent(tmp_path: Path, monkeypatch) -> None:
    _app()
    svc = AIStudioService()
    svc.bind_project(tmp_path)
    dlg = AIStudioDialog(svc, output_dir=tmp_path)
    try:
        dlg.show()
        tab_names = [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())]
        assert tab_names == ["Create", "Free Account", "Plan", "Research", "Build", "Preview", "Validate", "Package", "Ask AI"]

        dlg.prompt_edit.setPlainText("Prepare a 45-minute lecture on binary search with Python demo and poll")
        dlg._generate_plan()
        assert svc.state.plan is not None
        assert "binary search" in dlg.txt_plan.toPlainText().lower()

        # External transmission gate rejects if provider is switched without enabling checkbox
        idx_ext = dlg.cmb_provider.findData("openai_compatible")
        dlg.cmb_provider.setCurrentIndex(idx_ext)
        dlg.chk_external.setChecked(False)
        dlg._run_full_build()
        assert "disabled" in dlg.lbl_status.text().lower()

        # Decline confirmation modal when external transmission is enabled
        dlg.chk_external.setChecked(True)
        shown = []

        def _decline(box):
            shown.append((box.text(), box.detailedText()))
            return QMessageBox.StandardButton.No

        monkeypatch.setattr(QMessageBox, "exec", _decline)
        dlg._run_full_build()
        assert "declined" in dlg.lbl_status.text().lower()
        # The consent prompt carries the exact outbound message, not just a summary.
        assert shown and "No files are sent" in shown[0][0]
        assert "binary search" in shown[0][1].lower()

        # Offline local build synchronously via worker/service check + revise
        idx_local = dlg.cmb_provider.findData("local_offline")
        dlg.cmb_provider.setCurrentIndex(idx_local)
        svc.gather_research(dlg._collect_request())
        svc.build_artifacts(output_dir=tmp_path)
        dlg._refresh_views()
        assert dlg.list_built.count() >= 3

        dlg.ed_revise_slide_id.setText("s1_title")
        dlg.ed_revise_title.setText("Revised Binary Search Title")
        dlg._revise_slide()
        assert "Revised Binary Search Title" in dlg.txt_preview.toPlainText()
    finally:
        dlg.close()


def test_main_window_opens_ai_studio_command(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        w.show()
        assert "tools.ai_studio" in w._actions
        dlg = w._open_ai_studio(exec_dialog=False)
        assert dlg.tabs.count() == 9
        # first open: the setup guide is queued; closing it marks AI Studio as onboarded
        from PySide6.QtWidgets import QApplication

        QApplication.processEvents()
        guide = getattr(dlg, "onboarding", None)
        assert guide is not None and guide.isVisible()
        guide.reject()
        QApplication.processEvents()
        assert w.controller.settings.get("ai_studio.onboarded") is True
        dlg.close()
        dlg2 = w._open_ai_studio(exec_dialog=False)
        QApplication.processEvents()
        assert getattr(dlg2, "onboarding", None) is None  # not shown again
        dlg2.close()
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()


def test_math_ink_dialog_stage5_clean_and_revert() -> None:
    _app()
    svc = create_stage5_math_ink_service()
    pipe = MathInkStage5Pipeline()
    dlg = MathInkDialog(svc, stage5_pipeline=pipe, keep_original=False)
    try:
        dlg.show()
        # Draw a jittered horizontal bar (minus sign)
        pts = [QPoint(40, 90), QPoint(80, 93), QPoint(120, 88), QPoint(160, 92), QPoint(200, 90)]
        QTest.mousePress(dlg.canvas, Qt.MouseButton.LeftButton, pos=pts[0])
        for p in pts[1:-1]:
            QTest.mouseMove(dlg.canvas, p)
        QTest.mouseRelease(dlg.canvas, Qt.MouseButton.LeftButton, pos=pts[-1])
        QApplication.processEvents()

        dlg.recognise()
        assert dlg.recognition is not None and dlg.recognition.ok

        dlg.clean_strokes()
        assert dlg.btn_revert_strokes.isEnabled()
        dlg.revert_raw_strokes()
        assert not dlg.btn_revert_strokes.isEnabled()
    finally:
        dlg.close()
