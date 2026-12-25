"""Slice G (spec 2.10, W27-W35): Full-window AI Studio chat page, sidebar & artifact preview."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application


def _flush() -> None:
    for _ in range(5):
        QApplication.processEvents()


@pytest.fixture()
def ai_win(tmp_path: Path):
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg", data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache", log_dir=tmp_path / "logs",
    )
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    w.show()
    w.home_view.btn_sample.click()
    _flush()
    try:
        yield w
    finally:
        w.controller.presentation.end_show()
        w.close()
        boot.uninstall_crash_hook()


def test_ai_studio_opens_full_window_and_back_returns(ai_win) -> None:
    w = ai_win
    assert w.pages.currentIndex() == 1
    w.execute_command("tools.ai_studio")
    _flush()
    page = w.ai_studio_page
    assert w.pages.currentWidget() is page and not w.statusBar().isVisible()
    assert page.lbl_welcome_heading.text() == "What are we teaching today?"
    assert len(page.suggestion_buttons) == 5

    # Dismissing the one-time privacy banner persists in settings.
    assert not page.privacy_banner.isHidden()
    page.btn_dismiss_privacy.click()
    _flush()
    assert page.privacy_banner.isHidden()
    assert w.controller.settings.get("ai_studio.privacy_banner_dismissed") is True

    page.btn_back.click()
    _flush()
    assert w.pages.currentIndex() == 1 and w.statusBar().isVisible()


def test_ai_studio_sidebar_ask_build_bridge_and_consent_gate(ai_win, monkeypatch) -> None:
    w = ai_win
    w.execute_command("tools.ai_studio")
    _flush()
    page = w.ai_studio_page

    # Sidebar toggle, new chat, pin & search filter
    assert page.sidebar.isVisible()
    page.btn_toggle_sidebar.click()
    assert page.sidebar.isHidden()
    page.btn_toggle_sidebar.click()
    assert page.sidebar.isVisible()

    # Offline Ask AI flow
    import time
    from PySide6.QtTest import QTest

    page.set_mode("ask")
    page.prompt_edit.setPlainText("Explain eigenvalues and complexity curves")
    page.send_message()
    deadline = time.monotonic() + 10.0
    while not any(m.role == "assistant" for m in page._current_chat().messages) and time.monotonic() < deadline:
        QTest.qWait(50)
    assert any(m.role == "assistant" for m in page._current_chat().messages)

    # New chat returns to empty state + composer returns to centered hero; Build docks composer at bottom
    page.new_chat()
    assert page.empty_state.isVisible() and page._composer_in_hero is True
    page.set_mode("build")
    page.prompt_edit.setPlainText("Binary search lecture")
    page.send_message()
    deadline = time.monotonic() + 15.0
    while not any(m.role == "artifact" for m in page._current_chat().messages) and time.monotonic() < deadline:
        QTest.qWait(50)
    QTest.qWait(50)
    msgs = page._current_chat().messages
    assert any(m.role == "step" for m in msgs)
    assert any(m.role == "artifact" for m in msgs)
    assert page._composer_in_hero is False and page.bottom_composer_dock.isVisible()
    # Artifact preview opens when toggled
    page.set_preview_open(True)
    assert page.preview_pane.isVisible() and "Slides:" in page.preview_text.toPlainText()

    # Bridge card can be inserted
    page._insert_bridge_card("Binary search lecture")
    assert any(m.role == "bridge" for m in page._current_chat().messages)

    # External provider requires explicit ConsentToken QMessageBox confirmation
    consent_prompts = []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: (consent_prompts.append(self.windowTitle()), QMessageBox.StandardButton.No)[1])
    page.chk_external.setChecked(True)
    page.cmb_provider.setCurrentIndex(page.cmb_provider.findData("gemini"))
    page.prompt_edit.setPlainText("Should ask consent before sending")
    page.send_message()
    assert consent_prompts == ["Confirm External AI Transmission"]
