"""AI Studio dialog additions: attachments, key remove, free-account bridge, Ask AI, media/pictures,
and the setup guide. Calls run inline (run_sync) and nothing touches the network."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from application.ai_studio.service import AIStudioService
from infrastructure.ai_studio.secrets_store import MemorySecretStore
from ui.dialogs.ai_studio_dialog import AIStudioDialog


def _app():
    return QApplication.instance() or QApplication([])


def _dialog(tmp_path: Path, **kw):
    _app()
    svc = AIStudioService(secrets=MemorySecretStore())
    svc.bind_project(tmp_path)
    dlg = AIStudioDialog(svc, output_dir=tmp_path, **kw)
    dlg.run_sync = True
    dlg.show()
    return svc, dlg


def test_attachments_flow_into_the_request(tmp_path: Path) -> None:
    svc, dlg = _dialog(tmp_path)
    try:
        f = tmp_path / "notes.md"
        f.write_text("# Stacks\n- push and pop\n", encoding="utf-8")
        dlg.add_attachments([str(f), str(f), str(tmp_path / "missing.pdf")])
        assert dlg.list_attach.count() == 2  # duplicate ignored
        assert "not usable" in dlg.list_attach.item(1).text()
        dlg.prompt_edit.setPlainText("Lecture on stacks")
        assert dlg._collect_request().attached_files[0] == str(f)
        dlg.list_attach.setCurrentRow(1)
        dlg._remove_attachment()
        assert dlg.attached_paths() == [str(f)]
    finally:
        dlg.close()


def test_remove_key_and_image_button_follow_provider(tmp_path: Path) -> None:
    svc, dlg = _dialog(tmp_path)
    try:
        svc._secrets.set_secret("openai_api_key", "sk-test")
        dlg.cmb_provider.setCurrentIndex(dlg.cmb_provider.findData("openai_compatible"))
        assert dlg.btn_gen_image.isEnabled()
        dlg._remove_key()
        assert svc._secrets.get_secret("openai_api_key") is None and "removed" in dlg.lbl_status.text()
        dlg._remove_key()
        assert "No key" in dlg.lbl_status.text()
        dlg.cmb_provider.setCurrentIndex(dlg.cmb_provider.findData("anthropic"))
        assert not dlg.btn_gen_image.isEnabled() and "picture service" in dlg.btn_gen_image.toolTip()
    finally:
        dlg.close()


def test_offline_connection_test_needs_no_consent(tmp_path: Path) -> None:
    svc, dlg = _dialog(tmp_path)
    try:
        dlg.cmb_provider.setCurrentIndex(dlg.cmb_provider.findData("local_offline"))
        dlg._test_connection()
        assert "Offline mode" in dlg.lbl_status.text()
        assert dlg.last_test_report["text"] is True
    finally:
        dlg.close()


def test_free_account_bridge_copy_and_build(tmp_path: Path) -> None:
    svc, dlg = _dialog(tmp_path)
    try:
        assert set(dlg.bridge_buttons) == {"ChatGPT", "Claude", "Gemini"}
        dlg._copy_bridge_prompt()
        assert "Describe" in dlg.lbl_status.text()  # no lecture yet
        dlg.prompt_edit.setPlainText("Prepare a 40-minute lecture on binary search")
        dlg._copy_bridge_prompt()
        text = dlg.txt_bridge_prompt.toPlainText()
        assert "binary search" in text.lower() and QGuiApplication.clipboard().text() == text
        dlg.txt_bridge_reply.setPlainText("no json here")
        dlg._build_from_bridge()
        assert "Could not use" in dlg.lbl_status.text()
        reply = {"schema": 1, "objectives": ["Trace binary search on a sorted list"], "misconceptions": [], "polls": [], "sources": []}
        dlg.txt_bridge_reply.setPlainText(json.dumps(reply))
        dlg._build_from_bridge()
        assert "Built from your chatbot" in dlg.lbl_status.text()
        assert dlg.list_built.count() >= 3
        assert {p.provider_id for p in svc.state.provenance} == {"external_assistant_bridge"}
    finally:
        dlg.close()


def test_ask_ai_offline_and_open_feature(tmp_path: Path) -> None:
    ran = []
    svc, dlg = _dialog(tmp_path, on_run_command=ran.append)
    try:
        dlg.cmb_provider.setCurrentIndex(dlg.cmb_provider.findData("local_offline"))
        dlg.ed_ask.setPlainText("sorting lecture with big O, a live python demo and a poll")
        dlg._ask_ai()
        assert dlg.list_advice.count() >= 3 and "offline" in dlg.lbl_advice_by.text()
        dlg.list_advice.setCurrentRow(0)
        dlg._open_feature()
        assert ran and "." in ran[0]
    finally:
        dlg.close()


def test_media_search_asks_first_and_stops_when_declined(tmp_path: Path, monkeypatch) -> None:
    svc, dlg = _dialog(tmp_path)
    try:
        dlg.ed_media_query.setText("eigenvector")
        dlg.chk_external.setChecked(False)
        dlg._search_media()
        assert "off" in dlg.lbl_status.text()
        dlg.chk_external.setChecked(True)
        shown = []
        monkeypatch.setattr(QMessageBox, "exec", lambda box: shown.append(box.detailedText()) or QMessageBox.StandardButton.No)
        called = []
        monkeypatch.setattr(svc, "search_media", lambda *a, **k: called.append(1))
        dlg._search_media()
        assert shown and "commons.wikimedia.org" in shown[0] and "eigenvector" in shown[0]
        assert not called and "Nothing was sent" in dlg.lbl_status.text()
    finally:
        dlg.close()


def test_setup_guide_paths(tmp_path: Path) -> None:
    done = []
    svc, dlg = _dialog(tmp_path, on_onboarded=lambda: done.append(1))
    try:
        guide = dlg._run_onboarding()
        assert guide.isVisible()
        guide.path_buttons["gemini"].setChecked(True)
        guide.ed_key.setText("g-key")
        guide.go(1)
        guide._next()  # applies the path
        assert dlg.cmb_provider.currentData() == "gemini" and dlg.chk_external.isChecked()
        assert svc._secrets.get_secret("gemini_api_key") == "g-key" and guide.ed_key.text() == ""
        guide.ed_audience.setText("Second-year engineers")
        guide.spn_duration.setValue(30)
        guide._next()  # applies the style
        assert dlg.ed_audience.text() == "Second-year engineers" and dlg.spn_duration.value() == 30
        assert guide.btn_next.text() == "Finish" and guide.btn_test.isVisibleTo(guide)
        guide._next()
        QApplication.processEvents()
        assert done == [1]

        g2 = dlg._run_onboarding()
        g2.path_buttons["bridge"].setChecked(True)
        g2.go(1)
        g2._next()
        assert dlg.tabs.currentWidget() is dlg.tab_bridge
        assert dlg.cmb_provider.currentData() == "local_offline"
        g2.reject()
    finally:
        dlg.close()


def test_find_sources_asks_first_then_adds_unverified(tmp_path: Path, monkeypatch) -> None:
    import io

    class _R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    reply = json.dumps({"query": {"search": [{"title": "Binary search", "snippet": "an algorithm", "timestamp": "2026-01-01T00:00:00Z"}]}}).encode()
    svc, dlg = _dialog(tmp_path)
    try:
        dlg.ed_source_query.setText("binary search")
        dlg.cmb_source_service.setCurrentIndex(dlg.cmb_source_service.findData("wikipedia"))
        dlg.chk_external.setChecked(True)
        shown = []
        monkeypatch.setattr(QMessageBox, "exec", lambda box: shown.append(box.detailedText()) or QMessageBox.StandardButton.No)
        dlg._search_sources()
        assert shown and "en.wikipedia.org" in shown[0] and "binary" in shown[0]
        assert dlg.list_sources_found.count() == 0 and "Nothing was sent" in dlg.lbl_status.text()
        monkeypatch.setattr(QMessageBox, "exec", lambda box: QMessageBox.StandardButton.Yes)
        dlg.source_opener = lambda req, timeout=None: _R(reply)
        dlg._search_sources()
        assert dlg.list_sources_found.count() == 1 and "unverified" in dlg.lbl_status.text()
        dlg.list_sources_found.setCurrentRow(0)
        dlg._add_source()
        assert "not yet verified" in dlg.lbl_status.text()
        assert any(s.id == "web_1" and not s.verified for s in svc.state.sources)
    finally:
        dlg.close()


def _page(dlg, name: str):
    for i in range(dlg.tabs.count()):
        if dlg.tabs.tabText(i) == name:
            return dlg.tabs.widget(i).widget()
    raise AssertionError(name)


def test_generate_plan_shows_the_plan_tab(tmp_path: Path) -> None:
    """Live run: Generate Plan switched to tab number 1, which had become Free Account."""
    _svc, dlg = _dialog(tmp_path)
    try:
        dlg.prompt_edit.setPlainText("A 30-minute lesson on binary search")
        dlg._generate_plan()
        assert dlg.tabs.tabText(dlg.tabs.currentIndex()) == "Plan"
        assert dlg.show_tab("Research") and dlg.tabs.tabText(dlg.tabs.currentIndex()) == "Research"
        assert not dlg.show_tab("No such tab")
    finally:
        dlg.close()


def test_research_tab_is_no_wider_than_the_create_tab(tmp_path: Path) -> None:
    """Live run: long service names in the Research dropdowns pushed buttons off the right edge."""
    _svc, dlg = _dialog(tmp_path)
    try:
        assert _page(dlg, "Research").minimumSizeHint().width() <= _page(dlg, "Create").minimumSizeHint().width()
        # the full name is still there for the reader
        assert dlg.cmb_image_service.toolTip() == dlg.cmb_image_service.currentText()
    finally:
        dlg.close()


def test_enter_in_a_field_never_presses_a_button(tmp_path: Path) -> None:
    """Live check 2026-12-10: Enter in an AI Studio box opened the Setup Guide (the dialog's
    default button). Enter in a box now does nothing; Enter on a focused button still presses it."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QComboBox, QLineEdit, QPushButton, QSpinBox

    _svc, dlg = _dialog(tmp_path)
    try:
        opened: list[str] = []
        dlg._run_onboarding = lambda *a, **k: opened.append("guide")  # type: ignore[method-assign]
        pressed: list[str] = []
        for b in dlg.findChildren(QPushButton):
            b.clicked.connect(lambda *_a, t=b.text(): pressed.append(t))
        dlg.btn_setup_guide.setDefault(True)  # the state the dialog opens in
        fields = [w for t in (QLineEdit, QComboBox, QSpinBox) for w in dlg.findChildren(t)]
        assert len(fields) > 5
        for w in fields:
            dlg.btn_setup_guide.setDefault(True)
            QTest.keyClick(w, Qt.Key.Key_Return)
            QTest.keyClick(w, Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier)
        QTest.keyClick(dlg, Qt.Key.Key_Return)
        QApplication.processEvents()
        assert pressed == [] and opened == [], (pressed, opened)
        assert dlg.isVisible()

        dlg.btn_setup_guide.setFocus()
        QTest.keyClick(dlg.btn_setup_guide, Qt.Key.Key_Return)
        QApplication.processEvents()
        assert opened == ["guide"]
    finally:
        dlg.close()
