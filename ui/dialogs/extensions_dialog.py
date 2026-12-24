from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from application.extension_service import ExtensionService
from contracts.errors import AppError
from ui import chrome


class ExtensionsDialog(QDialog):
    """Manage built-in and user declarative classroom extensions and VS Code .code-snippets."""

    def __init__(
        self,
        service: ExtensionService,
        *,
        on_extensions_changed: Callable[[], None] = lambda: None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Classroom Extensions & Snippets")
        self.setModal(True)
        self.resize(880, 470)
        self._service = service
        self._on_changed = on_extensions_changed
        self._updating = False

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        note_frame = QFrame(self)
        note_frame.setObjectName("bannerInfo")
        nl = QVBoxLayout(note_frame)
        nl.setContentsMargins(14, 10, 14, 10)
        lbl_note = QLabel(
            "ReplSlide supports safe, declarative classroom packs (.pwext.json) and "
            "standard VS Code snippet files (.code-snippets). Arbitrary VS Code Marketplace .vsix "
            "extensions require a Node.js Extension Host and are not supported.",
            note_frame,
        )
        lbl_note.setWordWrap(True)
        nl.addWidget(lbl_note)
        root.addWidget(note_frame)

        self.table = QTableWidget(0, 5, self)
        self.table.setHorizontalHeaderLabels(["Enabled", "Extension", "Kind", "Contributions", "Description"])
        self.table.setAccessibleName("Installed classroom extensions")
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setMinimumSectionSize(38)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(True)
        chrome.narrow_columns(self.table)
        hdr = self.table.horizontalHeader()
        hdr.setStretchLastSection(True)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 72)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(1, 210)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(2, 110)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(3, 130)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self._on_item_changed)
        root.addWidget(self.table, 1)

        action_row = QHBoxLayout()
        self.btn_import = QPushButton("Import .pwext.json or .code-snippets…", self)
        self.btn_import.setObjectName("primaryButton")
        self.btn_import.clicked.connect(self._import_extension)
        action_row.addWidget(self.btn_import)

        self.btn_remove = QPushButton("Remove Selected User Pack", self)
        self.btn_remove.clicked.connect(self._remove_selected)
        action_row.addWidget(self.btn_remove)
        action_row.addStretch(1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.accept)
        btns.accepted.connect(self.accept)
        action_row.addWidget(btns)
        root.addLayout(action_row)

        self._refresh_rows()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        from ui.studio_art import apply_windows_titlebar_theme, is_dark_colors

        apply_windows_titlebar_theme(self, is_dark_colors(chrome.current_colors()))

    def _refresh_rows(self) -> None:
        self._updating = True
        try:
            rows = self._service.items()
            self.table.setRowCount(len(rows))
            for r_idx, item in enumerate(rows):
                chk = QTableWidgetItem("")
                chk.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                chk.setCheckState(
                    Qt.CheckState.Checked if item.enabled else Qt.CheckState.Unchecked
                )
                chk.setData(Qt.ItemDataRole.UserRole, item.id)
                self.table.setItem(r_idx, 0, chk)

                tag = "Built-in" if item.builtin else "User"
                name_it = QTableWidgetItem(f"{item.name} ({item.version})")
                name_it.setToolTip(name_it.text())
                name_it.setData(Qt.ItemDataRole.UserRole, item.id)
                name_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(r_idx, 1, name_it)

                kind_it = QTableWidgetItem(f"{tag} · {item.kind}")
                kind_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(r_idx, 2, kind_it)

                parts: list[str] = []
                if item.languages:
                    parts.append(", ".join(item.languages))
                if item.snippet_count:
                    parts.append(f"{item.snippet_count} snippet(s)")
                if item.rule_count:
                    parts.append(f"{item.rule_count} hint(s)")
                if item.runner_count:
                    parts.append(f"{item.runner_count} runner")
                contrib_it = QTableWidgetItem(", ".join(parts) or "—")
                contrib_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(r_idx, 3, contrib_it)

                desc = item.description + (f" [Fault: {item.fault}]" if item.fault else "")
                desc_it = QTableWidgetItem(desc)
                desc_it.setToolTip(desc)
                desc_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(r_idx, 4, desc_it)
        finally:
            self._updating = False

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating or item.column() != 0:
            return
        ext_id = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(ext_id, str):
            enabled = item.checkState() == Qt.CheckState.Checked
            self._service.set_enabled(ext_id, enabled)
            self._on_changed()

    def _import_extension(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Import Classroom Extension or VS Code Snippets",
            "",
            "Extensions & Snippets (*.pwext.json *.code-snippets *.vsix);;All Files (*.*)",
        )
        if not chosen:
            return
        try:
            self._service.import_file(Path(chosen))
            self._refresh_rows()
            self._on_changed()
        except AppError as exc:
            QMessageBox.warning(self, "Cannot Import Extension", exc.info.safe_message)

    def _remove_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        it = self.table.item(row, 0)
        if it is None:
            return
        ext_id = it.data(Qt.ItemDataRole.UserRole)
        if not isinstance(ext_id, str):
            return
        try:
            self._service.remove_user_extension(ext_id)
            self._refresh_rows()
            self._on_changed()
        except AppError as exc:
            QMessageBox.information(self, "Extension", exc.info.safe_message)
