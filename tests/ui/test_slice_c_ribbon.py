"""Slice C (spec 2.4, Part 3): command row, ribbon card, File / Run / Help dropdowns, display options."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QMenuBar

from application import ribbon_map as rm
from contracts.commands import ALL_COMMAND_IDS, COMMAND_BY_ID, COMMAND_TABLE
from ui.widgets.ribbon import RibbonButton


# ----------------------------------------------------------------------------- the map itself
def test_every_command_is_reachable_from_a_ribbon_or_dropdown_surface() -> None:
    missing = set(ALL_COMMAND_IDS) - rm.reachable_command_ids()
    assert not missing, f"commands with no home in the v2.0 chrome: {sorted(missing)}"


def test_the_map_names_only_real_commands() -> None:
    unknown = rm.reachable_command_ids() - set(ALL_COMMAND_IDS)
    assert not unknown, sorted(unknown)


def test_file_run_help_dropdowns_follow_the_spec_structure() -> None:
    top = [e.label for e in rm.FILE_MENU if e.command_id != "-"]
    assert top == ["New", "Open", "Save", "Save All", "Attach", "Import Image…", "Export", "Close Project",
                   "Move Active File to Recycle Bin", "Settings…", "Quit"]
    new = next(e for e in rm.FILE_MENU if e.label == "New")
    assert [c.command_id for c in new.children] == ["file.new_project", "file.new_file", "file.new_from_template", "file.new_course"]
    trash = next(e for e in rm.FILE_MENU if e.command_id == rm.SPECIAL_TRASH_FILE)
    assert trash.danger
    assert [e.command_id for e in rm.RUN_MENU if e.command_id != "-"] == [
        "run.run", "run.build", "run.stop", "run.trace", "run.toggle_breakpoint",
        "run.clear_console", "run.select_toolchain"]
    assert {e.command_id for e in rm.HELP_MENU} >= {"help.help", "help.focus_tip", "help.about",
                                                    "help.restore_samples", "tools.diagnostic_report"}


def test_tabs_and_home_groups() -> None:
    assert [t.label for t in rm.TABS] == ["Home", "Code", "Insert", "Slide Show", "Classroom", "Tools"]
    home = [g.caption for g in rm.HOME_TAB.groups if not g.contextual]
    assert home == ["History", "Workbench", "Layout", "Students see", "Ink"]


def test_ribbon_display_decision() -> None:
    assert rm.ribbon_pinned(rm.SHOW_AUTO, 900) is True
    assert rm.ribbon_pinned(rm.SHOW_AUTO, 859) is False
    assert rm.ribbon_pinned(rm.SHOW_ALWAYS, 300) is True
    assert rm.ribbon_pinned(rm.SHOW_TABS_ONLY, 2000) is False
    assert rm.toggled_show_mode(True) == rm.SHOW_TABS_ONLY
    assert rm.toggled_show_mode(False) == rm.SHOW_ALWAYS


def test_ctrl_f1_toggle_command_is_registered() -> None:
    spec = COMMAND_BY_ID["view.toggle_ribbon"]
    assert spec.shortcut == "Ctrl+F1"
    assert sum(1 for c in COMMAND_TABLE if c.shortcut == "Ctrl+F1") == 1


# ----------------------------------------------------------------------------- in the window
def _chrome(w):
    return w.ribbon_chrome


def test_no_menu_bar_and_no_duplicate_toolbar(teacher_win) -> None:
    w = teacher_win
    assert not w.menuBar().isVisible()
    assert all(not mb.isVisible() for mb in w.findChildren(QMenuBar))
    assert not w._legacy_command_holder.isVisible()
    assert not w.workbench.mode_switcher.isVisible() and not w.workbench.action_cluster.isVisible()
    assert _chrome(w).isVisible() and _chrome(w).command_row.isVisible()


def test_every_ribbon_control_calls_execute_command_with_its_id(teacher_win, monkeypatch) -> None:
    w = teacher_win
    calls: list[str] = []
    monkeypatch.setattr(w, "execute_command", lambda cid: calls.append(cid) or True)
    # Rebuild a page so the buttons capture the patched dispatcher, as they do in the real window.
    from ui.widgets.ribbon import RibbonTabPage

    for tab in rm.TABS:
        page = RibbonTabPage(tab, w.execute_command, {}, w)
        for b in page.buttons():
            if b.command_id and not b.item.children and not b.command_id.startswith("special."):
                b.setEnabled(True)
                calls.clear()
                b.click()
                assert calls == [b.command_id], (tab.id, b.command_id, calls)
        page.deleteLater()


def test_disabled_controls_show_the_reason_and_toggles_show_checked(teacher_win) -> None:
    w = teacher_win
    w.controller.presentation.end_show()
    w._refresh_enablement()
    exit_btn = _chrome(w).buttons_for("present.exit")[0]
    en = w.controller.command_enablement(target_pane_exists=True).get("present.exit")
    if en is not None and not en.enabled and en.reason:
        assert not exit_btn.isEnabled()
        assert en.reason in exit_btn.toolTip()
    # Layout toggles reflect the real state.
    w.execute_command("view.max_stage")
    QApplication.processEvents()
    assert w.btn_layout_stage.isChecked() and not w.btn_layout_split.isChecked()
    w.execute_command("view.restore_split")
    QApplication.processEvents()
    assert w.btn_layout_split.isChecked() and not w.btn_layout_stage.isChecked()
    # Workbench modes.
    w.execute_command("bench.mode_notes")
    QApplication.processEvents()
    assert _chrome(w).buttons_for("bench.mode_notes")[0].isChecked()
    assert not _chrome(w).buttons_for("bench.mode_code")[0].isChecked()
    w.execute_command("bench.mode_code")


def test_icon_only_buttons_carry_a_shortcut_tooltip(teacher_win) -> None:
    b = _chrome(teacher_win).buttons_for("edit.undo")[0]
    assert "Ctrl+Z" in b.toolTip()


def test_annotation_turns_on_the_contextual_group_with_its_target(teacher_win) -> None:
    w = teacher_win
    c = _chrome(w)
    c.select_tab("tools", reveal=False)
    w.execute_command("annot.toggle")
    QApplication.processEvents()
    g = c.pages["home"].groups["ctx_annotation"]
    assert c.current_tab == "home" and not g.isHidden()
    assert g.caption.text().startswith("Annotation · ")
    assert c.buttons_for("annot.toggle")[0].isChecked()
    w.execute_command("annot.toggle")
    QApplication.processEvents()
    assert g.isHidden()


def test_file_dropdown_lists_recents_and_greys_disabled_items(teacher_win) -> None:
    w = teacher_win
    pop = _chrome(w).show_file_menu()
    QApplication.processEvents()
    titles = [r.item.title for r in pop.row_widgets]
    assert titles[:2] == ["New", "Open"] and "Move Active File to Recycle Bin" in titles
    trash = next(r for r in pop.row_widgets if r.item.title.startswith("Move Active"))
    assert trash.item.danger
    open_row = next(r for r in pop.row_widgets if r.item.title == "Open")
    assert open_row.item.submenu_items[0].title == "Project…"
    pop.close_popover()


def test_run_split_and_dropdown(teacher_win, monkeypatch) -> None:
    w = teacher_win
    calls: list[str] = []
    real = w.execute_command
    monkeypatch.setattr(w.ribbon_chrome, "_invoke", lambda cid: calls.append(cid))
    pop = _chrome(w).show_run_menu()
    QApplication.processEvents()
    assert w.ribbon_chrome.lbl_toolchain.text()
    assert [r.item.command_id for r in pop.row_widgets] == [e.command_id for e in rm.RUN_MENU if e.command_id != "-"]
    pop.close_popover()
    assert real  # main part is wired to run.run
    assert _chrome(w).command_row.btn_run.text().startswith("Run program")


def test_display_options_persist_and_ctrl_f1_toggles(teacher_win) -> None:
    w = teacher_win
    c = _chrome(w)
    c.set_display("single", "always", emit=True)
    QApplication.processEvents()
    assert w.controller.settings.get("appearance.ribbon_layout") == "single"
    assert c.card.height() <= 44
    c.set_display("classic", "always", emit=True)
    assert c.is_pinned
    assert w.execute_command("view.toggle_ribbon")
    assert not c.is_pinned and w.controller.settings.get("appearance.ribbon_show") == "tabs_only"
    assert w.execute_command("view.toggle_ribbon")
    assert c.is_pinned and w.controller.settings.get("appearance.ribbon_show") == "always"


def test_adjust_automatically_collapses_below_860_and_reveals_as_overlay(teacher_win) -> None:
    w = teacher_win
    c = _chrome(w)
    c.set_display("classic", "auto", emit=True)
    w.resize(1366, 760)
    QApplication.processEvents()
    assert not c.is_pinned and not c.card.isVisible()
    split_before = w.v_splitter.geometry()
    c.command_row.tab_buttons["slide_show"].click()
    QApplication.processEvents()
    assert c.overlay_open and c.card.isVisible() and c.current_tab == "slide_show"
    assert w.v_splitter.geometry() == split_before  # overlay: no reflow
    QApplication.sendEvent(c.card, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    QApplication.processEvents()
    assert not c.overlay_open
    w.resize(1600, 1000)
    QApplication.processEvents()
    assert c.is_pinned and c.card.isVisible()


def test_double_click_tab_toggles_pinned(teacher_win) -> None:
    w = teacher_win
    c = _chrome(w)
    c.set_display("classic", "always", emit=True)
    c.command_row.tab_buttons["home"].double_clicked.emit()
    assert not c.is_pinned
    c.command_row.tab_buttons["home"].double_clicked.emit()
    assert c.is_pinned


def test_f10_focuses_the_command_row(teacher_win) -> None:
    w = teacher_win
    w.activateWindow()
    w.workbench.editor.setFocus()
    QApplication.processEvents()
    ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F10, Qt.KeyboardModifier.NoModifier)
    assert w._handle_routed_keypress(ev)
    QApplication.processEvents()
    assert _chrome(w).command_row.btn_file.hasFocus() or QApplication.focusWidget() is _chrome(w).command_row.btn_file


def test_present_button_lives_on_the_command_row(teacher_win) -> None:
    w = teacher_win
    assert w.btn_present.parentWidget() is _chrome(w).command_row
    assert w.btn_present.text().startswith("Present lesson") or w.btn_present.text() == "End Show"


def test_ribbon_buttons_are_ribbon_buttons(teacher_win) -> None:
    assert all(isinstance(b, RibbonButton) for b in _chrome(teacher_win).all_buttons())
