"""v2.9.1: the copied web AI request is about the lesson the teacher typed, never an invented one."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from application.ai_studio.service import AIStudioService
from infrastructure.ai_studio.secrets_store import MemorySecretStore
from ui.ai_studio_page import AIStudioPage, _BridgeCard

LESSON = "Sorting for first-years"


@pytest.fixture()
def page(tmp_path: Path):
    QApplication.instance() or QApplication([])
    svc = AIStudioService(secrets=MemorySecretStore())
    svc.bind_project(tmp_path)
    p = AIStudioPage(svc, output_dir=tmp_path)
    p.show()
    QApplication.processEvents()
    yield p
    p.wait_for_workers()
    p.close()
    p.deleteLater()
    QApplication.processEvents()


def _copied(card: _BridgeCard) -> str:
    QGuiApplication.clipboard().clear()
    card.btn_copy.click()
    return QGuiApplication.clipboard().text()


def test_web_mode_copies_the_lesson_the_teacher_typed(page) -> None:
    page.set_mode("bridge")
    page.prompt_edit.setPlainText(LESSON)
    text = _copied(page.bridge_card)
    assert LESSON in text
    assert "eigenvalue" not in text.lower()


def test_choosing_web_mode_with_an_empty_box_makes_no_request(page) -> None:
    page.btn_bridge.click()
    assert page._mode == "bridge"
    assert not page.bridge_card.btn_copy.isEnabled() and _copied(page.bridge_card) == ""


def test_choosing_web_mode_after_typing_uses_what_was_typed(page) -> None:
    page.prompt_edit.setPlainText(LESSON)
    page.btn_bridge.click()
    assert LESSON in _copied(page.bridge_card)


def test_the_pasted_reply_is_built_as_the_lesson_that_was_typed(page, monkeypatch) -> None:
    seen: list[str] = []
    monkeypatch.setattr(page, "_build_from_bridge", lambda _reply, prompt: seen.append(prompt))
    page.set_mode("bridge")
    page.prompt_edit.setPlainText(LESSON)
    page.bridge_card.ed_reply.setPlainText("{}")
    page.bridge_card.btn_build.click()
    assert seen == [LESSON]
