"""Slice I (spec 2.11-2.20): Part 2B Office & VS Code gaps regression tests."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QTextCharFormat
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPlainTextEdit

from application.keyboard_router import audit_shortcuts, effective_bindings
from application.ribbon_map import reachable_command_ids
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.commands import ALL_COMMAND_IDS
from contracts.enums import DiagnosticCategory, SessionState, StreamTag
from contracts.view_states import PresentationViewState, ProblemItem, ProblemsViewState, SlideSummary


def _flush() -> None:
    for _ in range(5):
        QApplication.processEvents()


@pytest.fixture()
def ide_win(tmp_path: Path):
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
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.controller.presentation.end_show()
        w.close()
        boot.uninstall_crash_hook()


def test_zero_shortcut_conflicts_and_full_command_reachability() -> None:
    collisions = [c for c in audit_shortcuts(effective_bindings({})) if c.kind != "altgr_risk"]
    assert collisions == []
    assert ALL_COMMAND_IDS <= reachable_command_ids()


def test_command_palette_modes_and_quick_open(ide_win) -> None:
    w = ide_win
    pal = w.command_palette

    # Command mode ('>') filters and lists shortcuts
    pal.open_mode(">word wrap")
    _flush()
    assert pal.isVisible() and pal.list_results.count() >= 1
    assert "Word Wrap" in pal.list_results.item(0).text()
    pal.close()

    # Slide mode ('#') lists slides
    w.stage.apply_state(
        PresentationViewState(
            deck_name="D.pptx", slide_count=2, slide_index=1,
            slides=(SlideSummary(1, "Intro"), SlideSummary(2, "Analysis")),
        )
    )
    # Use palette direct provider check with slides_provider
    pal._slides_provider = lambda: (SlideSummary(1, "Intro"), SlideSummary(2, "Analysis"))
    pal.open_mode("#analysis")
    _flush()
    assert pal.list_results.count() == 1 and "#2" in pal.list_results.item(0).text()
    pal.close()

    # Quick Open file mode (with :line suffix)
    files = pal._files_provider()
    assert files, "sample project should expose files"
    target = Path(files[0]).name
    pal.open_mode(f"{target}:3")
    _flush()
    assert pal.list_results.count() >= 1
    assert ":3" in pal.list_results.item(0).text()
    pal.close()


def test_explorer_sidebar_and_search_view(ide_win) -> None:
    w = ide_win
    esb = w.workbench.explorer_sidebar
    assert esb.isVisible(), "v2.x C3: the Explorer is open by default"
    w.execute_command("view.toggle_explorer")
    _flush()
    assert not esb.isVisible()
    w.execute_command("view.toggle_explorer")
    _flush()
    assert esb.isVisible() and esb.tree.topLevelItemCount() >= 1

    w.execute_command("view.search_view")
    _flush()
    assert esb.stack.currentIndex() == 1
    esb.ed_search.setText("sort")
    esb.run_search()
    assert "match" in esb.lbl_search_summary.text()


def test_floating_find_overlay_on_code_and_notes(ide_win) -> None:
    w = ide_win
    wb = w.workbench
    wb.editor.setPlainText("alpha beta alpha gamma alpha")
    w.execute_command("edit.find")
    _flush()
    ov = wb.find_overlay
    assert ov.isVisible()
    ov.ed_find.setText("alpha")
    ov.step(backwards=False)
    assert ov.lbl_count.text().endswith("of 3")
    ov.btn_toggle_replace.setChecked(True)
    assert ov.replace_row.isVisible()
    ov.ed_replace.setText("ALPHA")
    assert ov.replace_all() == 3
    ov.close_overlay()
    assert not ov.isVisible()

    # Notes mode opens NotesView FindOverlay cleanly
    from contracts.enums import WorkbenchMode

    wb.set_mode(WorkbenchMode.NOTES)
    wb.notes_view.editor.setPlainText("slide note one two one")
    w.execute_command("edit.find")
    _flush()
    assert wb.notes_find_overlay.isVisible()
    wb.notes_find_overlay.ed_find.setText("one")
    assert wb.notes_find_overlay.lbl_count.text().endswith("of 2")


def test_status_bar_squiggles_problem_nav_clickable_console_and_editor_options(ide_win) -> None:
    w = ide_win
    sb = w.statusBar()
    assert 24 <= sb.height() <= 28  # drawn 28 px high in v2.9.1
    assert sb.property("presenting") != "true"
    w._on_presentation_state(PresentationViewState(deck_name="d.pptx", session_state=SessionState.RUNNING))
    assert sb.property("presenting") == "true"

    # Squiggly diagnostics & F8 next_problem
    active = w.controller.tabs.active or "src/main.c"
    w.workbench.editor.setPlainText("int a = 1;\nint b = missing;\n")
    item = ProblemItem(
        id="p1", category=DiagnosticCategory.COMPILER_ERROR, message="missing semicolon",
        file=active, line=2, col=4,
    )
    w._on_problems_state(ProblemsViewState(items=(item,)))
    assert "1 error" in w.btn_problems.text()  # v2.x C1: plain words, not "1E"
    sels = w.workbench.editor.extraSelections()
    assert any(s.format.underlineStyle() == QTextCharFormat.UnderlineStyle.WaveUnderline for s in sels)
    w.execute_command("editor.next_problem")
    assert w.workbench.editor.textCursor().blockNumber() + 1 == 2
    sels_after = w.workbench.editor.extraSelections()
    assert any(s.format.underlineStyle() == QTextCharFormat.UnderlineStyle.WaveUnderline for s in sels_after)

    # ConsoleView clickable file:line:col signal
    clicked = []
    con = w.bottom_panel.console
    con.file_location_clicked.connect(lambda p, ln, col: clicked.append((p, ln, col)))
    con._insert_lines(con.output.textCursor(), [f"{active}:4:2: warning: unused"], StreamTag.STDERR)
    # Move cursor onto link and verify regex detects it cleanly
    pos_text = con.output.toPlainText()
    m = con._FILE_LOC_RE.search(pos_text)
    assert m is not None and m.group("line") == "4" and m.group("col") == "2"

    # Word wrap & editor display options
    assert w.workbench.editor.lineWrapMode() == QPlainTextEdit.LineWrapMode.NoWrap
    w.execute_command("view.word_wrap")
    assert w.workbench.editor.lineWrapMode() == QPlainTextEdit.LineWrapMode.WidgetWidth
    w.controller.settings.set("editor.cursor_style", "block")
    w._apply_all_settings_and_theme()
    assert w.workbench.editor.cursorWidth() == 9


def test_context_menu_notifications_dnd_focustip_host_and_keytips(ide_win) -> None:
    w = ide_win
    # Context menu: Select All present; LSP hidden by default, shown when lsp.enabled=True
    m1 = w.context_menus.editor_menu(QPoint(5, 5))
    labels1 = [a.text() for a in m1.actions()]
    assert any("Select All" in t for t in labels1)
    assert not any("Language Server" in t for t in labels1)
    w.controller.settings.set("lsp.enabled", True)
    m2 = w.context_menus.editor_menu(QPoint(5, 5))
    assert any("Language Server" in a.text() for a in m2.actions())

    # Notifications history + DND while presenting
    w._on_presentation_state(PresentationViewState(deck_name="d.pptx", session_state=SessionState.RUNNING))
    w.toast.show_toast("Silenced test toast")
    assert any(it.suppressed and "Silenced" in it.message for it in w.notifications.history)

    # FocusTip NEVER attaches to StageModeWindow
    w.controller.settings.set("presentation.focus_tip_shown", False)
    w.focus_tip.safe_mode = False
    assert w.focus_tip._banner_for(w.stage_mode_window).parentWidget() is not w.stage_mode_window
    assert w.focus_tip.maybe_show(w.stage_mode_window) is True
    assert w.focus_tip.banner.parentWidget() is w

    # Ribbon key-tips toggle cleanly
    w.ribbon_chrome.set_key_tips(True)
    assert "[F]" in w.ribbon_chrome.command_row.btn_file.text()
    w.ribbon_chrome.set_key_tips(False)
    assert w.ribbon_chrome.command_row.btn_file.text() == "File"
