"""v2.9.1 stage 6: AI Studio's Welcome, Picture keys and Skills windows as drawn."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from application.ai_studio.service import AIStudioService
from application.ai_studio.skills import SkillLibrary
from infrastructure.ai_studio.secrets_store import MemorySecretStore


def _pump(n: int = 5) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _words(widget) -> list[str]:
    return [w.text() for w in widget.findChildren(QLabel) if w.isVisible() and w.text()]


@pytest.fixture()
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def service(app, tmp_path):
    svc = AIStudioService(secrets=MemorySecretStore(), skills=SkillLibrary(user_dir=tmp_path / "skills"))
    svc.bind_project(tmp_path)
    return svc


@pytest.fixture()
def page(service, tmp_path):
    from ui.ai_studio_page import AIStudioPage

    p = AIStudioPage(service, output_dir=tmp_path)
    p.resize(1200, 720)
    p.show()
    _pump()
    yield p
    p.wait_for_workers()
    p.close()
    p.deleteLater()


# -- Welcome -------------------------------------------------------------------------------------------


def _guide(page):
    page.btn_setup_guide.click()
    _pump()
    return page.setup_guide


def test_setup_guide_on_the_page_opens_the_welcome_window(page) -> None:
    guide = _guide(page)
    assert guide.isVisible() and guide.lbl_title.text() == "Welcome to AI Studio" and guide.lbl_purpose.text() == "Step 1 of 4"
    said = _words(guide)
    for text in ("Builds real, editable files", "Uses your own material", "Private by default"):
        assert text in said
    assert guide.btn_skip.text() == "Skip" and not guide.btn_back.isVisible()
    guide.btn_skip.click()
    assert not guide.isVisible()


def test_the_guide_sets_the_service_and_the_class_on_the_page(page, service) -> None:
    guide = _guide(page)
    guide.btn_next.click()
    assert guide.lbl_purpose.text() == "Step 2 of 4" and guide.btn_back.isVisible()
    assert not guide.ed_key.isVisible()  # nothing to paste for an offline draft
    guide.path_buttons["gemini"].click()
    assert [k for k, b in guide.path_buttons.items() if b.isChecked()] == ["gemini"] and guide.ed_key.isVisible()
    guide.ed_key.setText("g-key")
    guide.btn_next.click()
    assert page.cmb_provider.currentData() == "gemini" and page.chk_external.isChecked()
    assert service._secrets.get_secret("gemini_api_key") == "g-key" and guide.ed_key.text() == ""
    guide.ed_audience.setText("Second-year engineers")
    guide.spn_duration.setValue(30)
    guide.cmb_band.setCurrentIndex(guide.cmb_band.findData("advanced"))
    guide.btn_next.click()
    settings = page._collect_request("x").settings
    assert settings.audience == "Second-year engineers" and settings.duration_min == 30 and settings.learner_band.value == "advanced"
    assert guide.btn_next.text() == "Finish" and guide.btn_test.isVisible()
    guide.btn_next.click()
    assert not guide.isVisible()


def test_going_through_the_guide_keeps_the_teachers_own_words(page) -> None:
    page.cmb_band.set_own_words("Knows loops, new to arrays")
    page._set_audience("Adults at an evening class")
    guide = _guide(page)
    for _ in range(4):
        guide.btn_next.click()
    settings = page._collect_request("x").settings
    assert settings.level_note == "Knows loops, new to arrays" and settings.audience == "Adults at an evening class"


def test_the_free_account_choice_leads_to_the_web_steps(page) -> None:
    guide = _guide(page)
    guide.btn_next.click()
    guide.path_buttons["bridge"].click()
    guide.btn_next.click()
    assert page._mode == "bridge" and page.cmb_provider.currentData() == "local_offline"
    guide.reject()


def test_the_sample_lesson_is_built_offline_from_the_guide(page, monkeypatch) -> None:
    sent = []
    monkeypatch.setattr(page, "send_message", lambda: sent.append(page.prompt_edit.toPlainText()))
    guide = _guide(page)
    guide.path_buttons["gemini"].click()
    guide.go(3)
    guide.btn_sample.click()
    assert sent and "eigenvalues" in sent[0] and page.cmb_provider.currentData() == "local_offline" and page._mode == "build"
    assert not guide.isVisible()


# -- Picture keys -----------------------------------------------------------------------------------------


def test_picture_keys_are_named_and_never_shown(service) -> None:
    from application.ai_studio.service import PICTURE_SECRET_NAMES
    from ui.dialogs.ai_studio_extras import PictureKeysDialog

    account, token, pollinations = PICTURE_SECRET_NAMES
    keys = PictureKeysDialog(service)
    keys.show()
    _pump()
    said = _words(keys)
    assert keys.lbl_title.text() == "Picture keys"
    for text in ("Cloudflare account ID", "Cloudflare API token", "Pollinations key (optional)"):
        assert text in said
    assert {ed.placeholderText() for ed in keys.fields.values()} == {"Not saved"} and not keys.btn_remove_all.isEnabled()
    keys.fields[token].setText("cf-token")
    keys.btn_save.click()
    assert service.has_picture_secret(token) and not service.has_picture_secret(account)
    again = PictureKeysDialog(service)
    assert again.fields[token].text() == "" and again.fields[token].placeholderText() == "Saved. Type to replace it"
    assert again.fields[pollinations].placeholderText() == "Not saved" and again.btn_remove_all.isEnabled()
    again.close()


# -- Skills -------------------------------------------------------------------------------------------------


@pytest.fixture()
def skills(service):
    from ui.dialogs.skill_studio import SkillStudioDialog

    dlg = SkillStudioDialog(service.skills, confirm=lambda *_: True, open_folder=lambda _p: None)
    dlg.show()
    _pump()
    yield dlg
    dlg.close()


def test_skills_are_rows_with_a_plain_line_and_a_switch(skills, service) -> None:
    from ui.widgets.controls import Switch

    assert skills.lbl_title.text() == "Skills" and skills.width() == 640
    switch = skills.simple_checkboxes["replslide.lesson-planner"]
    assert isinstance(switch, Switch) and switch.accessibleName() == "Lesson planner" and switch.isChecked()
    said = _words(skills)
    assert "Lesson planner" in said and "Timed plans with goals, practice and a recap" in said
    switch.click()
    assert not service.skills.is_enabled("replslide.lesson-planner")


def test_every_built_in_skill_has_a_plain_line_and_a_picture(skills) -> None:
    from ui.labels.ai_studio import SKILL_LINES

    assert set(skills.simple_checkboxes) == set(SKILL_LINES)


def test_a_skill_of_my_own_shows_its_own_name_and_line(skills) -> None:
    pkg = skills.create_skill("Department notation")
    assert skills.view_mode == "advanced"  # its rules are written there
    skills.set_view_mode("simple")
    _pump()
    assert skills.simple_checkboxes[pkg.id].accessibleName() == "Department notation"


def test_search_finds_skills_by_name_line_and_use(skills) -> None:
    def shown() -> set[str]:
        return {sid.partition(".")[2] for sid, row in skills.simple_rows.items() if row.isVisible()}

    skills.ed_search.setText("answer keys")
    assert shown() == {"assessment-designer"}
    skills.ed_search.setText("LESSON pl")
    assert "lesson-planner" in shown() and "pptx-builder" not in shown()
    skills.ed_search.setText("zzz")
    assert shown() == set() and skills.lbl_none.isVisible()
    skills.ed_search.clear()
    assert len(shown()) == 12 and not skills.lbl_none.isVisible()


def test_search_works_in_the_advanced_list_too(skills) -> None:
    skills.set_view_mode("advanced")
    skills.ed_search.setText("answer keys")
    left = [skills.list_skills.item(i).text() for i in range(skills.list_skills.count()) if not skills.list_skills.item(i).isHidden()]
    assert len(left) == 1 and left[0].startswith("Assessment Designer")


def test_simple_and_advanced_each_have_room(skills) -> None:
    simple = skills.size()
    skills.btn_view_advanced.click()
    assert skills.width() >= 860 and skills.tabs.isVisible() and not skills.btn_add.isVisible()
    skills.btn_view_simple.click()
    assert skills.size() == simple


def test_add_a_skill_offers_a_new_one_or_a_folder(skills) -> None:
    assert [a.text() for a in skills.btn_add.menu().actions()] == ["New skill", "From a folder"]
