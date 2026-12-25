"""UI & accessibility regression tests for ReplSlide 2.0.1 fixes (U1-U10, F5, F7-F9, F11, F13, Problems, Snippets)."""
from __future__ import annotations

import gc
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QAccessible, QColor, QGuiApplication, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QTabBar,
    QWidget,
)

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import DiagnosticCategory, SessionState, Severity, StreamTag
from contracts.view_states import OutputLine, ProblemItem, ProblemsViewState, RunViewState
from domain.ai_studio.models import StudioSettings
from infrastructure.ai_studio.secrets_store import MemorySecretStore
from theme.tokens import contrast_ratio


def _pump(n: int = 10) -> None:
    for _ in range(n):
        QApplication.processEvents()


def test_u1_run_dropdown_shortens_toolchain_keeps_tooltip_and_caps_width(teacher_win, monkeypatch) -> None:
    w = teacher_win
    from contracts.view_states import CompilerEnv, EnvironmentViewState, PythonEnv

    long_cc = "gcc.EXE (MinGW-W64 x86_64-ucrt-posix-seh, built by Brecht Sanders, r3) 14.2.0"
    env = EnvironmentViewState(
        c_compiler=CompilerEnv(found=True, name="gcc", version=long_cc),
        python=PythonEnv(found=True, version="3.13.9"),
    )
    monkeypatch.setattr(w.controller, "environment_view", lambda: env)
    pop = w.ribbon_chrome.show_run_menu()
    _pump()
    try:
        lbl = w.ribbon_chrome.lbl_toolchain
        assert lbl.text() == "GCC 14.2 · Python 3.13"
        assert "14.2.0" in lbl.toolTip() and "Brecht Sanders" in lbl.toolTip()
        assert pop.width() <= 340
    finally:
        pop.close_popover()


def test_u2_u3_u4_command_row_alignment_clearance_and_placement(teacher_win) -> None:
    w = teacher_win
    w.resize(1366, 768)
    _pump(15)
    rc = w.ribbon_chrome
    row = rc.command_row

    controls = [
        row.btn_file,
        row.findChild(QWidget, "runSplit"),
        *row.tab_buttons.values(),
        row.btn_command_palette,
        row.btn_present,
        row.btn_help,
    ]
    assert all(c is not None and c.isVisible() for c in controls)
    heights = {c.height() for c in controls}
    assert heights <= {30, 32, 36}, heights  # v2.9.1 drawing: tabs 30, round buttons 32, Search, Run and Present 36
    centers = [c.geometry().center().y() for c in controls]
    assert max(centers) - min(centers) <= 1, centers

    # U3: ribbon tabs sit completely inside commandRow and strictly above LAB / STAGE pane headers
    row_rect = QRect(row.mapTo(w.workspace_page, QPoint(0, 0)), row.size())
    lab_hdr = w.workbench.header
    stage_hdr = w.stage.header
    lab_rect = QRect(lab_hdr.mapTo(w.workspace_page, QPoint(0, 0)), lab_hdr.size())
    stage_rect = QRect(stage_hdr.mapTo(w.workspace_page, QPoint(0, 0)), stage_hdr.size())
    for b in row.tab_buttons.values():
        b_rect = QRect(b.mapTo(w.workspace_page, QPoint(0, 0)), b.size())
        assert b_rect.top() >= row_rect.top()
        assert b_rect.bottom() <= row_rect.bottom()
        assert b_rect.bottom() < lab_rect.top()
        assert b_rect.bottom() < stage_rect.top()

    # U4: project name in LAB header, Search centred between tabs and Present, Present not clipped
    assert w.workbench.lbl_project.isVisible() and w.workbench.lbl_project.text()
    assert row.lbl_project.isHidden()
    last_tab_right = max(b.geometry().right() for b in row.tab_buttons.values())
    assert row.btn_command_palette.geometry().left() > last_tab_right
    assert row.btn_command_palette.geometry().right() < row.btn_present.geometry().left()
    assert row.btn_present.geometry().top() >= 4


def test_u5_present_opens_presenter_view_directly_and_end_show_closes_it(teacher_win, monkeypatch) -> None:
    w = teacher_win
    # 2.0.3: one screen asks each time; the teacher picks Presenter View here.
    monkeypatch.setattr(w, "_ask_single_screen_present", lambda: "presenter")
    w.btn_present.click()
    _pump(20)
    assert w.controller.presentation.view_state().session_state is SessionState.RUNNING
    assert w.presenter.view.isVisible()

    # Two-click End Show on Presenter View (or end_show_requested) ends show and hides Presenter View
    w.presenter.view.end_show_requested.emit()
    _pump(15)
    assert w.controller.presentation.view_state().session_state is not SessionState.RUNNING
    assert not w.presenter.view.isVisible()


def test_u6_stage_header_mode_combo_not_clipped(teacher_win) -> None:
    w = teacher_win
    w.resize(1366, 768)
    _pump(15)
    hdr = w.stage.header
    cb = w.stage.mode_combo
    assert cb.geometry().top() >= 2
    assert cb.geometry().bottom() <= hdr.height() - 2


def test_u7_overflow_and_trace_buttons_hide_duplicate_menu_indicator(teacher_win) -> None:
    w = teacher_win
    assert w.workbench.btn_overflow.objectName() == "iconButton"
    assert w.workbench.btn_wb_trace.objectName() == "iconButton"
    qss = QApplication.instance().styleSheet()
    assert "QToolButton#iconButton::menu-indicator" in qss
    assert "image: none" in qss


def test_u8_popover_row_icons_vertically_centered_with_label(teacher_win) -> None:
    w = teacher_win
    pop = w.ribbon_chrome.show_file_menu()
    _pump(15)
    try:
        row_w = next(r for r in pop.row_widgets if r.item.icon)
        assert row_w.icon_btn.height() == 18
        icon_cy = row_w.icon_btn.geometry().center().y()
        lbl_cy = row_w.lbl_title.mapTo(row_w, row_w.lbl_title.rect().center()).y()
        assert abs(icon_cy - lbl_cy) <= 2, (icon_cy, lbl_cy)
    finally:
        pop.close_popover()


def test_u9_bottom_panel_starts_minimised_persists_explicit_choice_and_ignores_auto_open(tmp_path: Path, app, monkeypatch) -> None:
    monkeypatch.setattr(QDialog, "exec", lambda self, *a, **k: 0)
    monkeypatch.setattr(QMessageBox, "exec", lambda self, *a, **k: 0)
    paths = WorkspacePaths(tmp_path / "cfg", tmp_path / "data", tmp_path / "cache", tmp_path / "logs")
    boot1 = create_application(["--safe"], paths=paths, run_com_probe=False)
    try:
        w1 = boot1.window
        w1.show()
        w1.home_view.btn_sample.click()
        _pump(15)
        assert w1.bottom_panel.is_collapsed is True
        assert boot1.controller.settings.get("appearance.bottom_panel_state") == "minimised"

        # Output arriving auto-opens at compact without overwriting the saved startup preference
        w1._on_run_state(
            RunViewState(
                state=w1.controller.execution.view_state().state,
                run_id="r_u9",
                output_stream=(OutputLine(1, StreamTag.STDOUT, "hello"),),
            )
        )
        _pump()
        assert w1.bottom_panel.is_collapsed is False
        assert boot1.controller.settings.get("appearance.bottom_panel_state") == "minimised"

        # Explicit user choice persists across restart
        w1.bottom_panel.btn_size_expanded.click()
        _pump()
        assert boot1.controller.settings.get("appearance.bottom_panel_state") == "expanded"
        w1._confirm_unsaved_before_close = lambda *a, **k: True
        w1.close()
    finally:
        boot1.uninstall_crash_hook()

    boot2 = create_application(["--safe"], paths=paths, run_com_probe=False)
    try:
        w2 = boot2.window
        w2.show()
        _pump(15)
        assert w2.bottom_panel.is_collapsed is False
        assert w2.bottom_panel.btn_size_expanded.isChecked()
        w2._confirm_unsaved_before_close = lambda *a, **k: True
        w2.close()
    finally:
        boot2.uninstall_crash_hook()


def test_u10_presenting_status_bar_repolishes_children_and_meets_contrast(teacher_win) -> None:
    w = teacher_win
    w.btn_present.click()
    _pump(20)
    sb = w.statusBar()
    assert sb.property("presenting") == "true"

    colors = w.theme_manager.colors()
    want_fg = QColor(colors["on-accent"])
    accent_bg = colors["accent"]
    assert contrast_ratio(colors["on-accent"], accent_bg) >= 4.5

    lbl_fg = w.lbl_save_pill.palette().color(w.lbl_save_pill.foregroundRole())
    btn_fg = w.btn_problems.palette().color(w.btn_problems.foregroundRole())
    assert lbl_fg.name().lower() == want_fg.name().lower()
    assert btn_fg.name().lower() == want_fg.name().lower()

    w.controller.presentation.end_show()
    _pump(10)


def test_problems_tab_and_status_bar_counts_agree(teacher_win) -> None:
    w = teacher_win
    item = ProblemItem(
        id="ref:1",
        category=DiagnosticCategory.DIFFERS_FROM_REFERENCE,
        message="Differs from reference",
        file="src/main.c",
        line=1,
        col=1,
        severity=Severity.WARNING,
    )
    st = ProblemsViewState(
        items=(item,),
        counts_by_category={DiagnosticCategory.DIFFERS_FROM_REFERENCE: 1},
    )
    w._on_problems_state(st)
    _pump()
    assert w.bottom_panel.tab_strip.tabText(2) == "Problems  1"
    assert w.btn_problems.text() == "1 reference difference"  # v2.x C1: says which kind; same count as the tab

    w.btn_problems.click()
    _pump()
    assert w.bottom_panel.tabs.currentIndex() == 2


def test_snippet_inserts_on_new_line_after_closing_brace(teacher_win) -> None:
    w = teacher_win
    ed = w.workbench.editor
    ed.setPlainText("void f(void) {}\n")
    cur = ed.textCursor()
    cur.setPosition(len("void f(void) {}"))
    ed.setTextCursor(cur)
    w.workbench._insert_code_snippet("int *arr = malloc(4);\nfree(arr);")
    txt = ed.toPlainText()
    assert "}int" not in txt
    assert "}\nint *arr = malloc(4);\nfree(arr);" in txt


def test_f5_settings_new_project_ai_studio_release_widgets_on_close(tmp_path: Path, app, monkeypatch) -> None:
    paths = WorkspacePaths(tmp_path / "cfg", tmp_path / "data", tmp_path / "cache", tmp_path / "logs")
    boot = create_application(["--safe"], paths=paths, run_com_probe=False)
    win = boot.window
    win.show()
    _pump(15)

    def quick_reject(self, *a, **k):
        self.show()
        _pump(4)
        self.reject()
        return int(QDialog.DialogCode.Rejected)

    monkeypatch.setattr(QDialog, "exec", quick_reject)
    monkeypatch.setattr(QMessageBox, "exec", lambda self, *a, **k: 0)

    def flush_deleted() -> None:
        _pump(6)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        gc.collect()
        _pump(4)

    # Warm up once (first call may initialize caches/fonts)
    for opener in (win._open_settings_dialog, win._open_new_project_dialog, lambda: win._open_ai_studio(exec_dialog=True)):
        opener()
        flush_deleted()

    baseline = len(QApplication.allWidgets())
    for _ in range(3):
        win._open_settings_dialog()
        flush_deleted()
        win._open_new_project_dialog()
        flush_deleted()
        win._open_ai_studio(exec_dialog=True)
        flush_deleted()

    after = len(QApplication.allWidgets())
    assert after - baseline <= 2, f"Leaked {after - baseline} widgets (baseline={baseline}, after={after})"
    win._confirm_unsaved_before_close = lambda *a, **k: True
    win.close()
    boot.uninstall_crash_hook()


def test_f7_settings_dialog_fits_1366x768_at_150_percent(tmp_path: Path, app, monkeypatch) -> None:
    from application.workspace_controller import WorkspacePaths
    from core.settings import SettingsStore
    from ui.dialogs.settings_dialog import SettingsDialog

    class _FakeScreen:
        def availableGeometry(self) -> QRect:
            return QRect(0, 0, 911, 512)

        def geometry(self) -> QRect:
            return QRect(0, 0, 911, 512)

    monkeypatch.setattr(QGuiApplication, "primaryScreen", staticmethod(lambda: _FakeScreen()))
    monkeypatch.setattr(QGuiApplication, "screenAt", staticmethod(lambda _pt: _FakeScreen()))
    monkeypatch.setattr(QWidget, "screen", lambda _self: _FakeScreen())

    store = SettingsStore(tmp_path / "settings.json")
    store.load()
    dlg = SettingsDialog(store)
    dlg.show()
    _pump(15)
    try:
        assert dlg.height() <= 512
        assert dlg.width() <= 911
        box = dlg.findChild(QDialogButtonBox)
        assert box is not None
        close_btn = box.button(QDialogButtonBox.StandardButton.Close)
        assert close_btn is not None
        bottom_in_dlg = close_btn.mapTo(dlg, close_btn.rect().bottomLeft()).y()
        assert bottom_in_dlg <= dlg.height()
    finally:
        dlg.close()


def _is_focus_visible(w: QWidget) -> bool:
    w.clearFocus()
    QApplication.processEvents()
    a = w.grab().toImage()
    w.setFocus(Qt.FocusReason.TabFocusReason)
    QApplication.processEvents()
    b = w.grab().toImage()
    return a != b


def test_f8_f9_tab_chain_cycles_without_trap_and_every_stop_shows_focus_mark(teacher_win) -> None:
    w = teacher_win
    w.resize(1366, 768)
    w.show()
    w.raise_()
    w.activateWindow()
    _pump(15)

    ed = w.workbench.editor
    ed.set_tab_moves_focus(True)
    ed.setFocus()
    _pump(5)
    assert QApplication.focusWidget() is ed

    seen: list[QWidget] = []
    prev = None
    stuck = 0
    cycled = False
    for i in range(80):
        fw = QApplication.focusWidget()
        assert fw is not None
        if fw is prev:
            stuck += 1
            assert stuck < 3, f"Keyboard trap at {fw.objectName() or type(fw).__name__}"
        else:
            stuck = 0
        prev = fw
        if fw not in seen:
            seen.append(fw)
        elif i > 10 and fw is seen[0]:
            cycled = True
            break
        QTest.keyClick(fw, Qt.Key.Key_Tab)
        QApplication.processEvents()

    assert len(seen) > 21, f"Expected > 21 stops, got {len(seen)}"
    assert cycled, "Tab chain did not cycle back to editor within 80 presses"

    missing_mark = []
    for ctrl in seen:
        if ctrl is ed:
            continue
        if not _is_focus_visible(ctrl):
            missing_mark.append(f"{type(ctrl).__name__}:{ctrl.objectName() or ctrl.accessibleName()}")
    assert not missing_mark, f"Controls missing visible focus mark: {missing_mark}"


def test_f11_ai_studio_create_tab_inputs_have_accessible_names(tmp_path: Path, app) -> None:
    from application.ai_studio.service import AIStudioService
    from ui.dialogs.ai_studio_dialog import AIStudioDialog

    svc = AIStudioService(secrets=MemorySecretStore())
    dlg = AIStudioDialog(svc, output_dir=tmp_path, initial_settings=StudioSettings())
    dlg.show()
    _pump(10)
    try:
        unnamed = []
        for w in dlg.findChildren(QWidget):
            if not isinstance(w, (QPlainTextEdit, QLineEdit, QComboBox, QSpinBox)):
                continue
            if not w.isVisibleTo(dlg) or not w.isEnabled():
                continue
            if isinstance(w, QLineEdit) and isinstance(w.parentWidget(), (QComboBox, QSpinBox)):
                continue
            iface = QAccessible.queryAccessibleInterface(w)
            name = iface.text(QAccessible.Text.Name).strip() if iface is not None else ""
            if not name:
                unnamed.append(f"{type(w).__name__}:{w.objectName()}")
        assert not unnamed, unnamed
    finally:
        dlg.close()


def test_f13_settings_formats_pinned_projects_tuple_readably(tmp_path: Path, app) -> None:
    from core.settings import SettingsStore
    from ui.dialogs.settings_dialog import SettingsDialog

    store = SettingsStore(tmp_path / "settings.json")
    store.load()
    dlg = SettingsDialog(store)
    try:
        _spec, ctrl = dlg._controls["general.pinned_projects"]
        assert ctrl.text() == "None"
        store.set("general.pinned_projects", ("C:/projA", "C:/projB"))
        dlg.sync_from_store()
        assert ctrl.text() == "C:/projA, C:/projB"
    finally:
        dlg.close()
