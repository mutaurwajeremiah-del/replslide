"""Keyboard Shortcut Editor dialog (v2.x B7).

Searchable command->key table with scope overrides (global|presenter|editor),
live conflict warnings, per-command and full resets, JSON export/import, and persistence.
Zero hex colour literals and zero infrastructure imports.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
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
from ui import chrome
from ui.dialogs.settings_dialog import KeyCaptureDialog


class ShortcutEditorDialog(QDialog):
    """Dedicated shortcut editor with search, conflict warning, scopes, and JSON export/import."""

    def __init__(
        self,
        store: SettingsStore,
        *,
        on_saved: Callable[[], None] = lambda: None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Keyboard Shortcuts")
        self.setObjectName("shortcutEditorDialog")
        self.resize(860, 560)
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

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        hdr = QLabel(
            "Double-click a shortcut to rebind, or click Scope to change scope. Global shortcuts never "
            "hijack typing in the code editor or terminal input unless Ctrl+Alt is held.",
            self,
        )
        hdr.setObjectName("captionLabel")
        hdr.setWordWrap(True)
        root.addWidget(hdr)

        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)
        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("Search commands, categories, shortcuts, or scopes…")
        self.search_edit.setAccessibleName("Filter keyboard shortcuts")
        self.search_edit.textChanged.connect(self._apply_filter)
        top_bar.addWidget(self.search_edit, 1)

        self.btn_edit = QPushButton("Edit Shortcut…", self)
        self.btn_edit.setAccessibleName("Edit selected command shortcut")
        self.btn_edit.clicked.connect(self._edit_selected)
        top_bar.addWidget(self.btn_edit)

        self.scope_combo = QComboBox(self)
        self.scope_combo.setAccessibleName("Selected command scope")
        for scope_name in CANONICAL_SCOPES:
            self.scope_combo.addItem(scope_name, scope_name)
        self.scope_combo.currentIndexChanged.connect(self._on_selected_scope_changed)
        top_bar.addWidget(self.scope_combo)

        self.btn_reset_one = QPushButton("Reset", self)
        self.btn_reset_one.setAccessibleName("Reset selected command shortcut and scope")
        self.btn_reset_one.clicked.connect(self._reset_selected)
        top_bar.addWidget(self.btn_reset_one)
        root.addLayout(top_bar)

        self.banner_conflict = QFrame(self)
        self.banner_conflict.setObjectName("bannerWarning")
        bl = QHBoxLayout(self.banner_conflict)
        bl.setContentsMargins(10, 6, 10, 6)
        self.lbl_conflict = QLabel("", self.banner_conflict)
        self.lbl_conflict.setWordWrap(True)
        bl.addWidget(self.lbl_conflict, 1)
        self.banner_conflict.hide()
        root.addWidget(self.banner_conflict)

        self.table = QTableWidget(len(COMMAND_TABLE), 4, self)
        self.table.setHorizontalHeaderLabels(["Command", "Category", "Shortcut", "Scope"])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        chrome.narrow_columns(self.table)
        hdr_view = self.table.horizontalHeader()
        hdr_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr_view.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr_view.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr_view.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellDoubleClicked.connect(self._on_cell_double_clicked)
        self.table.currentCellChanged.connect(lambda row, *_rest: self._sync_selection_controls(row))
        root.addWidget(self.table, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.btn_reset_all = QPushButton("Reset All", self)
        self.btn_reset_all.clicked.connect(self.reset_all)
        footer.addWidget(self.btn_reset_all)

        self.btn_export = QPushButton("Export JSON…", self)
        self.btn_export.clicked.connect(self._on_export_clicked)
        footer.addWidget(self.btn_export)

        self.btn_import = QPushButton("Import JSON…", self)
        self.btn_import.clicked.connect(self._on_import_clicked)
        footer.addWidget(self.btn_import)

        footer.addStretch(1)

        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.clicked.connect(self.reject)
        footer.addWidget(self.btn_cancel)

        self.btn_save = QPushButton("Save", self)
        self.btn_save.setObjectName("primaryButton")
        self.btn_save.setDefault(True)
        self.btn_save.clicked.connect(self._on_save_clicked)
        footer.addWidget(self.btn_save)
        root.addLayout(footer)

        self._populate_table()
        if COMMAND_TABLE:
            self.table.selectRow(0)
            self._sync_selection_controls(0)

    # -- Table & conflict evaluation -------------------------------------------------------

    def _effective_map(self) -> dict[str, str]:
        return {
            cmd.id: self._overrides.get(cmd.id, cmd.shortcut or "")
            for cmd in COMMAND_TABLE
        }

    def _populate_table(self) -> None:
        self.table.setUpdatesEnabled(False)
        try:
            for row, cmd in enumerate(COMMAND_TABLE):
                lbl_item = QTableWidgetItem(cmd.label)
                lbl_item.setToolTip(cmd.id)
                self.table.setItem(row, 0, lbl_item)

                cat = cmd.id.split(".", 1)[0].replace("_", " ").title()
                self.table.setItem(row, 1, QTableWidgetItem(cat))

                sc = self._overrides.get(cmd.id, cmd.shortcut or "")
                sc_item = QTableWidgetItem(sc or "—")
                sc_item.setData(Qt.ItemDataRole.UserRole, cmd.id)
                self.table.setItem(row, 2, sc_item)

                scope_val = self._scopes.get(cmd.id, canonical_scope(cmd.scope))
                self.table.setItem(row, 3, QTableWidgetItem(scope_val))
        finally:
            self.table.setUpdatesEnabled(True)
        self._refresh_rows_and_conflicts()
        self._apply_filter(self.search_edit.text())

    def _sync_selection_controls(self, row: int) -> None:
        if not (0 <= row < len(COMMAND_TABLE)):
            self.scope_combo.setEnabled(False)
            self.btn_reset_one.setEnabled(False)
            return
        cmd = COMMAND_TABLE[row]
        self.scope_combo.setEnabled(True)
        scope_val = self._scopes.get(cmd.id, canonical_scope(cmd.scope))
        idx = self.scope_combo.findData(scope_val)
        if idx >= 0 and self.scope_combo.currentIndex() != idx:
            self.scope_combo.blockSignals(True)
            self.scope_combo.setCurrentIndex(idx)
            self.scope_combo.blockSignals(False)
        self.btn_reset_one.setEnabled(cmd.id in self._overrides or cmd.id in self._scopes)

    def _refresh_rows_and_conflicts(self) -> None:
        by_cmd = self._effective_map()
        self.table.setUpdatesEnabled(False)
        try:
            for row, cmd in enumerate(COMMAND_TABLE):
                sc = by_cmd[cmd.id]
                sc_item = self.table.item(row, 2)
                if sc_item is not None:
                    sc_item.setText(sc or "—")
                scope_item = self.table.item(row, 3)
                if scope_item is not None:
                    scope_item.setText(self._scopes.get(cmd.id, canonical_scope(cmd.scope)))
        finally:
            self.table.setUpdatesEnabled(True)
        self._sync_selection_controls(self.table.currentRow())

        conflicts = audit_shortcuts(
            {cid: sc for cid, sc in by_cmd.items() if sc},
            scope_overrides=self._scopes,
        )
        self._conflicts = [c for c in conflicts if c.kind != "altgr_risk"]
        if not self._conflicts:
            self.banner_conflict.hide()
            self.lbl_conflict.setText("")
        else:
            lines = []
            for c in self._conflicts[:4]:
                names = ", ".join(COMMAND_BY_ID[cid].label if cid in COMMAND_BY_ID else cid for cid in c.commands)
                lines.append(f"{c.shortcut} ({names}): {c.message}")
            if len(self._conflicts) > 4:
                lines.append(f"…and {len(self._conflicts) - 4} more conflict(s).")
            self.lbl_conflict.setText("Conflict warning: " + " | ".join(lines))
            self.banner_conflict.show()

    def _apply_filter(self, query: str) -> None:
        q = query.strip().casefold()
        by_cmd = self._effective_map()
        for row, cmd in enumerate(COMMAND_TABLE):
            cat = cmd.id.split(".", 1)[0]
            sc = by_cmd[cmd.id]
            scope = self._scopes.get(cmd.id, canonical_scope(cmd.scope))
            hay = f"{cmd.label} {cmd.id} {cat} {sc} {scope}".casefold()
            self.table.setRowHidden(row, bool(q) and q not in hay)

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
        self._refresh_rows_and_conflicts()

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
        self._refresh_rows_and_conflicts()

    def reset_command(self, command_id: str) -> None:
        self._overrides.pop(command_id, None)
        self._scopes.pop(command_id, None)
        self._refresh_rows_and_conflicts()

    def reset_all(self) -> None:
        self._overrides.clear()
        self._scopes.clear()
        self._refresh_rows_and_conflicts()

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
        self._refresh_rows_and_conflicts()

    def save_changes(self) -> None:
        self._store.set("keyboard.overrides", dict(self._overrides))
        self._store.set("keyboard.scopes", dict(self._scopes))
        self._on_saved()

    # -- Slots -----------------------------------------------------------------------------

    def _on_selected_scope_changed(self, _idx: int) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(COMMAND_TABLE):
            self.set_command_scope(COMMAND_TABLE[row].id, str(self.scope_combo.currentData()))

    def _reset_selected(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(COMMAND_TABLE):
            self.reset_command(COMMAND_TABLE[row].id)

    def _on_cell_double_clicked(self, row: int, col: int) -> None:
        if not (0 <= row < len(COMMAND_TABLE)):
            return
        if col == 3:
            cmd = COMMAND_TABLE[row]
            cur = self._scopes.get(cmd.id, canonical_scope(cmd.scope))
            nxt = CANONICAL_SCOPES[(CANONICAL_SCOPES.index(cur) + 1) % len(CANONICAL_SCOPES)]
            self.set_command_scope(cmd.id, nxt)
            return
        self._prompt_row(row)

    def _edit_selected(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self._prompt_row(row)

    def _prompt_row(self, row: int) -> None:
        if not (0 <= row < len(COMMAND_TABLE)):
            return
        cmd = COMMAND_TABLE[row]
        cur = self._overrides.get(cmd.id, cmd.shortcut or "")
        dlg = KeyCaptureDialog(cmd.label, cur, self)
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            candidate = dlg.chord.strip()
        finally:
            dlg.deleteLater()
        if candidate:
            try:
                candidate = str(parse_chord(candidate))
            except ValidationError as exc:
                QMessageBox.warning(self, "Invalid Shortcut", exc.info.safe_message)
                return
        self.set_command_shortcut(cmd.id, candidate)

    def _on_export_clicked(self) -> None:
        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Export Keyboard Shortcuts",
            "replslide_shortcuts.json",
            "JSON Files (*.json)",
        )
        if dest:
            try:
                self.export_to_path(dest)
            except AppError as exc:  # read-only, or held by OneDrive or an antivirus scan
                QMessageBox.warning(self, "Export Shortcuts", exc.info.safe_message)

    def _on_import_clicked(self) -> None:
        src, _ = QFileDialog.getOpenFileName(
            self,
            "Import Keyboard Shortcuts",
            "",
            "JSON Files (*.json)",
        )
        if not src:
            return
        try:
            self.import_from_path(src)
        except AppError as exc:
            QMessageBox.warning(self, "Import Shortcuts", exc.info.safe_message)

    def _on_save_clicked(self) -> None:
        self.save_changes()
        self.accept()
