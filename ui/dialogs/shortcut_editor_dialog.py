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
from contracts.errors import ValidationError
from core.settings import SettingsStore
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
            "Double-click a shortcut to rebind. Global shortcuts never hijack typing in the "
            "code editor or terminal input unless Ctrl+Alt is held.",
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

        self.table = QTableWidget(len(COMMAND_TABLE), 5, self)
        self.table.setHorizontalHeaderLabels(["Command", "Category", "Shortcut", "Scope", "Reset"])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        hdr_view = self.table.horizontalHeader()
        hdr_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr_view.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr_view.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr_view.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr_view.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellDoubleClicked.connect(lambda r, _c: self._prompt_row(r))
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

        self._row_by_cmd: dict[str, int] = {cmd.id: i for i, cmd in enumerate(COMMAND_TABLE)}
        self._populate_table()

    # -- Table & conflict evaluation -------------------------------------------------------

    def _effective_map(self) -> dict[str, str]:
        return {
            cmd.id: self._overrides.get(cmd.id, cmd.shortcut or "")
            for cmd in COMMAND_TABLE
        }

    def _populate_table(self) -> None:
        self._populating = True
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

                combo = QComboBox(self.table)
                combo.setAccessibleName(f"Scope for {cmd.label}")
                for scope_name in CANONICAL_SCOPES:
                    combo.addItem(scope_name, scope_name)
                active_scope = self._scopes.get(cmd.id, canonical_scope(cmd.scope))
                combo.setCurrentIndex(max(0, combo.findData(active_scope)))
                combo.currentIndexChanged.connect(
                    lambda _idx, cid=cmd.id, cb=combo: self.set_command_scope(cid, str(cb.currentData()))
                )
                self.table.setCellWidget(row, 3, combo)

                btn_reset = QPushButton("Reset", self.table)
                btn_reset.setAccessibleName(f"Reset {cmd.label}")
                btn_reset.clicked.connect(lambda _c=False, cid=cmd.id: self.reset_command(cid))
                self.table.setCellWidget(row, 4, btn_reset)
        finally:
            self._populating = False
        self._refresh_rows_and_conflicts()
        self._apply_filter(self.search_edit.text())

    def _refresh_rows_and_conflicts(self) -> None:
        by_cmd = self._effective_map()
        for row, cmd in enumerate(COMMAND_TABLE):
            sc = by_cmd[cmd.id]
            item = self.table.item(row, 2)
            if item is not None:
                item.setText(sc or "—")
            combo = self.table.cellWidget(row, 3)
            if isinstance(combo, QComboBox):
                target = self._scopes.get(cmd.id, canonical_scope(cmd.scope))
                idx = combo.findData(target)
                if idx >= 0 and combo.currentIndex() != idx:
                    combo.blockSignals(True)
                    combo.setCurrentIndex(idx)
                    combo.blockSignals(False)
            btn = self.table.cellWidget(row, 4)
            if isinstance(btn, QPushButton):
                btn.setEnabled(cmd.id in self._overrides or cmd.id in self._scopes)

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
        if command_id not in COMMAND_BY_ID or getattr(self, "_populating", False):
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
        Path(path).write_text(payload, encoding="utf-8")

    def import_from_path(self, path: Path | str) -> None:
        raw = Path(path).read_text(encoding="utf-8")
        overrides, scopes = import_bindings_json(raw)
        self._overrides = dict(overrides)
        self._scopes = dict(scopes)
        self._refresh_rows_and_conflicts()

    def save_changes(self) -> None:
        self._store.set("keyboard.overrides", dict(self._overrides))
        self._store.set("keyboard.scopes", dict(self._scopes))
        self._on_saved()

    # -- Slots -----------------------------------------------------------------------------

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
            self.export_to_path(dest)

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
        except ValidationError as exc:
            QMessageBox.warning(self, "Import Shortcuts", exc.info.safe_message)

    def _on_save_clicked(self) -> None:
        self.save_changes()
        self.accept()
