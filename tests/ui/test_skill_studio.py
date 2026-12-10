"""Headless tests for Skill Studio and its hooks in AI Studio and the main window."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QCheckBox, QSpinBox

from application.ai_studio.service import AIStudioService
from application.ai_studio.skills import SkillLibrary
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from ui.dialogs.ai_studio_dialog import AIStudioDialog
from ui.dialogs.skill_studio import SkillStudioDialog


def _app():
    return QApplication.instance() or QApplication([])


def test_skill_studio_lists_toggles_and_edits_settings(tmp_path: Path) -> None:
    _app()
    lib = SkillLibrary(user_dir=tmp_path / "skills")
    opened: list[Path] = []
    dlg = SkillStudioDialog(lib, confirm=lambda *_: True, open_folder=opened.append)
    try:
        dlg.show()
        assert dlg.list_skills.count() == 12
        dlg.select_skill("replslide.presentation-design")
        assert "Presentation Design" in dlg.lbl_title.text()
        html = dlg.txt_overview.toHtml()
        assert "hunkim/slide-skill" in html and "MIT" in html
        # switch off from the list
        item = dlg.item_for("replslide.visual-explainer")
        item.setCheckState(Qt.CheckState.Unchecked)
        assert not lib.is_enabled("replslide.visual-explainer")
        # settings form follows the manifest and saves through the library
        spin = dlg.setting_widgets["max_prose_words"]
        assert isinstance(spin, QSpinBox)
        spin.setValue(55)
        assert lib.settings_for("replslide.presentation-design")["max_prose_words"] == 55
        dlg.btn_reset_settings.click()
        assert lib.settings_for("replslide.presentation-design")["max_prose_words"] == 40
        assert isinstance(dlg.setting_widgets["require_action_titles"], QCheckBox)
        # files tab shows the reference notes
        names = [dlg.list_files.item(i).text() for i in range(dlg.list_files.count())]
        assert any("layout-choice.md" in n for n in names)
        # the request preview explains which skills would run and why
        dlg.ed_try.setText("Write a lesson plan for teaching linked lists")
        dlg.btn_try.click()
        out = dlg.txt_try.toPlainText()
        assert "Lesson Planner" in out and "PPTX Builder" not in out
        dlg.btn_folder.click()
        assert opened and opened[-1].name == "presentation-design"
    finally:
        dlg.close()


def test_skill_studio_customize_reset_create_and_remove(tmp_path: Path) -> None:
    _app()
    lib = SkillLibrary(user_dir=tmp_path / "skills")
    dlg = SkillStudioDialog(lib, confirm=lambda *_: True, open_folder=lambda _p: None)
    try:
        dlg.show()
        dlg.select_skill("replslide.lesson-planner")
        assert not dlg.btn_reset.isEnabled() and not dlg.btn_remove.isEnabled()
        text = dlg.ed_instructions.toPlainText()
        dlg.ed_instructions.setPlainText(text.replace("## Brief for the AI\n", "## Brief for the AI\n\nAlways add a homework line.\n", 1))
        dlg.btn_save_instructions.click()
        assert lib.get("replslide.lesson-planner").origin == "customized"
        assert "your copy" in dlg.item_for("replslide.lesson-planner").text()
        assert dlg.btn_reset.isEnabled()
        dlg.btn_reset.click()
        assert lib.get("replslide.lesson-planner").origin == "bundled"
        # a broken manifest is refused with a message, nothing is written
        dlg.ed_manifest.setPlainText("{broken")
        dlg.btn_save_manifest.click()
        assert dlg.lbl_status.text().startswith("Not saved")
        assert lib.get("replslide.lesson-planner").origin == "bundled"
        # new skill from the template, then remove it
        pkg = dlg.create_skill("Department notation")
        assert pkg is not None and dlg.item_for("user.department-notation") is not None
        assert dlg.btn_remove.isEnabled()
        dlg.btn_remove.click()
        assert lib.get("user.department-notation") is None
        assert (tmp_path / "skills" / "_removed").is_dir()
        # importing a folder that is not a skill reports, not crashes
        empty = tmp_path / "empty"
        empty.mkdir()
        assert dlg.import_folder(empty) is None and dlg.lbl_status.text().startswith("Not imported")
    finally:
        dlg.close()


def test_ai_studio_create_tab_carries_style_depth_tone_and_interactivity(tmp_path: Path, monkeypatch) -> None:
    _app()
    svc = AIStudioService(skills=SkillLibrary(user_dir=tmp_path / "skills"))
    svc.bind_project(tmp_path)
    dlg = AIStudioDialog(svc, output_dir=tmp_path)
    try:
        dlg.show()
        for combo, value in ((dlg.cmb_style, "concise_reference"), (dlg.cmb_depth, "deep"), (dlg.cmb_tone, "formal"), (dlg.cmb_interactivity, "high")):
            idx = combo.findData(value)
            assert idx >= 0, value
            combo.setCurrentIndex(idx)
        req = dlg._collect_request()
        s = req.settings
        assert (s.presentation_style, s.technical_depth, s.tone, s.interactivity_level) == ("concise_reference", "deep", "formal", "high")
        # the plan view lists the skills the request switches on
        dlg.prompt_edit.setPlainText("Prepare a 40-minute lecture on binary search with an editable PPTX")
        dlg._generate_plan()
        assert "Presentation Design" in dlg.txt_plan.toPlainText()
        # the Skills… button opens Skill Studio on the same library
        monkeypatch.setattr(SkillStudioDialog, "exec", lambda self: 0)
        dlg.btn_skills.click()
        assert isinstance(dlg.skill_studio, SkillStudioDialog) and dlg.skill_studio._lib is svc.skills
        dlg.skill_studio.close()
        # rendering without a deck explains what to do first
        dlg.btn_render_qa.click()
        assert "Build the deck first" in dlg.lbl_status.text()
    finally:
        dlg.close()


def test_main_window_skill_studio_command(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        w.show()
        assert "tools.skill_studio" in w._actions
        dlg = w._open_skill_studio(exec_dialog=False)
        assert dlg.list_skills.count() == 12
        # safe mode keeps the teacher's skill folder out of play
        assert w.controller.ai_studio.skills.user_dir is None
        dlg.close()
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()
