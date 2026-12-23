"""Optional language services UI (P3-28): status dialog and the separate completion list.

Language-server completions never appear in the ghost-text suggestion (which only ever comes
from lecturer-attached reference files). They are a separate popup, off by default, titled
with the server's name.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPoint
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QMenu,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui import chrome

_LANG = {"c": "C", "cpp": "C++", "python": "Python"}
_STATE = {
    "not installed": "Not installed (optional)",
    "off": "Installed, turned off",
    "idle": "Ready: starts when you edit a file",
    "starting": "Starting…",
    "running": "Running",
    "failed": "Stopped",
}


class LanguageServicesDialog(QDialog):
    def __init__(self, controller, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.c = controller
        self.setWindowTitle("Language Services")
        self.resize(560, 360)
        lay = QVBoxLayout(self)
        intro = QLabel(
            "Optional extra diagnostics from language servers already installed on this PC "
            "(clangd for C/C++, pyright or pylsp for Python). Nothing is downloaded or bundled. "
            "Their findings appear in Problems labelled with the server's name.", self)
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.chk_enabled = QCheckBox("Use installed language servers", self)
        self.chk_enabled.setChecked(bool(controller.settings.get("lsp.enabled")))
        self.chk_enabled.toggled.connect(lambda on: (controller.settings.set("lsp.enabled", bool(on)), self.refresh()))
        lay.addWidget(self.chk_enabled)
        self.chk_completions = QCheckBox("Offer their completions in a separate list (Code → Complete)", self)
        self.chk_completions.setChecked(bool(controller.settings.get("lsp.completions")))
        self.chk_completions.toggled.connect(lambda on: controller.settings.set("lsp.completions", bool(on)))
        lay.addWidget(self.chk_completions)
        self.tree = QTreeWidget(self)
        self.tree.setHeaderLabels(["Language", "Server", "Status"])
        self.tree.setRootIsDecorated(False)
        chrome.narrow_columns(self.tree)
        lay.addWidget(self.tree, 1)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btn_rescan = btns.addButton("Look Again", QDialogButtonBox.ButtonRole.ActionRole)
        btn_rescan.setAutoDefault(False)
        btn_rescan.clicked.connect(lambda: (controller.language_services.rediscover(), self.refresh()))
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        self.refresh()

    def refresh(self) -> None:
        self.tree.clear()
        for st in self.c.language_services.status():
            text = _STATE.get(st.state, st.state) + (f": {st.detail}" if st.detail else "")
            QTreeWidgetItem(self.tree, [_LANG.get(st.language, st.language), st.server or "—", text])
        for i in range(3):
            self.tree.resizeColumnToContents(i)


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
        window.toast.show_toast("Turn on language-server completions in Tools → Language Services… first.")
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
