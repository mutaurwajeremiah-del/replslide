"""AI Studio window and Settings > AI Studio are one set of settings: choices made in the window
are saved, and changes made in Settings show up in an open window. Also: a key saved as a model
name is removed from settings."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication

from application.ai_studio.service import AIStudioService
from application.workspace_controller import WorkspaceController, WorkspacePaths
from contracts.testing import FakeClock, FakeScheduler
from domain.ai_studio.models import StudioSettings, TeachingMode
from infrastructure.ai_studio.secrets_store import MemorySecretStore
from ui.dialogs.ai_studio_dialog import AIStudioDialog


def _dialog(tmp_path: Path, saved: list, settings=None):
    QApplication.instance() or QApplication([])
    svc = AIStudioService(secrets=MemorySecretStore())
    svc.bind_project(tmp_path)
    dlg = AIStudioDialog(svc, output_dir=tmp_path, initial_settings=settings, on_setting_changed=lambda k, v: saved.append((k, v)))
    dlg.show()
    return dlg


def test_window_choices_are_saved_to_settings(tmp_path: Path) -> None:
    saved: list = []
    dlg = _dialog(tmp_path, saved)
    try:
        dlg.cmb_provider.setCurrentIndex(dlg.cmb_provider.findData("gemini"))
        dlg.cmb_fallback.setCurrentIndex(dlg.cmb_fallback.findData("local_offline"))
        dlg.cmb_image_service.setCurrentIndex(dlg.cmb_image_service.findData("cloudflare"))
        dlg.cmb_image_fallback.setCurrentIndex(dlg.cmb_image_fallback.findData("pollinations"))
        dlg.cmb_mode.setCurrentIndex(dlg.cmb_mode.findData("socratic"))
        dlg.spn_duration.setValue(40)
        dlg.chk_external.setChecked(True)
        dlg.ed_audience.setText("Second-year engineers")
        dlg.ed_audience.editingFinished.emit()
        dlg.ed_model.setText("gemini-2.5-flash")
        dlg.ed_model.editingFinished.emit()
        got = dict(saved)
        assert got["ai_studio.provider"] == "gemini" and got["ai_studio.fallback_provider"] == "local_offline"
        assert got["ai_studio.image_provider"] == "cloudflare" and got["ai_studio.image_fallback"] == "pollinations"
        assert got["ai_studio.teaching_mode"] == "socratic" and got["ai_studio.duration_min"] == 40
        assert got["ai_studio.allow_external_transmission"] is True and got["ai_studio.audience"] == "Second-year engineers"
        assert got["ai_studio.model"] == "gemini-2.5-flash"
    finally:
        dlg.close()


def test_a_key_in_the_model_box_is_never_saved(tmp_path: Path) -> None:
    saved: list = []
    dlg = _dialog(tmp_path, saved)
    try:
        dlg.ed_model.setText("AIza" + "SyZ9x8C7v6B5n4M3a2S1d0F9g8H7j6K5l4P")
        dlg.ed_model.editingFinished.emit()
        assert saved == [("ai_studio.model", "")] and dlg.ed_model.text() == ""
    finally:
        dlg.close()


def test_settings_changes_show_in_the_open_window_without_echo(tmp_path: Path) -> None:
    saved: list = []
    dlg = _dialog(tmp_path, saved, StudioSettings(teaching_mode=TeachingMode.WORKED_EXAMPLE))
    try:
        assert dlg.cmb_mode.currentData() == "worked_example"  # starts from settings
        dlg.apply_setting("ai_studio.provider", "anthropic")
        dlg.apply_setting("ai_studio.image_provider", "pollinations")
        dlg.apply_setting("ai_studio.duration_min", 75)
        dlg.apply_setting("ai_studio.allow_external_transmission", True)
        dlg.apply_setting("ai_studio.model", "claude-sonnet-5-5")
        assert dlg.cmb_provider.currentData() == "anthropic" and dlg.cmb_image_service.currentData() == "pollinations"
        assert dlg.spn_duration.value() == 75 and dlg.chk_external.isChecked() and dlg.ed_model.text() == "claude-sonnet-5-5"
        assert saved == []  # applying is not saving it back again
    finally:
        dlg.close()


def test_controller_removes_a_key_saved_as_model_name(tmp_path: Path) -> None:
    clock = FakeClock()
    ctrl = WorkspaceController(
        clock=clock, scheduler=FakeScheduler(clock), safe_mode=True,
        paths=WorkspacePaths(config_dir=tmp_path / "cfg", data_dir=tmp_path / "data", cache_dir=tmp_path / "cache", log_dir=tmp_path / "logs"),
    )
    fake_key = "AIza" + "SyQ1w2E3r4T5y6U7i8O9p0A1s2D3f4G5h6J"
    ctrl.settings.set("ai_studio.model", fake_key)
    ctrl.settings.set("ai_studio.image_provider", "cloudflare")
    s = ctrl.ai_studio_settings()
    assert s.model_id == "" and ctrl.settings.get("ai_studio.model") == ""
    assert s.image_provider == "cloudflare"
    files = [p for p in (tmp_path / "cfg").rglob("*") if p.is_file()]
    assert files and not any(fake_key in p.read_text(encoding="utf-8", errors="ignore") for p in files)


def test_window_fits_a_small_screen_and_every_tab_scrolls(tmp_path: Path) -> None:
    from PySide6.QtWidgets import QScrollArea

    dlg = _dialog(tmp_path, [])
    try:
        # nothing forces the window taller than the screen: each tab scrolls instead
        assert dlg.minimumSizeHint().height() < 400
        avail = dlg.screen().availableGeometry()
        assert dlg.frameGeometry().height() <= avail.height() and dlg.frameGeometry().bottom() <= avail.bottom()
        assert all(isinstance(dlg.tabs.widget(i), QScrollArea) for i in range(dlg.tabs.count()))
        dlg.resize(1000, 450)
        QApplication.processEvents()
        create = dlg.tabs.widget(0)
        assert create.verticalScrollBar().maximum() > 0  # the Credential row is reachable by scrolling
        create.ensureWidgetVisible(dlg.btn_save_key)
        QApplication.processEvents()
        assert create.verticalScrollBar().value() > 0
        assert dlg.tabs.indexOf(dlg.tab_bridge) == 1  # the Setup Guide can still open the Free Account tab
    finally:
        dlg.close()
