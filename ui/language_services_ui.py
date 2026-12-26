"""Optional language services UI (P3-28): status dialog and the separate completion list.

Language-server completions never appear in the ghost-text suggestion (which only ever comes
from lecturer-attached reference files). They are a separate popup, off by default, titled
with the server's name.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPoint
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QLabel, QMenu, QWidget

from ui import chrome
from ui.widgets.card_rows import CardRow, RowCard
from ui.widgets.controls import Switch
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.scroll_card import ScrollCard

_LANG = {"c": "C", "cpp": "C++", "python": "Python"}
_STATE = {  # what a server is doing: (chip, chip colour, line under its name)
    "not installed": ("Optional", "chip", "Not found on this PC"),
    "off": ("Installed", "chipSuccess", ""),
    "idle": ("Installed", "chipSuccess", "starts when you edit a file"),
    "starting": ("Starting", "chipAccent", ""),
    "running": ("Running", "chipSuccess", ""),
    "failed": ("Stopped", "chipWarning", ""),
}


class LanguageServicesDialog(DialogShell):
    def __init__(self, controller, parent: Optional[QWidget] = None) -> None:
        super().__init__("Language services", "Extra checks from tools already on this PC. Nothing is downloaded.", parent=parent)
        self.c = controller
        self.resize(540, 450)
        switches = RowCard(self)
        self.chk_enabled = self._switch(switches, "Use installed language tools",
                                        "Their findings appear in Problems", "lsp.enabled")
        self.chk_enabled.toggled.connect(lambda _on: self.refresh())
        self.chk_completions = self._switch(switches, "Suggest completions from them",
                                            "Shown in a separate list", "lsp.completions")
        self.body.addWidget(switches)
        head = QLabel("Found on this PC", self)
        head.setObjectName("groupHeading")
        self.body.addWidget(head)
        self.cards = ScrollCard("Language tools on this PC", self)
        self.body.addWidget(self.cards, 1)
        btn_rescan = self.add_button("Look again", "ghostButton")
        btn_rescan.clicked.connect(lambda: (controller.language_services.rediscover(), self.refresh()))
        self.buttons.addStretch(1)
        self.add_button("Close").clicked.connect(self.reject)
        self.refresh()

    def _switch(self, card: RowCard, name: str, line: str, key: str) -> Switch:
        row = CardRow("", name, line, card)
        sw = Switch(row)
        sw.setAccessibleName(name)
        sw.setChecked(bool(self.c.settings.get(key)))
        sw.toggled.connect(lambda on: self.c.settings.set(key, bool(on)))
        row.row.addWidget(sw)
        card.add_row(row)
        return sw

    def refresh(self) -> None:
        self.cards.clear()
        found: list = []
        for st in self.c.language_services.status():
            name = _LANG.get(st.language, st.language)
            if found and (st.server, st.state, st.detail) == (found[-1][1].server, found[-1][1].state, found[-1][1].detail) and st.language == "cpp":
                found[-1] = (f"{found[-1][0]} and {name}", st)  # one tool looks after both
            else:
                found.append((name, st))
        for name, st in found:
            word, look, more = _STATE.get(st.state, (st.state, "chip", ""))
            line = ", ".join(p for p in (st.server, more, st.detail) if p)
            row = CardRow("file-code", name, line, self.cards.card)
            row.row.addWidget(chrome.chip(row, word, look))
            self.cards.add_row(row)
        self.cards.card.layout().addStretch(1)


def word_before_cursor(cursor: QTextCursor) -> str:
    block = cursor.block().text()[: cursor.positionInBlock()]
    i = len(block)
    while i > 0 and (block[i - 1].isalnum() or block[i - 1] == "_"):
        i -= 1
    return block[i:]


def show_completions(window, *, exec_menu: bool = True) -> Optional[QMenu]:
    """Popup with the server's completions at the caret; picking one replaces the word typed so far."""
    c = window.controller
    key = c.tabs.active
    editor = window.workbench.editor
    if not key or not c.settings.get("lsp.completions"):
        window.toast.show_toast("Switch on \u201cSuggest completions from them\u201d in Tools, Language services first.")
        return None
    if editor.isReadOnly():
        window.toast.show_toast("This file is read-only, so there is nothing to complete.")
        return None
    cur = editor.textCursor()
    labels = c.language_server_completions(key, cur.blockNumber(), cur.positionInBlock())
    prefix = word_before_cursor(cur)
    if prefix:
        labels = [l for l in labels if l.lower().startswith(prefix.lower())] or labels
    if not labels:
        window.toast.show_toast("The language server has no completions here (or is not running).")
        return None
    menu = QMenu(editor)
    title = menu.addAction("From the language server (not your reference files)")
    title.setEnabled(False)
    menu.addSeparator()
    for label in labels[:25]:
        menu.addAction(label, lambda l=label: _insert(editor, prefix, l))
    if exec_menu:
        pos = editor.viewport().mapToGlobal(editor.cursorRect().bottomLeft() + QPoint(0, 2))
        menu.exec(pos)
    return menu


def _insert(editor, prefix: str, label: str) -> None:
    cur = editor.textCursor()
    for _ in range(len(prefix)):
        cur.deletePreviousChar()
    cur.insertText(label)
    editor.setTextCursor(cur)
