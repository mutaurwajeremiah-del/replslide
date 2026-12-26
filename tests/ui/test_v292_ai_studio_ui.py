"""v2.9.2 AI Studio page: change a lesson by asking, undo it, and say honestly what is sent."""
from __future__ import annotations

import dataclasses
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit"))

import pytest
from PySide6.QtCore import Qt, QThread
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox, QWidget

from application.ai_studio.consent import ConsentToken
from application.ai_studio.local_models import LocalModel
from application.ai_studio.service import AIStudioService
from contracts.errors import AppError
from domain.ai_studio.models import StudioSettings
from infrastructure.ai_studio.secrets_store import MemorySecretStore
from test_v292_ai_slides import DRAFT
from test_v292_follow_up import _calls, _lesson, _says, _wire_up
from ui.ai_studio_changes import AssistantDialog, ChangeCard
from ui.ai_studio_page import AIStudioPage, _ChatMessage
from ui.ai_studio_parts import LINE_ROLE, SendCheck

RETITLE = ("update_slide", {"number": 3, "title": "A guessing game"})


def _page(tmp_path: Path, svc: AIStudioService, **kw) -> AIStudioPage:
    QApplication.instance() or QApplication([])
    settings = svc.state.request.settings if svc.state.request else StudioSettings()
    page = AIStudioPage(svc, output_dir=tmp_path, initial_settings=settings, **kw)
    page.show()
    QApplication.processEvents()
    return page


@pytest.fixture(autouse=True)
def _no_box_waits_for_a_click(monkeypatch):
    monkeypatch.setattr(QMessageBox, "exec", lambda _box: QMessageBox.StandardButton.No)
    monkeypatch.setattr(SendCheck, "exec", lambda _window: QDialog.DialogCode.Rejected)


def _checks(monkeypatch) -> list:
    """The windows that asked before sending; each is answered "Don't send"."""
    seen: list = []
    monkeypatch.setattr(SendCheck, "exec", lambda window: seen.append(window) or QDialog.DialogCode.Rejected)
    return seen


@pytest.fixture()
def made(tmp_path: Path):
    pages = []

    def make(svc=None, **kw):
        if svc is None:
            svc = _lesson(tmp_path)
        page = _page(tmp_path, svc, **kw)
        pages.append(page)
        return page, svc

    yield make
    for p in pages:
        deadline = time.monotonic() + 60  # destroying the page under a running build would crash
        while any(not t.isFinished() for t, _w in p._threads) and time.monotonic() < deadline:
            QTest.qWait(30)
        p.wait_for_workers()
        p.close()
        p.deleteLater()
    QApplication.processEvents()


def _agree(page: AIStudioPage, asked: list | None = None) -> None:
    def confirm(manifest, provider_id):
        if asked is not None:
            asked.append(manifest)
        return ConsentToken(manifest.digest, provider_id, True)

    page._confirm_external = confirm


def _until(condition, seconds: float = 15.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        # not QTest.qWait: it keeps Python's lock while it waits, so a worker writing the lesson crawls
        QApplication.processEvents()
        time.sleep(0.01)
    assert condition()


def _shown(page: AIStudioPage, kind):
    items = (page.thread_items_layout.itemAt(i).widget() for i in range(page.thread_items_layout.count()))
    return [w for w in items if isinstance(w, kind)]


def _send(page: AIStudioPage, text: str) -> None:
    page.prompt_edit.setPlainText(text)
    page.send_message()


def _titles(svc) -> list:
    return [s["title"] for s in svc.lesson_document()["slides"]]


def _finished(page: AIStudioPage) -> bool:
    cards = _shown(page, ChangeCard)
    return bool(cards) and cards[-1].finished


# -- change the lesson that is already there --------------------------------------


def test_the_composer_says_which_lesson_a_message_will_change(made):
    page, _svc = made()
    assert page.change_bar.isVisibleTo(page)
    assert "binary search" in page.change_bar.label.text().lower()


def test_a_message_changes_the_lesson_and_can_be_undone(made):
    page, svc = made()
    _wire_up(svc, _calls(RETITLE), _says("I made slide 3 a guessing game."))
    asked: list = []
    _agree(page, asked)
    before = _titles(svc)
    _send(page, "Make slide 3 a guessing game")
    _until(lambda: _finished(page))
    card = _shown(page, ChangeCard)[-1]
    assert page.lbl_status.text() == "Lesson changed."  # not the card's heading over again
    assert asked and "Make slide 3 a guessing game" in asked[0].preview
    assert _titles(svc)[0] == "A guessing game" and _titles(svc)[1:] == before[1:]
    said = card.text()
    assert "I made slide 3 a guessing game." in said and "Changed slide “Guess my number”, now “A guessing game”" in said
    assert card.btn_undo.isVisibleTo(card) and not card.btn_stop.isVisibleTo(card)
    assert page.list_chats.item(0).data(LINE_ROLE) != "Not built yet"  # the list knows the lesson was changed
    card.btn_undo.click()
    assert _titles(svc) == before
    assert "Undone" in _shown(page, ChangeCard)[-1].text()


def test_saying_no_to_the_check_sends_nothing(made):
    page, svc = made()
    wire = _wire_up(svc, _says("x"))
    asked: list = []
    page._confirm_external = lambda manifest, _provider: asked.append(manifest)
    _send(page, "Make it shorter")
    assert "The lesson now:" in asked[0].preview  # asked about the change, not about a new lesson
    assert wire.sent == [] and not _shown(page, ChangeCard)
    assert page.prompt_edit.toPlainText() == "Make it shorter"


def test_a_failed_change_says_why_and_keeps_the_request(made):
    page, svc = made()

    def broken(*_a, **_k):
        raise AppError("PROVIDER_HTTP_ERROR", "The service answered with an error (500).")

    _wire_up(svc, _says("x"))
    svc.change_lesson = broken
    _agree(page)
    _send(page, "Make it shorter")
    _until(lambda: _finished(page))
    assert "error (500)" in _shown(page, ChangeCard)[-1].text()
    assert page.prompt_edit.toPlainText() == "Make it shorter"


def test_stop_cancels_the_change(made):
    page, svc = made()
    wire = _wire_up(svc, _calls(RETITLE), _says("Done."))
    _agree(page)
    before = _titles(svc)
    send = wire.__call__

    def slow(*a, **k):
        time.sleep(0.4)
        return send(*a, **k)

    svc.get_provider(svc.state.request)._opener = slow
    _send(page, "Make slide 3 a guessing game")
    assert page.btn_stop.isVisibleTo(page)  # the one in the box stops a change too
    _shown(page, ChangeCard)[-1].btn_stop.click()
    _until(lambda: _finished(page))
    assert _titles(svc) == before and "Stopped" in _shown(page, ChangeCard)[-1].text()


def test_start_a_new_lesson_leaves_change_mode(made):
    page, svc = made()
    _agree(page)
    page.change_bar.btn_new.click()
    assert not page.change_bar.isVisibleTo(page) and not page._changing()
    page.new_lesson()
    assert not page.change_bar.isVisibleTo(page)


def test_without_a_model_a_message_builds_and_the_old_lesson_can_be_brought_back(made, tmp_path):
    svc = _lesson(tmp_path)
    svc.state.request.settings.provider_id = "local_offline"
    page, _ = made(svc)
    assert not page.change_bar.isVisibleTo(page)
    before = _titles(svc)
    _send(page, "A 20 minute lecture on stacks with slides")
    _until(lambda: page._worker_thread is None and bool(_shown(page, ChangeCard)))
    card = _shown(page, ChangeCard)[-1]
    assert "previous lesson" in card.text()
    card.btn_undo.click()
    assert _titles(svc) == before


def test_a_feature_is_only_opened_when_the_teacher_presses_it(made):
    opened: list = []
    page, svc = made(on_run_command=opened.append)
    _wire_up(svc, _calls(("suggest_feature", {"id": "poll", "why": "Check who followed"})), _says("Suggested a poll."))
    _agree(page)
    _send(page, "Anything that would help?")
    _until(lambda: _finished(page))
    card = _shown(page, ChangeCard)[-1]
    assert opened == [] and "Check who followed" in card.text()
    card.feature_buttons[0].click()
    assert len(opened) == 1


# -- the check before sending ------------------------------------------------------


def test_the_check_names_the_files_it_will_send(made, tmp_path, monkeypatch):
    note = tmp_path / "week3.md"
    note.write_text("# Binary search\n- halve the window\n", encoding="utf-8")
    svc = _lesson(tmp_path / "p", files=[str(note)])
    page, _ = made(svc)
    seen = _checks(monkeypatch)
    assert page._confirm_external(svc.change_manifest("Make it shorter"), "openai_compatible") is None
    assert "week3.md" in "\n".join(seen[0].lines)


@pytest.mark.parametrize("host, extra, here", [
    ("127.0.0.1:11434", (), True),
    ("[::1]:11434", (), True),
    ("127.0.0.1:11434", ("this is an Ollama cloud model: the text leaves this computer",), False),
    ("api.example.com", (), False),
])
def test_the_check_says_when_the_text_stays_on_this_computer(made, monkeypatch, host, extra, here):
    page, svc = made()
    seen = _checks(monkeypatch)
    manifest = svc.change_manifest("Make it shorter")
    local = dataclasses.replace(manifest, provider_id="ollama_local", destination_host=host,
                                data_categories=tuple(manifest.data_categories) + extra)
    page._confirm_external(local, "ollama_local")
    assert ("on this computer" in seen[0].lbl_purpose.text()) is here


# -- answers pasted from a chatbot ---------------------------------------------------


def _bridge_card(page: AIStudioPage, text: str):
    """The one card of web steps, with the request typed as its first step."""
    page.set_mode("bridge")
    page.prompt_edit.setPlainText(text)
    return page.bridge_card


def test_a_pasted_reply_is_shown_from_the_screen_thread(made, tmp_path, monkeypatch):
    svc = AIStudioService(secrets=MemorySecretStore({}))
    svc.bind_project(tmp_path / "empty")
    page, _ = made(svc)
    seen: list[bool] = []
    app = QApplication.instance()
    monkeypatch.setattr(page, "_on_build_finished", lambda *_a: seen.append(QThread.currentThread() == app.thread()))
    page._build_from_bridge(json.dumps(DRAFT), "A lecture on binary search")
    _until(lambda: bool(seen), 40)
    assert seen == [True]  # widgets may only be touched from the screen's own thread


def test_web_mode_never_asks_to_send_anything(made):
    page, _svc = made()  # the chosen service is an online one
    asked: list = []
    _agree(page, asked)
    _bridge_card(page, "Make slide 3 a guessing game").btn_copy.click()
    assert asked == []


def test_an_answer_that_cannot_be_read_stays_in_the_box_with_a_fix_to_copy(made, tmp_path):
    svc = AIStudioService(secrets=MemorySecretStore({}))
    svc.bind_project(tmp_path / "empty")
    page, _ = made(svc)
    card = _bridge_card(page, "A lecture on binary search")
    card.ed_reply.setPlainText('{"name": "x", "age": 3}')
    card.btn_build.click()
    assert card.ed_reply.toPlainText() == '{"name": "x", "age": 3}'
    assert card.lbl_found.isVisibleTo(card) and "nothing was built" in card.lbl_found.text().lower()
    assert page.lbl_status.text() == ""  # said once, under the box, not again in the top bar
    QGuiApplication.clipboard().clear()
    card.btn_fix.click()
    assert "send the same answer again" in QGuiApplication.clipboard().text().lower()
    assert svc.state.lesson_plan is None
    card.ed_reply.setPlainText("the next answer")
    assert not card.lbl_found.isVisibleTo(card)  # the complaint was about the answer before


def test_a_good_answer_says_what_was_found(made, tmp_path):
    svc = AIStudioService(secrets=MemorySecretStore({}))
    svc.bind_project(tmp_path / "empty")
    page, _ = made(svc)
    card = _bridge_card(page, "A lecture on binary search")
    card.ed_reply.setPlainText(json.dumps(DRAFT))
    card.btn_build.click()
    assert "3 slides" in page.lbl_status.text()
    _until(lambda: page.lbl_status.text() == "Lesson made.", 40)
    assert svc.state.lesson_plan is not None and card.ed_reply.toPlainText() == ""


def test_a_chatbot_can_change_the_lesson_that_is_there(made):
    page, svc = made()
    card = _bridge_card(page, "Make slide 3 a guessing game")
    QGuiApplication.clipboard().clear()
    card.btn_copy.click()
    copied = QGuiApplication.clipboard().text()
    assert "Make slide 3 a guessing game" in copied and "The lesson now:" in copied
    assert card.step_describe.lbl.text() == "Change described" and card.btn_build.text() == "Change the lesson"
    reply = svc.lesson_document()
    reply["slides"][0]["title"] = "A guessing game"
    card.ed_reply.setPlainText(json.dumps(reply))
    card.btn_build.click()
    _until(lambda: _finished(page))
    assert _titles(svc)[0] == "A guessing game"
    assert _shown(page, ChangeCard)[-1].btn_undo.isVisibleTo(_shown(page, ChangeCard)[-1])
    assert card.ed_reply.toPlainText() == "" and page.prompt_edit.toPlainText() == ""


def test_a_ready_idea_makes_a_new_lesson_rather_than_changing_this_one(made):
    page, _svc = made()  # a lesson is there and the service is an online one
    asked: list = []
    _agree(page, asked)
    started: list = []
    page._start_build_worker = lambda req, token, **_k: started.append(req)
    page.suggestion_buttons[0].click()
    assert started and "The lesson now:" not in asked[0].preview
    assert not page.change_bar.isVisibleTo(page) or started  # it is building, not changing


def test_what_a_model_says_is_never_read_as_markup(made, tmp_path):
    svc = AIStudioService(secrets=MemorySecretStore({}))
    svc.bind_project(tmp_path / "empty")
    page, _ = made(svc)
    page._current_chat().messages.append(_ChatMessage("assistant", "<b>loud</b>"))
    page._current_chat().messages.append(_ChatMessage("tools", "Claude", tools=[("poll", "Poll", "<b>why</b>", "")]))
    page._render_thread()
    marked = [w for w in page.thread_items_container.findChildren(QLabel) if "<b>" in w.text()]
    assert marked and all(w.textFormat() == Qt.TextFormat.PlainText for w in marked)
    assert not [w for w in page.thread_items_container.findChildren(QWidget) if "<b>" in w.toolTip()]


# -- a model on this computer, and the teacher's own assistant ------------------------


def test_models_on_this_computer_are_listed_with_a_speed_warning(made):
    page, svc = made()
    svc.local_models = lambda _endpoint="": [LocalModel("llama3.2:3b", 2_000_000_000, "3.2B")]
    page.cmb_provider.setCurrentIndex(page.cmb_provider.findData("ollama_local"))
    _until(lambda: page.cmb_local.count() == 1)
    assert page.local_row.isVisibleTo(page.provider_popover)
    page.cmb_local.activated.emit(0)
    assert page.ed_model.text() == "llama3.2:3b" and "minute" in page.lbl_local_note.text().lower()
    page.cmb_provider.setCurrentIndex(page.cmb_provider.findData("gemini"))
    assert not page.local_row.isVisibleTo(page.provider_popover)


def test_without_ollama_the_page_says_what_to_do(made):
    page, svc = made()

    def missing(_endpoint=""):
        raise AppError("PROVIDER_UNREACHABLE", "Ollama is not running on this computer.")

    svc.local_models = missing
    page.cmb_provider.setCurrentIndex(page.cmb_provider.findData("ollama_local"))
    _until(lambda: "not running" in page.lbl_local_note.text())
    assert page.cmb_local.count() == 0


def test_connecting_your_own_assistant_gives_settings_to_copy(made, tmp_path):
    page, _svc = made()
    assert page.btn_assistant.text()
    dialog = AssistantDialog(tmp_path, parent=page)
    try:
        assert json.loads(dialog.ed_settings.toPlainText())["mcpServers"]["replslide"]["args"][-2:] == ["--mcp", str(tmp_path)]
        dialog.btn_copy_command.click()
        assert QGuiApplication.clipboard().text().startswith("claude mcp add replslide")
        said = dialog.lbl_privacy.text()
        assert "files" in said and "cannot" in said
    finally:
        dialog.close()


def test_what_the_teacher_says_about_the_class_is_kept_and_sent(made):
    saved: dict = {}
    page, _svc = made(on_setting_changed=saved.__setitem__)
    page.ed_class_notes.setText("They have never met recursion.")
    page.ed_class_notes.editingFinished.emit()
    assert saved["ai_studio.class_notes"] == "They have never met recursion."
    assert page._collect_request("x").settings.class_notes == "They have never met recursion."


# -- settings changed elsewhere, and the other service when one fails -------------------


def test_opening_the_menu_again_looks_for_local_models_again(made):
    page, svc = made()
    found: list = []
    svc.local_models = lambda _endpoint="": list(found)
    page.cmb_provider.setCurrentIndex(page.cmb_provider.findData("ollama_local"))
    _until(lambda: "no models" in page.lbl_local_note.text())
    found.append(LocalModel("llama3.2:3b", 2_000_000_000, "3.2B"))
    page._show_provider_popover()
    _until(lambda: page.cmb_local.count() == 1)


def test_settings_changed_while_the_page_is_open_are_used(made):
    page, _svc = made()
    page.apply_setting("ai_studio.fallback_provider", "local_offline")
    page.apply_setting("ai_studio.endpoint", "http://127.0.0.1:1234/v1")
    settings = page._collect_request("x").settings
    assert (settings.fallback_provider, settings.endpoint) == ("local_offline", "http://127.0.0.1:1234/v1")


def test_a_failed_build_offers_the_other_service_and_uses_it_on_yes(made, tmp_path, monkeypatch):
    svc = AIStudioService(secrets=MemorySecretStore({}))  # no key: the online service cannot answer
    svc.bind_project(tmp_path / "empty")
    page, _ = made(svc)
    page.apply_setting("ai_studio.fallback_provider", "local_offline")
    page.chk_external.setChecked(True)
    page.cmb_provider.setCurrentIndex(page.cmb_provider.findData("openai_compatible"))
    _agree(page)
    asked: list[str] = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **_k: asked.append(a[2]) or QMessageBox.StandardButton.Yes)
    _send(page, "A 20 minute lecture on stacks with slides")
    _until(lambda: page._worker_thread is None and bool(svc.state.built_files), 40)
    assert len(asked) == 1 and "Try" in asked[0]


def test_the_details_of_the_check_show_the_teaching_rules_too(made, monkeypatch):
    page, _svc = made()
    seen = _checks(monkeypatch)
    _send(page, "Make slide 3 a guessing game")
    shown = seen[0].ed_message.toPlainText()
    assert "Teaching rules:" in shown and "Make slide 3 a guessing game" in shown


def test_a_file_the_teacher_removes_is_not_offered_again(made, tmp_path):
    note = tmp_path / "week3.md"
    note.write_text("# Binary search\n- halve the window\n", encoding="utf-8")
    svc = _lesson(tmp_path / "p", files=[str(note)])
    page, _ = made(svc)
    _wire_up(svc, _says("x"))
    asked: list = []
    page._confirm_external = lambda manifest, _provider: asked.append(manifest)
    page.add_attachments([str(note)])
    page._remove_attachment(str(note))
    _send(page, "Make it shorter")
    assert "week3.md" not in asked[0].file_names
    page.add_attachments([str(note)])  # put back: offered again
    _send(page, "Make it shorter")
    assert "week3.md" in asked[1].file_names


def test_a_cut_off_answer_says_more_may_be_left(made):
    page, svc = made()
    cut = {"choices": [{"message": {"role": "assistant", "content": "Half a sen"}, "finish_reason": "length"}]}
    _wire_up(svc, _calls(RETITLE), cut)
    _agree(page)
    _send(page, "Make slide 3 a guessing game")
    _until(lambda: _finished(page))
    assert "cut off" in _shown(page, ChangeCard)[-1].text()
