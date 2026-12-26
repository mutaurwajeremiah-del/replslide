"""v2.9.1 AI Studio as drawn: choices beside the words, one build card, results in plain names, and a clear check before sending."""
from __future__ import annotations

import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from application.ai_studio.consent import TransmissionManifest
from application.ai_studio.service import AIStudioService
from domain.ai_studio.models import StudioSettings
from infrastructure.ai_studio.secrets_store import MemorySecretStore
from theme.palette import ThemeManager
from theme.tokens import ThemeTokens
from ui import ai_studio_parts as parts
from ui.ai_studio_page import AIStudioPage

ROOT = Path(__file__).resolve().parents[2]
LESSON = "Sorting for first-years, with slides, a C demo and a poll"


@pytest.fixture()
def make(tmp_path: Path):
    app = QApplication.instance() or QApplication([])
    ThemeManager(app, ThemeTokens.load(ROOT / "design" / "design_tokens.json")).apply("dark")
    pages = []

    def build(**kw) -> AIStudioPage:
        svc = AIStudioService(secrets=MemorySecretStore())
        svc.bind_project(tmp_path)
        kw.setdefault("privacy_banner_dismissed", True)
        p = AIStudioPage(svc, output_dir=tmp_path, **kw)
        p.resize(1366, 740)
        p.show()
        app.processEvents()
        pages.append(p)
        return p

    yield build
    for p in pages:
        p.wait_for_workers()
        p.close()
        p.deleteLater()
    app.processEvents()


def _wait(page: AIStudioPage) -> None:
    end = time.monotonic() + 60
    while (page._worker_thread is not None or page._busy) and time.monotonic() < end:
        QTest.qWait(20)
    QApplication.processEvents()


def _soon(what, ms: int = 2000) -> bool:
    for _ in range(ms // 10):
        if what():
            return True
        QTest.qWait(10)
    return bool(what())


def _built(page: AIStudioPage) -> AIStudioPage:
    page.prompt_edit.setPlainText(LESSON)
    page.send_message()
    _wait(page)
    return page


def _said(w) -> str:
    return "\n".join(x.text() for x in w.findChildren(QLabel) if not x.isHidden())


# -- the start ---------------------------------------------------------------------------


def test_class_level_and_time_sit_in_the_box_and_the_rest_behind_more_options(make):
    page = make()
    assert [page.cmb_audience.currentText(), page.cmb_band.currentText(), page.spn_duration.currentText()] == ["First-year students", "Novice", "50 min"]
    assert not page.advanced_fold.is_open() and page.btn_more_options.text() == "More options"
    page.btn_more_options.click()
    assert page.advanced_fold.is_open()
    for box in (page.cmb_mode, page.cmb_style, page.cmb_depth, page.cmb_tone, page.cmb_interactivity, page.cmb_theme):
        assert page.advanced_fold.body.isAncestorOf(box)


def test_every_menu_but_the_slide_design_takes_own_words(make):
    page = make()
    for box in (page.cmb_audience, page.cmb_band, page.cmb_mode, page.cmb_style, page.cmb_depth, page.cmb_tone, page.cmb_interactivity):
        assert box.own_name, box.accessibleName()
    assert not page.cmb_theme.own_name


def test_own_words_are_saved_sent_and_come_back(make):
    saved: dict[str, object] = {}
    page = make(on_setting_changed=lambda k, v: saved.__setitem__(k, v))
    page.cmb_band.set_own_words("Knows loops, new to arrays")
    page.cmb_audience.set_own_words("Adults at an evening class")
    page.cmb_tone.set_own_words("Warm and slow")
    assert saved["ai_studio.level_note"] == "Knows loops, new to arrays"
    assert saved["ai_studio.audience"] == "Adults at an evening class" and saved["ai_studio.tone_note"] == "Warm and slow"
    req = page._collect_request(LESSON)
    assert req.settings.audience == "Adults at an evening class" and req.settings.level_note == "Knows loops, new to arrays"
    assert "Warm and slow" in page._service.bridge_prompt(req)
    again = make(initial_settings=req.settings)
    assert again.cmb_audience.own_words() == "Adults at an evening class"
    assert again.cmb_band.currentText() == "Custom level" and again.cmb_tone.own_words() == "Warm and slow"


def test_choosing_from_the_list_again_forgets_the_own_words(make):
    saved: dict[str, object] = {}
    page = make(on_setting_changed=lambda k, v: saved.__setitem__(k, v), initial_settings=StudioSettings(level_note="Knows loops"))
    page.cmb_band._on_picked(2)
    assert saved["ai_studio.level_note"] == "" and saved["ai_studio.learner_band"] == "advanced"


def test_an_audience_saved_by_an_older_version_is_kept(make):
    page = make(initial_settings=StudioSettings(audience="Nurses, second term"))
    assert page.cmb_audience.own_words() == "Nurses, second term"
    assert page._collect_request("x").settings.audience == "Nurses, second term"


def test_the_length_reaches_the_request(make):
    saved: dict[str, object] = {}
    page = make(on_setting_changed=lambda k, v: saved.__setitem__(k, v))
    page.spn_duration.setValue(90)
    assert saved["ai_studio.duration_min"] == 90 and page._collect_request("x").settings.duration_min == 90


# -- making a lesson ------------------------------------------------------------------------


def test_a_finished_build_is_one_card_with_plain_numbers(make):
    page = _built(make())
    msgs = page._current_chat().messages
    assert [m.role for m in msgs] == ["user", "progress"], "no second list of steps under the card"
    card = page.build_progress_card
    assert card.lbl_title.text().startswith("Made ") and card.lbl_right.text().startswith("Took ")
    text = _said(card)
    assert "goals" in text and "{" not in text
    assert all(card.stage_rows[k].btn_inspect.isVisibleTo(card) for k in ("plan", "research", "build", "validate"))
    assert [k for k, r in card.stage_rows.items() if r.btn_retry.isVisibleTo(card)] == ["validate"]


def test_a_second_build_does_not_rewrite_the_first_ones_card(make):
    page = _built(make())
    first = page.build_progress_card.lbl_title.text()
    page.new_lesson()
    page.prompt_edit.setPlainText("Binary search")
    page.send_message()
    _wait(page)
    page.list_chats.setCurrentRow(1)
    assert page._current_chat().title.startswith("Sorting") and page.build_progress_card.lbl_title.text() == first
    assert not page.build_progress_card.stage_rows["plan"].btn_inspect.isVisibleTo(page.build_progress_card), "its files are no longer the ones shown"


def test_a_failed_step_offers_to_try_again_or_finish_offline(make, monkeypatch):
    page = make()
    service = page._service
    real = service.build_artifacts

    def broken(**kw):
        service._set_stage_run("build", "failed", error="Gemini did not answer. Check the internet.")
        raise RuntimeError("Gemini did not answer. Check the internet.")

    monkeypatch.setattr(service, "build_artifacts", broken)
    _built(page)
    row = page.build_progress_card.stage_rows["build"]
    assert page.build_progress_card.lbl_title.text() == "The build stopped" and page.build_progress_card.lbl_right.text() == "Step 3 of 4"
    assert "Gemini did not answer" in row.lbl_status.text()
    assert row.btn_retry.isVisibleTo(row)
    monkeypatch.setattr(service, "build_artifacts", real)
    page.finish_offline()
    _wait(page)
    assert page.build_progress_card.lbl_title.text().startswith("Made ")
    assert service.state.built_files


def test_the_list_says_how_far_each_lesson_is(make):
    page = make()
    line = lambda: page.list_chats.item(0).data(parts.LINE_ROLE)  # noqa: E731
    assert line() == "Not built yet"
    _built(page)
    assert "today" in line() and page.lbl_lesson_title.text().startswith("Sorting for first-years")


def test_pinning_keeps_the_same_lesson_open(make):
    page = make()
    page._current_chat().title = "First"
    page.new_lesson()
    page._current_chat().title = "Second"
    page.list_chats.setCurrentRow(1)
    assert page._current_chat().title == "First"
    page._toggle_pin_current_chat()
    assert page._current_chat().title == "First" and page.list_chats.currentRow() == 0


# -- results -------------------------------------------------------------------------------------


def test_results_are_named_in_plain_words_with_a_picture_of_each_slide(make):
    page = _built(make())
    page.set_preview_open(True)
    names = [page.artifact_list.item(i).text() for i in range(page.artifact_list.count())]
    assert names[0] == "Slides" and "Lesson plan" in names and not any("_" in n or "/" in n or "\\" in n for n in names)
    pane = page.preview_pane
    assert pane.picture_box.isVisible() and pane.lbl_slide.text().startswith("Slide 1 of ")
    pane.btn_after.click()
    assert pane.lbl_slide.text().startswith("Slide 2 of ")
    first = pane.picture.grab().toImage()
    pane.btn_after.click()
    assert pane.picture.grab().toImage() != first


def test_view_opens_the_step_in_words(make):
    page = _built(make())
    page.build_progress_card.stage_rows["plan"].btn_inspect.click()
    assert page.preview_pane.isVisible() and page.btn_toggle_preview.isChecked()
    assert "Goals" in page.preview_text.toPlainText() and "{" not in page.preview_text.toPlainText()


def test_results_leave_room_for_the_lesson_in_a_narrow_window(make):
    page = make()
    page.resize(1000, 640)
    page.set_preview_open(True)
    QApplication.processEvents()
    assert page.sidebar.isHidden() and page.thread_scroll.width() >= 480
    page.set_preview_open(False)
    assert not page.sidebar.isHidden()


# -- a web AI account -------------------------------------------------------------------------------


def _step_state(page) -> list[bool]:
    card = page.bridge_card
    return [w.isEnabled() for w in (card.btn_copy, card.site_buttons[0], card.ed_reply)]


def test_web_mode_shows_the_steps_at_once_and_wakes_them_when_the_lesson_is_described(make):
    page = make()
    page.btn_bridge.click()
    card = page.bridge_card
    assert card.isVisible() and not page.btn_send.isVisible() and _step_state(page) == [False] * 3
    page.prompt_edit.setPlainText(LESSON)
    assert _step_state(page) == [True] * 3 and "Lesson described" in _said(card)
    assert not card.btn_build.isEnabled()
    card.ed_reply.setPlainText("{}")
    assert card.btn_build.isEnabled()
    page.prompt_edit.clear()
    assert _step_state(page) == [False] * 3


def test_the_copy_uses_the_choices_of_that_moment_and_says_when_they_changed(make):
    page = make()
    page.btn_bridge.click()
    page.prompt_edit.setPlainText(LESSON)
    page.bridge_card.btn_copy.click()
    assert "Duration: 50 minutes" in QGuiApplication.clipboard().text()
    assert page.bridge_card.lbl_copied.text() == "Copied"
    page.spn_duration.setValue(30)
    assert page.bridge_card.lbl_copied.text() == "Changed, copy again"
    page.bridge_card.btn_copy.click()
    assert "Duration: 30 minutes" in QGuiApplication.clipboard().text() and page.bridge_card.lbl_copied.text() == "Copied"


def test_enter_in_web_mode_goes_to_copy_and_sends_nothing(make):
    page = make()
    page.btn_bridge.click()
    page.prompt_edit.setPlainText(LESSON)
    page.prompt_edit.setFocus()
    QTest.keyClick(page.prompt_edit, Qt.Key.Key_Return)
    assert page.prompt_edit.toPlainText() == LESSON and page.bridge_card.btn_copy.hasFocus()
    assert page._current_chat().messages == []


def test_a_bad_answer_stays_in_the_box_to_be_put_right(make):
    page = make()
    page.btn_bridge.click()
    page.prompt_edit.setPlainText(LESSON)
    page.bridge_card.ed_reply.setPlainText("Sorry, I cannot do that.")
    page.bridge_card.btn_build.click()
    _wait(page)
    if page.build_progress_card is None or page._service.state.extra.get("stage_runs", {}).get("build", {}).get("status") == "failed":
        assert page.bridge_card.ed_reply.toPlainText() == "Sorry, I cannot do that."
        assert page.prompt_edit.toPlainText() == LESSON


# -- tools, service and sending ------------------------------------------------------------------------


def test_find_tools_offers_rows_that_open(make):
    opened: list[str] = []
    page = make(on_run_command=opened.append)
    page.btn_mode_ask.click()
    assert page.prompt_edit.placeholderText() == "Ask what ReplSlide can do for your lesson"
    page.prompt_edit.setPlainText("How can I show recursion live?")
    page.send_message()
    _wait(page)
    (card,) = page.findChildren(parts.ToolsCard)
    assert "fit" in card.lbl_title.text() and card.open_buttons
    assert opened == []
    card.open_buttons[0].click()
    assert len(opened) == 1


def test_the_service_panel_shows_only_what_that_service_needs(make):
    page = make()
    page._show_provider_popover()
    pop = page.provider_popover
    assert not pop.details.isVisible(), "an offline draft needs no key"
    pop.rows["gemini"].click()
    assert page.cmb_provider.currentData() == "gemini"
    assert pop.ed_key.isVisible() and not pop.ed_endpoint.isVisible()
    pop.rows["ollama_local"].click()
    assert not pop.ed_key.isVisible() and pop.ed_endpoint.isVisible()
    pop.close()


def test_the_top_says_who_will_get_the_words(make):
    page = make()
    assert page.lbl_where.text() == "Offline draft, nothing sent"
    page.cmb_provider.setCurrentIndex(page.cmb_provider.findData("gemini"))
    assert page.lbl_where.text() == "Gemini, needs a key"
    page._service._secrets.set_secret("ai_studio.gemini.api_key", "k" * 24)
    page._refresh_provider_badges()
    if page._service.has_api_key("gemini"):
        assert page.lbl_where.text() == "Gemini, sending is off"
        page.chk_external.setChecked(True)
        assert page.lbl_where.text() == "Gemini, asks before sending"


def _manifest(**kw) -> TransmissionManifest:
    base = dict(provider_id="gemini", destination_host="generativelanguage.googleapis.com",
                data_categories=["teacher request text", "lesson settings (audience, level, duration, approach, language)", "excerpts of attached files"],
                file_names=["week3_notes.pdf"], total_bytes=10, digest="d", summary="s", preview="Teacher request: Sorting\nTone: Warm and slow")
    return TransmissionManifest(**{**base, **kw})


def test_the_check_names_the_place_the_files_and_the_exact_words(make):
    page = make()
    box = parts.SendCheck(_manifest(), "Gemini", parent=page)
    text = _said(box)
    assert "Send this to Gemini?" in text and "generativelanguage.googleapis.com" in text and "week3_notes.pdf" in text
    assert "Warm and slow" in box.ed_message.toPlainText()
    assert box.btn_keep.isDefault() and not box.btn_send.isDefault()
    box.show()
    QTest.keyClick(box, Qt.Key.Key_Return)
    assert box.result() == 0
    box.deleteLater()


def test_a_category_the_app_does_not_know_is_still_shown(make):
    page = make()
    box = parts.SendCheck(_manifest(data_categories=["current slide titles"], file_names=[]), "Claude", parent=page)
    assert "Current slide titles" in box.lines
    box.deleteLater()


def test_nothing_is_sent_without_a_yes(make, monkeypatch):
    page = make(initial_settings=StudioSettings(provider_id="gemini", allow_external_transmission=True))
    monkeypatch.setattr(parts.SendCheck, "agreed", lambda _self: False)
    page.prompt_edit.setPlainText(LESSON)
    page.send_message()
    assert page._current_chat().messages == [] and page.prompt_edit.toPlainText() == LESSON
    assert page.lbl_status.text() == "Nothing was sent."


# -- found while looking at real pictures ------------------------------------------------


def test_the_menus_show_their_whole_words_and_one_line_needs_no_scrollbar(make):
    from PySide6.QtWidgets import QStyle, QStyleOptionComboBox

    page = make()
    for box in (page.cmb_audience, page.cmb_band, page.spn_duration):
        opt = QStyleOptionComboBox()
        box.initStyleOption(opt)
        room = box.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, opt, QStyle.SubControl.SC_ComboBoxEditField, box)
        assert room.width() >= box.fontMetrics().horizontalAdvance(box.currentText()), box.currentText()
    assert not page.prompt_edit.verticalScrollBar().isVisible()
    page.prompt_edit.setPlainText("\n".join("A longer lesson" for _ in range(4)))
    QApplication.processEvents()
    assert not page.prompt_edit.verticalScrollBar().isVisible()
    page.prompt_edit.setPlainText("\n".join("A longer lesson" for _ in range(20)))
    QApplication.processEvents()
    assert page.prompt_edit.verticalScrollBar().isVisible()


def test_more_options_closes_again_with_animation_on(make, monkeypatch):
    from ui import motion

    monkeypatch.setattr(motion, "is_motion_suppressed", lambda: False)
    monkeypatch.setattr(motion, "is_reduced_motion", lambda: False)
    page = make()
    page.btn_more_options.click()
    assert _soon(lambda: page.advanced_fold.body.height() > 80)
    page.btn_more_options.click()
    assert _soon(lambda: not page.advanced_fold.body.isVisible())
