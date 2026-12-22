"""Stage 4 (v2.7.0) Batch A UI tests: NewProjectWizard template picker & CourseViewDialog."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _flush() -> None:
    for _ in range(4):
        QApplication.processEvents()


def test_new_project_wizard_lists_templates_and_topic(tmp_path: Path) -> None:
    from ui.dialogs.new_project_wizard import NewProjectDialog

    _app()
    wiz = NewProjectDialog(default_parent_dir=tmp_path)
    try:
        wiz.show()
        _flush()
        assert hasattr(wiz, "cmb_template")
        assert hasattr(wiz, "ed_template_topic")
        # blank option + 4 built-ins
        assert wiz.cmb_template.count() >= 5
        idx = wiz.cmb_template.findData("python_lab")
        assert idx >= 0
        wiz.cmb_template.setCurrentIndex(idx)
        wiz.ed_template_topic.setText("Recursion")
        assert wiz.selected_template_id() == "python_lab"
        assert wiz.selected_topic() == "Recursion"
    finally:
        wiz.close()
        wiz.deleteLater()
        _flush()


def test_course_view_dialog_lists_reorders_opens_and_removes_refs(tmp_path: Path) -> None:
    from application.course_service import CourseService
    from ui.dialogs.course_view import CourseViewDialog

    _app()
    cdir = tmp_path / "course"
    l1 = tmp_path / "L1"
    l2 = tmp_path / "L2"
    l1.mkdir()
    l2.mkdir()
    svc = CourseService()
    cfile = svc.create_course(cdir, "Algorithms", code="CS201")
    svc.add_lesson_ref(cfile, title="Sorting", path=l1, week=1)
    svc.add_lesson_ref(cfile, title="Searching", path=l2, week=2)

    opened: list[Path] = []
    dlg = CourseViewDialog(cfile, svc)
    dlg.lesson_open_requested.connect(opened.append)
    try:
        dlg.show()
        _flush()
        assert dlg.table.rowCount() == 2
        assert "Sorting" in dlg.table.item(0, 1).text()
        assert "Ready" in dlg.table.item(0, 2).text()

        # Open lesson emits signal
        dlg.table.selectRow(0)
        dlg.btn_open.click()
        assert opened == [l1.resolve()]

        # Move second lesson up
        dlg.table.selectRow(1)
        dlg.btn_move_up.click()
        _flush()
        assert "Searching" in dlg.table.item(0, 1).text()

        # Remove reference leaves folder intact
        dlg.table.selectRow(0)
        dlg.btn_remove.click()
        _flush()
        assert dlg.table.rowCount() == 1
        assert l2.is_dir()
    finally:
        dlg.close()
        dlg.deleteLater()
        _flush()
