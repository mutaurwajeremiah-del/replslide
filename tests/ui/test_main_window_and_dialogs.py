from __future__ import annotations

import os
import re
from pathlib import Path
from types import MappingProxyType

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from application.benchmark_service import ImplementationSpec
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import (
    BackendMode,
    CapabilityStatus,
    ErrorClass,
    FocusZone,
    SessionState,
    WindowMode,
    WorkbenchMode,
)
from contracts.errors import ErrorInfo
from contracts.view_states import Capability, PresentationViewState
from tests.fakes.demo_scenarios import SCENARIOS
from ui.dialogs import (
    AboutLicensesDialog,
    BenchmarkDialog,
    CompareDialog,
    DiagnosticReportDialog,
    EnvironmentDetailsDialog,
    ExtensionsDialog,
    FindInProjectDialog,
    HelpShortcutsDialog,
    NewProjectDialog,
    RecoveryDialog,
    SelectToolchainDialog,
    SettingsDialog,
)


@pytest.fixture(autouse=True)
def _forbid_blocking_messagebox(monkeypatch: pytest.MonkeyPatch) -> None:
    from PySide6.QtWidgets import QMessageBox

    def _fail_box(_parent, title: str, text: str, *_args, **_kwargs):
        raise AssertionError(f"Unexpected blocking QMessageBox [{title}]: {text}")

    monkeypatch.setattr(QMessageBox, "warning", _fail_box)
    monkeypatch.setattr(QMessageBox, "critical", _fail_box)
    monkeypatch.setattr(QMessageBox, "information", _fail_box)
    monkeypatch.setattr(QMessageBox, "question", _fail_box)


@pytest.fixture()
def isolated_paths(tmp_path: Path) -> WorkspacePaths:
    return WorkspacePaths(
        config_dir=tmp_path / "cfg",
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        log_dir=tmp_path / "logs",
    )


def test_bootstrap_home_to_sample_project_and_modes(isolated_paths: WorkspacePaths) -> None:
    boot = create_application(["--safe"], paths=isolated_paths)
    win = boot.window
    try:
        win.show()
        QApplication.processEvents()
        assert win.pages.currentIndex() == 0

        # Click Try Sample Project -> switches to Workspace, opens C & Python files + slides
        win.home_view.btn_sample.click()
        QApplication.processEvents()

        assert win.pages.currentIndex() == 1
        assert boot.controller.projects.root is not None
        assert boot.controller.tabs.active == "src/main.c"
        assert "sort_array" in win.workbench.editor.toPlainText()

        # Problems panel has reference diff item(s) between bubble sort & reference early-exit
        probs = boot.controller.diagnostics.view_state()
        assert len(probs.items) >= 1

        # Cycle through all 4 Workbench modes
        for cmd, expected in (
            ("bench.mode_notes", WorkbenchMode.NOTES),
            ("bench.mode_board", WorkbenchMode.BOARD),
            ("bench.mode_image", WorkbenchMode.IMAGE),
            ("bench.mode_code", WorkbenchMode.CODE),
        ):
            assert win.execute_command(cmd)
            assert win.workbench.mode is expected

        # Create a checkpoint and restore it after editing
        win._create_checkpoint("Initial bubble sort")
        boot.controller.update_buffer("src/main.c", "// modified\nint main(void) { return 0; }\n")
        cps = boot.controller.list_checkpoints()
        assert len(cps) == 1
        win._restore_checkpoint(cps[0].id)
        assert "sort_array" in boot.controller.buffer_text("src/main.c")
    finally:
        win.close()
        boot.uninstall_crash_hook()


def test_projector_preset_focus_zones_split_and_spotlight_escape_ladder(
    isolated_paths: WorkspacePaths,
) -> None:
    boot = create_application(["--safe"], paths=isolated_paths)
    win = boot.window
    try:
        win.show()
        win.home_view.btn_sample.click()
        QApplication.processEvents()

        orig_code_px = int(boot.controller.settings.get("editor.code_font_size"))
        orig_theme = str(boot.controller.settings.get("appearance.theme"))

        # Toggle Projector Preset ON -> displayed font sizes increase, but the preset is a
        # runtime overlay: settings.json keeps the personal values (B-03).
        win.execute_command("view.projector_preset")
        assert win._projector_active is True
        assert win.workbench.editor._font_size >= 20
        assert int(boot.controller.settings.get("editor.code_font_size")) == orig_code_px
        assert str(boot.controller.settings.get("appearance.theme")) == orig_theme

        win.execute_command("view.projector_preset")
        assert win._projector_active is False
        assert win.workbench.editor._font_size == orig_code_px
        assert int(boot.controller.settings.get("editor.code_font_size")) == orig_code_px
        assert str(boot.controller.settings.get("appearance.theme")) == orig_theme

        # Maximise Workbench / Stage / Restore Split
        win.execute_command("view.max_workbench")
        assert win.stage.isHidden()
        win.execute_command("view.max_stage")
        assert win.workbench.isHidden()
        win.execute_command("view.restore_split")
        assert not win.workbench.isHidden() and not win.stage.isHidden()

        # BottomPanel starts minimised (U9): toggle opens it, toggle again collapses it
        assert win.bottom_panel.is_collapsed is True
        win.execute_command("view.toggle_bottom_panel")
        assert win.bottom_panel.is_collapsed is False
        win.execute_command("view.toggle_bottom_panel")
        assert win.bottom_panel.is_collapsed is True
        assert win.bottom_panel.height() == boot.window.tokens.size("bottom_panel_collapsed")
        win.execute_command("view.toggle_bottom_panel")
        assert win.bottom_panel.is_collapsed is False

        # F6 / Shift+F6 zone cycling
        win._focus_zone = FocusZone.WORKBENCH
        win.execute_command("focus.next_zone")
        assert win._focus_zone is FocusZone.STAGE
        win.execute_command("focus.next_zone")
        assert win._focus_zone is FocusZone.BOTTOM_PANEL
        win.execute_command("focus.prev_zone")
        assert win._focus_zone is FocusZone.STAGE
        win.execute_command("focus.prev_zone")
        assert win._focus_zone is FocusZone.WORKBENCH

        # Spotlight activate -> pin -> Esc unpins -> Esc deactivates Spotlight
        win.execute_command("annot.spotlight_toggle")
        ov = win._active_annotation_overlay()
        assert ov.spotlight_view_state().active is True
        win.execute_command("annot.spotlight_pin")
        assert ov.spotlight_view_state().pinned is True

        esc_ev = QKeyEvent(QEvent_KeyPress(), Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        assert win._handle_routed_keypress(esc_ev) is True
        assert ov.spotlight_view_state().pinned is False
        assert ov.spotlight_view_state().active is True

        assert win._handle_routed_keypress(esc_ev) is True
        assert ov.spotlight_view_state().active is False
    finally:
        win.close()
        boot.uninstall_crash_hook()


def QEvent_KeyPress():
    from PySide6.QtCore import QEvent

    return QEvent.Type.KeyPress


def test_stage_pane_all_six_capability_banner_variants(isolated_paths: WorkspacePaths) -> None:
    boot = create_application(["--safe"], paths=isolated_paths)
    win = boot.window
    try:
        win.show()
        stage = win.stage
        variants = [
            (
                PresentationViewState(
                    deck_name="Deck.pptx",
                    backend_mode=BackendMode.COM_LIVE,
                    session_state=SessionState.RUNNING,
                    window_mode=WindowMode.ALIGNED,
                    slide_index=1,
                    slide_count=4,
                    capabilities=MappingProxyType({"live_show": Capability(CapabilityStatus.SUPPORTED)}),
                ),
                "animations and builds play",
            ),
            (
                PresentationViewState(
                    deck_name="Deck.pptx",
                    backend_mode=BackendMode.COM_LIVE,
                    session_state=SessionState.RUNNING,
                    window_mode=WindowMode.SEPARATE,
                    slide_index=1,
                    slide_count=4,
                ),
                "Separate Slide Show Window",
            ),
            (
                PresentationViewState(
                    deck_name="Deck.pptx",
                    backend_mode=BackendMode.COM_STILLS,
                    session_state=SessionState.READY,
                    slide_index=1,
                    slide_count=4,
                ),
                "Static Slide Images",
            ),
            (
                PresentationViewState(
                    deck_name="Deck.pptx",
                    backend_mode=BackendMode.LIBREOFFICE_PDF,
                    session_state=SessionState.READY,
                    slide_index=1,
                    slide_count=4,
                ),
                "LibreOffice Static PDF",
            ),
            (
                PresentationViewState(
                    deck_name="Deck.pptx",
                    backend_mode=BackendMode.OUTLINE_ONLY,
                    session_state=SessionState.READY,
                    slide_index=1,
                    slide_count=4,
                ),
                "Outline Mode",
            ),
            (
                PresentationViewState(
                    deck_name="Deck.pptx",
                    backend_mode=BackendMode.COM_LIVE,
                    session_state=SessionState.ERROR,
                    error=ErrorInfo(ErrorClass.COM_BACKEND, "PPT_CLOSED", "PowerPoint closed."),
                ),
                "PowerPoint closed.",
            ),
        ]
        for st, expected_substr in variants:
            stage.apply_state(st)
            # v2.9.1: good news is the pill in the header; only what needs attention is a banner
            good_news = stage.cap_banner.objectName() == "bannerSuccess"
            assert good_news == (st.backend_mode is BackendMode.COM_LIVE and st.error is None)
            assert stage.cap_banner.isHidden() == good_news
            assert not good_news or "Live PowerPoint" in stage.mode_combo.currentText()
            assert expected_substr in stage.lbl_cap.text()
    finally:
        win.close()
        boot.uninstall_crash_hook()


def test_dialogs_suite(isolated_paths: WorkspacePaths, tmp_path: Path) -> None:
    boot = create_application(["--safe"], paths=isolated_paths)
    win = boot.window
    try:
        win.home_view.btn_sample.click()
        QApplication.processEvents()

        # 1. NewProjectDialog with simulated OneDrive warning
        np_dlg = NewProjectDialog(
            default_parent_dir=tmp_path / "OneDrive" / "Projects",
            cloud_sync_checker=lambda p: "OneDrive" if "OneDrive" in str(p) else None,
            parent=win,
        )
        assert not np_dlg.warn_frame.isHidden()
        assert "OneDrive" in np_dlg.lbl_warn.text()
        np_dlg.close()

        # 2. SettingsDialog search filter & categories
        s_dlg = SettingsDialog(boot.controller.settings, parent=win)
        assert s_dlg.cat_list.count() >= 8
        s_dlg.search_input.setText("spotlight")
        s_dlg.close()

        # 3. ExtensionsDialog lists built-in packs
        ext_dlg = ExtensionsDialog(boot.controller.extensions, parent=win)
        assert ext_dlg.table.rowCount() >= 3
        ext_dlg.close()

        # 4. BenchmarkDialog requires >= 2 checked implementations
        impls = [
            ImplementationSpec(id="c_ver", path="src/main.c", language="C"),
            ImplementationSpec(id="py_ver", path="src/sort_demo.py", language="Python"),
        ]
        b_dlg = BenchmarkDialog(impls, parent=win)
        assert b_dlg.btn_run.isEnabled() is True
        b_dlg.impl_list.item(0).setCheckState(Qt.CheckState.Unchecked)
        assert b_dlg.btn_run.isEnabled() is False
        b_dlg.impl_list.item(0).setCheckState(Qt.CheckState.Checked)
        b_dlg._on_accept()
        assert b_dlg.benchmark_spec is not None
        assert len(b_dlg.benchmark_spec.implementations) == 2
        b_dlg.close()

        # 5. CompareDialog marks what differs
        c_dlg = CompareDialog(
            active_name="main.c",
            active_text="int a = 1;\n",
            references=[("ref.c", "int a = 2;\n")],
            parent=win,
        )
        assert c_dlg.right_edit.toPlainText() == "int a = 2;" and c_dlg.right_edit.marked_lines() == [0]
        c_dlg.close()

        # 6. FindInProjectDialog searches project files
        f_dlg = FindInProjectDialog(
            lambda q, cs, ww: boot.controller.search_project(q, case_sensitive=cs, whole_word=ww),
            win,
        )
        f_dlg.query_edit.setText("sort_array")
        f_dlg.run_search()
        assert f_dlg.hit_count() >= 2
        f_dlg.close()

        # 7. Recovery, Toolchain, Environment, DiagnosticReport, Help, About
        from infrastructure.persistence.journal import JournalEntry, RecoveryCandidate

        r_dlg = RecoveryDialog(["src/main.c"], win)
        r_dlg._choose("restore_all")
        assert r_dlg.choice == "restore_all"
        assert r_dlg.btn_restore.isEnabled() is True

        newer_cand = RecoveryCandidate(
            rel_path="src/main.py",
            entry=JournalEntry(
                project_id="p1",
                rel_path="src/main.py",
                timestamp_utc="2026-12-07T12:00:00Z",
                sha256="abc",
                snapshot_file="s.snap",
                app_version="1.0",
                size_bytes=10,
            ),
            reason="file_newer_than_snapshot",
        )
        r_dlg_newer = RecoveryDialog([newer_cand], win)
        assert r_dlg_newer.btn_restore.isEnabled() is False
        assert "newer than snapshot" in r_dlg_newer.path_list.item(0).text()
        assert "2026-12-07T12:00:00Z" in r_dlg_newer.path_list.item(0).text()
        r_dlg_newer.close()

        py_opts, cc_opts = boot.controller.toolchain_choices()
        tc_dlg = SelectToolchainDialog(
            python_options=py_opts,
            compiler_options=cc_opts,
            current_python="auto",
            current_compiler="auto",
            parent=win,
        )
        tc_dlg.close()

        env_dlg = EnvironmentDetailsDialog(boot.controller.environment_view(), win)
        assert "PowerPoint" in env_dlg.box.toPlainText()
        env_dlg.close()

        rep_md = boot.controller.build_diagnostic_report_markdown()
        dr_dlg = DiagnosticReportDialog(rep_md, win)
        dr_dlg._copy()
        assert "Copied" in dr_dlg.lbl_copied.text()
        dr_dlg.close()

        h_dlg = HelpShortcutsDialog({}, win)
        h_dlg.filter_edit.setText("Spotlight")
        visible_rows = [r for r in range(h_dlg.table.rowCount()) if not h_dlg.table.isRowHidden(r)]
        assert len(visible_rows) >= 3
        h_dlg.close()

        ab_dlg = AboutLicensesDialog("1.0.0", "", win)
        assert "LGPLv3" in ab_dlg.lic_box.toPlainText()
        ab_dlg.close()
    finally:
        win.close()
        boot.uninstall_crash_hook()


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_all_demo_scenarios_render_with_sample_banner(
    scenario: str,
    isolated_paths: WorkspacePaths,
) -> None:
    boot = create_application([f"--demo={scenario}"], paths=isolated_paths)
    win = boot.window
    try:
        win.show()
        QApplication.processEvents()
        assert not win.top_mode_banner.isHidden()
        assert "Sample Demo Scenario" in win.lbl_top_banner.text()
        assert scenario in win.lbl_top_banner.text()
        assert win.pages.currentIndex() == 1
    finally:
        win.close()
        boot.uninstall_crash_hook()


def test_no_hardcoded_hex_colors_in_ui_or_palette() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    hex_re = re.compile(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?\b")
    targets = list((repo_root / "ui").rglob("*.py")) + [repo_root / "theme" / "palette.py"]
    offenders: list[str] = []
    for p in targets:
        txt = p.read_text(encoding="utf-8")
        for m in hex_re.finditer(txt):
            offenders.append(f"{p.relative_to(repo_root)}:{m.group(0)}")
    assert offenders == []


def test_notes_flush_on_project_close_and_skip_noop_write(isolated_paths: WorkspacePaths) -> None:
    boot = create_application(["--safe"], paths=isolated_paths)
    win = boot.window
    try:
        win.home_view.btn_sample.click()
        QApplication.processEvents()
        proj_root = boot.controller.projects.root
        assert proj_root is not None
        notes_file = proj_root / "notes" / "notes.md"
        assert notes_file.is_file()

        # Saving identical content must not rewrite notes.md or bump mtime.
        before_mtime = notes_file.stat().st_mtime_ns
        boot.controller.save_notes(notes_file.read_text(encoding="utf-8"))
        assert notes_file.stat().st_mtime_ns == before_mtime

        # Typing in notes and closing before the 400ms debounce timer fires must flush the edit.
        win.workbench.notes_view.editor.setPlainText("---\nslide: 2\n---\nFlushed on close")
        assert win.workbench._notes_save_timer.isActive()
        win._close_current_project()
        assert notes_file.read_text(encoding="utf-8") == "---\nslide: 2\n---\nFlushed on close"
        assert not win.workbench._notes_save_timer.isActive()
    finally:
        win.close()
        boot.uninstall_crash_hook()


def test_stage_banner_offers_stills_outline_fallback_on_access_denied(isolated_paths: WorkspacePaths) -> None:
    """P1-7: COM_ACCESS_DENIED shows a one-click 'Switch to Stills / Outline' banner button."""
    boot = create_application(["--safe"], paths=isolated_paths)
    win = boot.window
    try:
        win.show()
        stage = win.stage
        fired: list[bool] = []
        stage.com_fallback_requested.connect(lambda: fired.append(True))
        denied = PresentationViewState(
            deck_name="Deck.pptx",
            backend_mode=BackendMode.COM_LIVE,
            session_state=SessionState.ERROR,
            error=ErrorInfo(
                ErrorClass.COM_BACKEND, "COM_ACCESS_DENIED", "Windows blocked PowerPoint automation.",
                recovery_action="fallback",
            ),
        )
        stage.apply_state(denied)
        assert not stage.btn_cap_fallback.isHidden()
        stage.btn_cap_fallback.click()
        assert fired == [True]
        gone = PresentationViewState(
            deck_name="Deck.pptx",
            backend_mode=BackendMode.COM_LIVE,
            session_state=SessionState.ERROR,
            error=ErrorInfo(ErrorClass.COM_BACKEND, "COM_BACKEND_GONE", "The PowerPoint show was closed."),
        )
        stage.apply_state(gone)
        assert stage.btn_cap_fallback.isHidden()
    finally:
        win.close()
        boot.uninstall_crash_hook()
