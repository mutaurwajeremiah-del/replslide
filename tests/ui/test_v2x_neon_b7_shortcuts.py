"""Lane B (B7) tests: ShortcutEditorDialog, scopes, JSON import/export, and focus-safe routing."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from application.keyboard_router import (
    RoutingContext,
    canonical_scope,
    default_bindings,
    effective_bindings,
    effective_scope,
    export_bindings_json,
    import_bindings_json,
    parse_chord,
    route_key,
)
from contracts.commands import COMMAND_TABLE
from contracts.enums import FocusZone
from core.settings import SettingsStore
from ui.dialogs.shortcut_editor_dialog import ShortcutEditorDialog


def test_shortcut_editor_search_conflicts_scopes_reset_and_json_persistence(tmp_path: Path, app) -> None:
    store = SettingsStore(tmp_path / "settings.json")
    store.load()
    saved_calls: list[int] = []

    dlg = ShortcutEditorDialog(store, on_saved=lambda: saved_calls.append(1))
    try:
        # 1. Search filters table rows accurately
        dlg.set_search_text("Bottom Panel")
        visible = [r for r in range(dlg.table.rowCount()) if not dlg.table.isRowHidden(r)]
        assert len(visible) >= 1
        assert any("Bottom Panel" in dlg.table.item(r, 0).text() for r in visible)
        dlg.set_search_text("")

        # 2. Rebind & live conflict banner (assign file.open_project to existing Ctrl+N -> file.new_project)
        dlg.set_command_shortcut("file.open_project", "Ctrl+N")
        assert dlg.current_conflicts()
        assert not dlg.banner_conflict.isHidden()
        assert "Conflict warning:" in dlg.lbl_conflict.text()

        # 3. Reset single restores default and clears conflict
        dlg.reset_command("file.open_project")
        assert not dlg.current_conflicts()
        assert dlg.banner_conflict.isHidden()

        # 4. Customize shortcut + scope, export JSON, reset_all, then import JSON
        dlg.set_command_shortcut("help.about", "Ctrl+Alt+H")
        dlg.set_command_scope("help.about", "editor")
        json_file = tmp_path / "shortcuts.json"
        dlg.export_to_path(json_file)

        dlg.reset_all()
        assert dlg._overrides == {}
        assert dlg._scopes == {}

        dlg.import_from_path(json_file)
        assert dlg._overrides["help.about"] == "Ctrl+Alt+H"
        assert dlg._scopes["help.about"] == "editor"

        dlg.save_changes()
        assert len(saved_calls) == 1
    finally:
        dlg.close()

    # Persists across reopening a new dialog instance
    dlg2 = ShortcutEditorDialog(store)
    try:
        assert dlg2._overrides["help.about"] == "Ctrl+Alt+H"
        assert dlg2._scopes["help.about"] == "editor"
    finally:
        dlg2.close()


def test_export_import_bindings_json_roundtrip() -> None:
    raw = export_bindings_json({"file.save": "Ctrl+Shift+Alt+S"}, {"view.toggle_bottom_panel": "editor"})
    ov, sc = import_bindings_json(raw)
    assert ov == {"file.save": "Ctrl+Shift+Alt+S"}
    assert sc == {"view.toggle_bottom_panel": "editor"}
    assert canonical_scope("Stage") == "presenter"
    assert canonical_scope("Editor") == "editor"
    assert canonical_scope("Window") == "global"
    assert effective_scope("view.toggle_bottom_panel", sc) == "editor"


def test_global_shortcuts_never_fire_when_typing_unless_ctrl_alt(teacher_win) -> None:
    w = teacher_win
    bindings = default_bindings()

    # Direct router check: Ctrl+J (global Window scope) & F1 (global App scope) suppressed when typing
    ed_ctx = RoutingContext(FocusZone.WORKBENCH, text_input_focused=True)
    assert route_key(parse_chord("Ctrl+J"), ed_ctx, bindings) is None
    assert route_key(parse_chord("F1"), ed_ctx, bindings) is None
    # Editor-scoped Ctrl+S and Ctrl+Alt+* global shortcuts STILL pass
    assert route_key(parse_chord("Ctrl+S"), ed_ctx, bindings) == "file.save"
    assert route_key(parse_chord("Ctrl+Alt+P"), ed_ctx, bindings) == "projector.next_source"

    # Program input box in Console: neither Ctrl+J nor Ctrl+S fires unless Ctrl+Alt
    prog_ctx = RoutingContext(FocusZone.BOTTOM_PANEL, text_input_focused=True, program_input_focused=True)
    assert route_key(parse_chord("Ctrl+J"), prog_ctx, bindings) is None
    assert route_key(parse_chord("Ctrl+S"), prog_ctx, bindings) is None
    assert route_key(parse_chord("Ctrl+Alt+P"), prog_ctx, bindings) == "projector.next_source"

    # Integration check via MainWindow._handle_routed_keypress on code editor & console input
    w.show()
    w.activateWindow()
    w.bottom_panel.set_collapsed(False)
    w.bottom_panel.select_tab("terminal")
    QApplication.processEvents()

    for widget in (w.workbench.editor, w.bottom_panel.console.input):
        if widget is w.bottom_panel.console.input:
            widget.setEnabled(True)
        widget.setFocus()
        QApplication.processEvents()
        ev_ctrl_j = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)
        assert not w._handle_routed_keypress(ev_ctrl_j)

        ev_ctrl_alt_j = QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_J,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier,
        )
        assert w._handle_routed_keypress(ev_ctrl_alt_j)
