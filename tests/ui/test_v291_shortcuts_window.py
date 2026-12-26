"""2.9.1, plan 7.2: Keyboard shortcuts and Change shortcut as drawn."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QTableWidget

from contracts.commands import COMMAND_TABLE
from core.settings import SettingsStore
from ui.dialogs import shortcut_editor_dialog as sed
from ui.dialogs.settings_dialog import KeyCaptureDialog
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.shortcut_list import area_of


@pytest.fixture
def dlg(app, tmp_path: Path):
    d = sed.ShortcutEditorDialog(SettingsStore(tmp_path / "settings.json"))
    d.show()
    QApplication.processEvents()
    yield d
    d.close()
    d.deleteLater()
    QApplication.processEvents()


def _press(monkeypatch, keys: str, seen: list | None = None):
    class Press(KeyCaptureDialog):
        def exec(self):  # noqa: A003
            self._show_keys(keys)
            if seen is not None:
                seen.append(self.lbl_state.text())
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(sed, "KeyCaptureDialog", Press)


def test_it_is_the_drawn_window(dlg) -> None:
    assert isinstance(dlg, DialogShell) and not dlg.findChildren(QTableWidget)
    assert dlg.lbl_title.text() == "Keyboard shortcuts"
    assert dlg.lbl_purpose.text() == "Pick a command, then press the keys you want."
    assert [dlg.buttons.itemAt(i).widget().text() for i in range(dlg.buttons.count()) if dlg.buttons.itemAt(i).widget()] == [
        "Reset all", "Import", "Export", "Cancel", "Save"]
    assert dlg.cmb_area.itemText(0) == "All areas"
    assert all(area_of(c.id) != "Other" for c in COMMAND_TABLE)


def test_a_row_says_its_name_its_area_and_its_keys(dlg) -> None:
    dlg.list.select("file.open_project")
    said = dlg.list.currentItem().data(Qt.ItemDataRole.AccessibleTextRole)
    assert said.casefold() == "open project, file, ctrl+o"
    dlg.list.select("file.export_project")
    assert dlg.list.currentItem().data(Qt.ItemDataRole.AccessibleTextRole).endswith("Not set")


def test_the_area_menu_and_the_search_work_together(dlg) -> None:
    dlg.cmb_area.setCurrentIndex(dlg.cmb_area.findData("Projector"))
    assert dlg.list.shown_ids() and all(area_of(i) == "Projector" for i in dlg.list.shown_ids())
    dlg.set_search_text("larger")
    assert dlg.list.shown_ids() == ["projector.code_larger"]
    dlg.set_search_text("zzzz")
    assert dlg.lbl_nothing.isVisible()


def test_picking_a_command_and_pressing_keys_that_are_taken(dlg, monkeypatch) -> None:
    seen: list[str] = []
    _press(monkeypatch, "Ctrl+N", seen)
    dlg.list.select("file.open_project")
    dlg.list.setFocus()
    QTest.keyClick(dlg.list, Qt.Key.Key_Return)
    assert "uses these keys now" in seen[0]
    assert dlg.list.keys_of("file.open_project") == "Ctrl+N" and dlg.list.keys_of("file.new_project") == ""
    assert not dlg.current_conflicts()
    assert dict(dlg._store.get("keyboard.overrides") or {}) == {}, "nothing is kept before Save"
    dlg.btn_save.click()
    assert dlg._store.get("keyboard.overrides")["file.open_project"] == "Ctrl+N"


def test_the_right_click_menu_keeps_where_it_works_and_the_way_back(dlg) -> None:
    dlg.set_command_shortcut("help.about", "Ctrl+Alt+H")
    menu = dlg.menu_for("help.about")
    texts = [a.text() for a in menu.actions() if a.text()]
    assert texts == ["Change keys", "Remove shortcut", "Back to no keys", "Everywhere", "Only while presenting", "Only while editing"]
    next(a for a in menu.actions() if a.text() == "Only while editing").trigger()
    assert dlg._scopes == {"help.about": "editor"}
    next(a for a in dlg.menu_for("help.about").actions() if a.text().startswith("Back to")).trigger()
    assert dlg._scopes == {} and dlg._overrides == {}


def test_change_shortcut_says_whether_the_keys_are_free(app) -> None:
    d = KeyCaptureDialog("Open project…", "Ctrl+O", used_by=lambda keys: ["New project"] if keys == "Ctrl+N" else [])
    d.show()
    try:
        assert d.lbl_title.text() == "Change shortcut" and d.lbl_purpose.text() == "Open project"
        QTest.keyClick(d, Qt.Key.Key_O, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        assert d.lbl_chord.text() == "Ctrl+Shift+O" and d.lbl_state.text() == "Nothing else uses these keys."
        QTest.keyClick(d, Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier)
        assert d.lbl_state.text() == "New project uses these keys now. It will have none."
        d.btn_remove.click()
        assert d.chord == "" and d.result() == QDialog.DialogCode.Accepted
    finally:
        d.close()
        d.deleteLater()
