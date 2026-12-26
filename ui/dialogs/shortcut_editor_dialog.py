"""Keyboard shortcuts (v2.9.1): pick a command, then press the keys you want.

Right-click a command for where its keys work, to remove them, or to put them back. Nothing is kept until Save.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QWidget,
)

from application.keyboard_router import (
    CANONICAL_SCOPES,
    Conflict,
    audit_shortcuts,
    canonical_scope,
    export_bindings_json,
    import_bindings_json,
    parse_chord,
)
from contracts.commands import COMMAND_BY_ID, COMMAND_TABLE
from contracts.errors import AppError, ValidationError
from core.atomicio import atomic_write_text
from core.settings import SettingsStore
from ui.dialogs.settings_dialog import KeyCaptureDialog
from ui.widgets.controls import SearchField
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.shortcut_list import AREAS, ShortcutList, name_of

_WORKS = {"global": "Everywhere", "presenter": "Only while presenting", "editor": "Only while editing"}


class ShortcutEditorDialog(DialogShell):

    def __init__(
        self,
        store: SettingsStore,
        *,
        on_saved: Callable[[], None] = lambda: None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__("Keyboard shortcuts", "Pick a command, then press the keys you want.", parent=parent)
        self.resize(680, 526)
        self._store = store
        self._on_saved = on_saved

        self._overrides: dict[str, str] = {
            str(k): str(v)
            for k, v in dict(store.get("keyboard.overrides") or {}).items()
            if str(k) in COMMAND_BY_ID
        }
        self._scopes: dict[str, str] = {
            str(k): canonical_scope(str(v))
            for k, v in dict(store.get("keyboard.scopes") or {}).items()
            if str(k) in COMMAND_BY_ID
        }
        self._conflicts: list[Conflict] = []

        top = QHBoxLayout()
        top.setSpacing(8)
        self.search_edit = SearchField(self)
        self.search_edit.setPlaceholderText("Search commands or keys")
        self.search_edit.setAccessibleName("Search commands or keys")
        self.search_edit.textChanged.connect(self._apply_filter)
        top.addWidget(self.search_edit, 1)
        self.cmb_area = QComboBox(self)
        self.cmb_area.setAccessibleName("Part of the app")
        self.cmb_area.addItem("All areas", "")
        for area in AREAS:
            self.cmb_area.addItem(area, area)
        self.cmb_area.setFixedWidth(150)
        self.cmb_area.currentIndexChanged.connect(self._apply_filter)
        top.addWidget(self.cmb_area)
        self.body.addLayout(top)

        self.banner_conflict = QFrame(self)
        self.banner_conflict.setObjectName("bannerWarning")
        inside = QHBoxLayout(self.banner_conflict)
        inside.setContentsMargins(12, 8, 12, 8)
        self.lbl_conflict = QLabel("", self.banner_conflict)
        self.lbl_conflict.setWordWrap(True)
        inside.addWidget(self.lbl_conflict, 1)
        self.banner_conflict.hide()
        self.body.addWidget(self.banner_conflict)

        self.list = ShortcutList(self)
        self.list.setToolTip("Click a command to change its keys. Right-click it for more.")
        self.list.picked.connect(self._change)
        self.list.more.connect(self._on_more)
        self.body.addWidget(self.list, 1)
        self.lbl_nothing = QLabel("", self)
        self.lbl_nothing.setObjectName("softText")
        self.lbl_nothing.hide()
        self.body.addWidget(self.lbl_nothing)

        self.btn_reset_all = self.add_button("Reset all", "ghostButton", name="Reset all shortcuts")
        self.btn_reset_all.clicked.connect(self.reset_all)
        self.btn_import = self.add_button("Import", "ghostButton", name="Import shortcuts from a file")
        self.btn_import.clicked.connect(self._on_import_clicked)
        self.btn_export = self.add_button("Export", "ghostButton", name="Export shortcuts to a file")
        self.btn_export.clicked.connect(self._on_export_clicked)
        self.buttons.addStretch(1)
        self.btn_cancel = self.add_button("Cancel", "ghostButton")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_save = self.add_button("Save", "primaryButton")
        self.btn_save.setDefault(True)
        self.btn_save.clicked.connect(self._on_save_clicked)
        self._refresh()

    # -- what is shown -------------------------------------------------------------------------

    def _effective_map(self) -> dict[str, str]:
        return {cmd.id: self._overrides.get(cmd.id, cmd.shortcut or "") for cmd in COMMAND_TABLE}

    def _refresh(self) -> None:
        by_cmd = self._effective_map()
        self.list.show_keys(by_cmd)
        self._apply_filter()
        self.btn_reset_all.setEnabled(bool(self._overrides or self._scopes))
        conflicts = audit_shortcuts({cid: keys for cid, keys in by_cmd.items() if keys}, scope_overrides=self._scopes)
        self._conflicts = [c for c in conflicts if c.kind != "altgr_risk"]
        lines = []
        for c in self._conflicts[:4]:
            names = " and ".join(name_of(COMMAND_BY_ID[cid].label) if cid in COMMAND_BY_ID else cid for cid in c.commands)
            lines.append(f"{c.shortcut} is used by {names}." if len(c.commands) > 1 else f"{c.shortcut}, {names}: {c.message}")
        if len(self._conflicts) > 4:
            lines.append(f"And {len(self._conflicts) - 4} more like this.")
        self.lbl_conflict.setText("\n".join(lines))
        self.banner_conflict.setVisible(bool(lines))

    def _apply_filter(self, *_args) -> None:
        typed = self.search_edit.text()
        found = self.list.narrow(typed, str(self.cmb_area.currentData() or ""))
        self.lbl_nothing.setText("" if found else "No command matches that.")
        self.lbl_nothing.setVisible(not found)

    def _on_more(self, command_id: str, at: QPoint) -> None:
        self.menu_for(command_id).popup(at)

    def menu_for(self, command_id: str) -> QMenu:
        """Everything that can be done with one command."""
        cmd = COMMAND_BY_ID[command_id]
        menu = QMenu(self)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.addAction("Change keys", lambda: self._change(command_id))
        remove = menu.addAction("Remove shortcut", lambda: self.set_command_shortcut(command_id, ""))
        remove.setEnabled(bool(self._effective_map()[command_id]))
        back = menu.addAction(f"Back to {cmd.shortcut}" if cmd.shortcut else "Back to no keys", lambda: self.reset_command(command_id))
        back.setEnabled(command_id in self._overrides or command_id in self._scopes)
        menu.addSeparator()
        works = self._scopes.get(command_id, canonical_scope(cmd.scope))
        for scope, said in _WORKS.items():
            act = menu.addAction(said, lambda sc=scope: self.set_command_scope(command_id, sc))
            act.setCheckable(True)
            act.setChecked(scope == works)
        return menu

    # -- Public mutation API (used by UI and tests) ----------------------------------------

    def set_search_text(self, text: str) -> None:
        self.search_edit.setText(text)

    def current_conflicts(self) -> list[Conflict]:
        return list(self._conflicts)

    def set_command_shortcut(self, command_id: str, shortcut: str) -> None:
        if command_id not in COMMAND_BY_ID:
            return
        cleaned = shortcut.strip()
        if cleaned:
            cleaned = str(parse_chord(cleaned))
        default_sc = COMMAND_BY_ID[command_id].shortcut or ""
        if cleaned == default_sc:
            self._overrides.pop(command_id, None)
        else:
            self._overrides[command_id] = cleaned
        self._refresh()

    def set_command_scope(self, command_id: str, scope: str) -> None:
        if command_id not in COMMAND_BY_ID:
            return
        norm = str(scope or "").strip().casefold()
        if norm not in CANONICAL_SCOPES:
            return
        default_scope = canonical_scope(COMMAND_BY_ID[command_id].scope)
        if norm == default_scope:
            self._scopes.pop(command_id, None)
        else:
            self._scopes[command_id] = norm
        self._refresh()

    def reset_command(self, command_id: str) -> None:
        self._overrides.pop(command_id, None)
        self._scopes.pop(command_id, None)
        self._refresh()

    def reset_all(self) -> None:
        self._overrides.clear()
        self._scopes.clear()
        self._refresh()

    def export_to_path(self, path: Path | str) -> None:
        payload = export_bindings_json(self._overrides, self._scopes)
        atomic_write_text(Path(path), payload, encoding="utf-8")  # raises PersistenceError in plain words

    def import_from_path(self, path: Path | str) -> None:
        name = Path(path).name
        try:
            raw = Path(path).read_bytes().decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValidationError("SHORTCUTS_NOT_TEXT", f"'{name}' is not a shortcuts file "
                                  "(it is not UTF-8 text). Nothing was changed.") from exc
        except OSError as exc:
            raise ValidationError("SHORTCUTS_UNREADABLE", f"'{name}' could not be read. Nothing was changed.") from exc
        overrides, scopes = import_bindings_json(raw)
        self._overrides = dict(overrides)
        self._scopes = dict(scopes)
        self._refresh()

    def save_changes(self) -> None:
        self._store.set("keyboard.overrides", dict(self._overrides))
        self._store.set("keyboard.scopes", dict(self._scopes))
        self._on_saved()

    # -- Slots -----------------------------------------------------------------------------

    def _change(self, command_id: str) -> None:
        cmd = COMMAND_BY_ID[command_id]
        keys_now = self._effective_map()
        current = keys_now[command_id]

        def used_by(keys: str) -> str:
            if keys == current:
                return ""
            return next((name_of(COMMAND_BY_ID[cid].label) for cid, k in keys_now.items() if k == keys and cid != command_id), "")

        dlg = KeyCaptureDialog(cmd.label, current, self, used_by=used_by)
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            chosen = dlg.chord.strip()
        finally:
            dlg.deleteLater()
        if chosen:
            try:
                chosen = str(parse_chord(chosen))
            except ValidationError as exc:
                QMessageBox.warning(self, "These keys can't be used", exc.info.safe_message)
                return
            for other, keys in keys_now.items():
                if keys == chosen and other != command_id:
                    self.set_command_shortcut(other, "")  # the window said so
        self.set_command_shortcut(command_id, chosen)

    def _on_export_clicked(self) -> None:
        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Export shortcuts",
            "replslide_shortcuts.json",
            "Shortcut files (*.json)",
        )
        if dest:
            try:
                self.export_to_path(dest)
            except AppError as exc:  # read-only, or held by OneDrive or an antivirus scan
                QMessageBox.warning(self, "Export shortcuts", exc.info.safe_message)

    def _on_import_clicked(self) -> None:
        src, _ = QFileDialog.getOpenFileName(
            self,
            "Import shortcuts",
            "",
            "Shortcut files (*.json)",
        )
        if not src:
            return
        try:
            self.import_from_path(src)
        except AppError as exc:
            QMessageBox.warning(self, "Import shortcuts", exc.info.safe_message)

    def _on_save_clicked(self) -> None:
        self.save_changes()
        self.accept()
