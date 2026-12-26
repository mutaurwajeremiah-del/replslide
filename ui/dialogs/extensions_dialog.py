"""Extensions (v2.9.1): classroom packs and VS Code snippet files, each with a switch."""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PySide6.QtWidgets import QFileDialog, QMessageBox, QToolButton, QWidget

from application.extension_service import ExtensionItemView, ExtensionService
from contracts.errors import AppError
from ui import chrome
from ui.widgets.card_rows import CardRow
from ui.widgets.controls import Switch
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.scroll_card import ScrollCard


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def contents(item: ExtensionItemView) -> str:
    """What a pack adds, in words."""
    parts = [", ".join(item.languages)] if item.languages else []
    if item.snippet_count:
        parts.append(_count(item.snippet_count, "snippet", "snippets"))
    if item.rule_count:
        parts.append(_count(item.rule_count, "hint", "hints"))
    if item.runner_count:
        parts.append("runs its files")
    return ", ".join(parts)


class _PackRow(CardRow):
    def __init__(self, item: ExtensionItemView, parent: QWidget) -> None:
        line = f"This pack has a problem: {item.fault}" if item.fault else item.description or contents(item)
        icon = "alert-triangle" if item.fault else "puzzle"
        super().__init__(icon, item.name, line, parent, tone="warning" if item.fault else "", wrap=True)
        kind = "Comes with ReplSlide" if item.builtin else "Added by you"
        self.setToolTip(chrome.plain_tip("\n".join(p for p in (f"{kind}, version {item.version}", contents(item)) if p)))
        self.btn_remove: Optional[QToolButton] = None
        if not item.builtin:
            self.btn_remove = QToolButton(self)
            self.btn_remove.setObjectName("iconButton")
            self.btn_remove.setToolTip("Remove this pack")
            self.btn_remove.setAccessibleName(f"Remove {item.name}")
            chrome.bind_icon(self.btn_remove, "trash", role="muted", size=15)
            self.row.addWidget(self.btn_remove)
        self.switch = Switch(self)
        self.switch.setChecked(item.enabled)
        self.switch.setAccessibleName(f"Use {item.name}")
        self.row.addWidget(self.switch)


class ExtensionsDialog(DialogShell):
    """Built-in packs, the teacher's own packs (.pwext.json) and VS Code snippet files (.code-snippets)."""

    def __init__(
        self,
        service: ExtensionService,
        *,
        on_extensions_changed: Callable[[], None] = lambda: None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__("Extensions", "Classroom packs and VS Code snippet files. "
                         "Full VS Code extensions aren't supported.", parent=parent)
        self.setModal(True)
        self.resize(640, 390)
        self._service = service
        self._on_changed = on_extensions_changed
        self.confirm: Callable[[str, str], bool] = self._confirm_box  # tests answer it themselves
        self.rows: dict[str, _PackRow] = {}
        self.card = ScrollCard("Extensions on this PC", self)
        self.body.addWidget(self.card, 1)
        self.btn_import = self.add_button("Import a pack", "")
        self.btn_import.clicked.connect(self._import_extension)
        self.buttons.addStretch(1)
        self.add_button("Close", "ghostButton").clicked.connect(self.accept)
        self._refresh_rows()

    def _refresh_rows(self) -> None:
        self.card.clear()
        self.rows = {}
        for item in self._service.items():
            row = _PackRow(item, self.card.card)
            row.switch.toggled.connect(lambda on, i=item.id: self._switch(i, on))
            if row.btn_remove is not None:
                row.btn_remove.clicked.connect(lambda _c=False, i=item: self._remove(i))
            self.rows[item.id] = row
            self.card.add_row(row)
        self.card.card.layout().addStretch(1)

    def _switch(self, ext_id: str, on: bool) -> None:
        self._service.set_enabled(ext_id, on)
        self._on_changed()

    def _import_extension(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Import a pack", "", "Packs and snippets (*.pwext.json *.code-snippets *.vsix);;All files (*.*)")
        if not chosen:
            return
        try:
            self._service.import_file(Path(chosen))
        except AppError as exc:
            QMessageBox.warning(self, "This pack can't be used", exc.info.safe_message)
            return
        self._refresh_rows()
        self._on_changed()

    def _confirm_box(self, title: str, text: str) -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, title, text, QMessageBox.StandardButton.Cancel, self)
        remove = box.addButton("Remove", QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is remove

    def _remove(self, item: ExtensionItemView) -> None:
        if not self.confirm("Remove this pack?", f"{item.name} is deleted from ReplSlide. You can import its file again."):
            return
        try:
            self._service.remove_user_extension(item.id)
        except AppError as exc:
            QMessageBox.information(self, "Extensions", exc.info.safe_message)
            return
        self._refresh_rows()
        self._on_changed()
