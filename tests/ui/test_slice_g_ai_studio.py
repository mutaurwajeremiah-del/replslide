"""Slice G (spec 2.10, W27-W35): Full-window AI Studio chat page, sidebar & artifact preview."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QDialog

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
    assert len(page.suggestion_buttons) == 4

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
    while not any(m.role == "tools" for m in page._current_chat().messages) and time.monotonic() < deadline:
        QTest.qWait(50)
    assert any(m.role == "tools" for m in page._current_chat().messages)

    # New chat returns to empty state + composer returns to centered hero; Build docks composer at bottom
    page.new_chat()
    assert page.empty_state.isVisible() and page._composer_in_hero is True
    page.set_mode("build")
    page.prompt_edit.setPlainText("Binary search lecture")
    page.send_message()
    deadline = time.monotonic() + 15.0
    while page._worker_thread is not None and time.monotonic() < deadline:
        QTest.qWait(50)
    QTest.qWait(50)
    assert [m.role for m in page._current_chat().messages] == ["user", "progress"]
    assert page.build_progress_card.lbl_title.text().startswith("Made ")
    assert page._composer_in_hero is False and page.bottom_composer_dock.isVisible()
    # Artifact preview opens when toggled
    page.set_preview_open(True)
    assert page.preview_pane.isVisible() and "Slides:" in page.preview_text.toPlainText()

    # The steps for a web AI account sit under the words
    page.new_chat()
    page.set_mode("bridge")
    assert page.bridge_card.isVisible()
    page.set_mode("build")

    # External provider requires explicit ConsentToken QMessageBox confirmation
    from ui.ai_studio_parts import SendCheck

    asked = []
    monkeypatch.setattr(SendCheck, "exec", lambda self: (asked.append(self.windowTitle()), QDialog.DialogCode.Rejected)[1])
    page.chk_external.setChecked(True)
    page.cmb_provider.setCurrentIndex(page.cmb_provider.findData("gemini"))
    page.prompt_edit.setPlainText("Should ask consent before sending")
    page.send_message()
    assert asked == ["Send this to Gemini?"] and page._worker_thread is None
