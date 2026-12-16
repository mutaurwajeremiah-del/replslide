"""Floating VS Code-style Find/Replace overlay for CodeEditor and NotesView (Slice I, spec 2.13)."""
from __future__ import annotations

import re
from typing import Optional

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui import chrome


class FindOverlay(QFrame):
    """Floating top-right Find/Replace overlay with k-of-n count, Aa/Word/Regex, and Esc close."""

    closed = Signal()

    def __init__(self, target_editor: QPlainTextEdit, host_widget: Optional[QWidget] = None) -> None:
        parent = host_widget or target_editor
        super().__init__(parent)
        self.setObjectName("studioPopover")
        self.setAccessibleName("Find and replace overlay")
        self._ed = target_editor
        self._host = parent
        self._host.installEventFilter(self)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)

        row1 = QHBoxLayout()
        row1.setSpacing(4)
        self.btn_toggle_replace = chrome.tool_button(self, icon="chevron-down", tip="Toggle Replace", size=12)
        self.btn_toggle_replace.setCheckable(True)
        self.btn_toggle_replace.toggled.connect(self._set_replace_visible)
        row1.addWidget(self.btn_toggle_replace)

        self.ed_find = QLineEdit(self)
        self.ed_find.setPlaceholderText("Find")
        self.ed_find.setAccessibleName("Find text")
        self.ed_find.setFixedWidth(180)
        self.ed_find.textChanged.connect(self.refresh_count)
        self.ed_find.returnPressed.connect(lambda: self.step(backwards=False))
        row1.addWidget(self.ed_find)

        self.lbl_count = QLabel("0 of 0", self)
        self.lbl_count.setObjectName("captionLabel")
        row1.addWidget(self.lbl_count)

        self.chk_case = QCheckBox("Aa", self)
        self.chk_case.setToolTip("Match case")
        self.chk_case.toggled.connect(self.refresh_count)
        row1.addWidget(self.chk_case)

        self.chk_word = QCheckBox("W", self)
        self.chk_word.setToolTip("Whole word")
        self.chk_word.toggled.connect(self.refresh_count)
        row1.addWidget(self.chk_word)

        self.chk_regex = QCheckBox(".*", self)
        self.chk_regex.setToolTip("Regular expression")
        self.chk_regex.toggled.connect(self.refresh_count)
        row1.addWidget(self.chk_regex)

        self.btn_prev = chrome.tool_button(self, icon="chevron-up", tip="Previous match", size=12)
        self.btn_prev.clicked.connect(lambda: self.step(backwards=True))
        self.btn_next = chrome.tool_button(self, icon="chevron-down", tip="Next match", size=12)
        self.btn_next.clicked.connect(lambda: self.step(backwards=False))
        self.btn_close = chrome.tool_button(self, icon="x", tip="Close (Esc)", size=12)
        self.btn_close.clicked.connect(self.close_overlay)
        for b in (self.btn_prev, self.btn_next, self.btn_close):
            row1.addWidget(b)
        lay.addLayout(row1)

        self.replace_row = QWidget(self)
        row2 = QHBoxLayout(self.replace_row)
        row2.setContentsMargins(20, 0, 0, 0)
        row2.setSpacing(4)
        self.ed_replace = QLineEdit(self.replace_row)
        self.ed_replace.setPlaceholderText("Replace")
        self.ed_replace.setAccessibleName("Replace text")
        self.ed_replace.setFixedWidth(180)
        self.btn_replace_one = QPushButton("Replace", self.replace_row)
        self.btn_replace_one.clicked.connect(self.replace_current)
        self.btn_replace_all = QPushButton("Replace All", self.replace_row)
        self.btn_replace_all.clicked.connect(self.replace_all)
        row2.addWidget(self.ed_replace)
        row2.addWidget(self.btn_replace_one)
        row2.addWidget(self.btn_replace_all)
        self.replace_row.hide()
        lay.addWidget(self.replace_row)
        self.hide()

    def _set_replace_visible(self, on: bool) -> None:
        self.replace_row.setVisible(bool(on))
        self.adjustSize()
        self.reposition()

    def open_find(self, *, replace: bool = False) -> None:
        self.btn_toggle_replace.setChecked(replace)
        self.replace_row.setVisible(replace)
        cur_sel = self._ed.textCursor().selectedText()
        if cur_sel and "\u2029" not in cur_sel:
            self.ed_find.setText(cur_sel)
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()
        self.ed_find.setFocus()
        self.ed_find.selectAll()
        self.refresh_count()

    def close_overlay(self) -> None:
        self.hide()
        self._ed.setFocus()
        self.closed.emit()

    def reposition(self) -> None:
        self.adjustSize()
        x = max(8, self._host.width() - self.width() - 16)
        self.move(x, 8)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if obj is self._host and event.type() == QEvent.Type.Resize and self.isVisible():
            self.reposition()
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.close_overlay()
            event.accept()
            return
        super().keyPressEvent(event)

    def _flags(self, *, backwards: bool = False) -> QTextDocument.FindFlags:
        f = QTextDocument.FindFlag(0)
        if self.chk_case.isChecked():
            f |= QTextDocument.FindFlag.FindCaseSensitively
        if self.chk_word.isChecked():
            f |= QTextDocument.FindFlag.FindWholeWords
        if backwards:
            f |= QTextDocument.FindFlag.FindBackward
        return f

    def _regex_spans(self, needle: str) -> list[tuple[int, int]]:
        if not needle:
            return []
        flags = 0 if self.chk_case.isChecked() else re.IGNORECASE
        pat_text = needle if self.chk_regex.isChecked() else re.escape(needle)
        if self.chk_word.isChecked() and not self.chk_regex.isChecked():
            pat_text = rf"\b{pat_text}\b"
        try:
            rx = re.compile(pat_text, flags)
        except re.error:
            return []
        return [(m.start(), m.end()) for m in rx.finditer(self._ed.toPlainText()) if m.end() > m.start()]

    def refresh_count(self) -> None:
        needle = self.ed_find.text()
        if not needle:
            self.lbl_count.setText("0 of 0")
            return
        spans = self._regex_spans(needle)
        total = len(spans)
        if total == 0:
            self.lbl_count.setText("0 of 0")
            return
        cur = self._ed.textCursor()
        sel = (cur.selectionStart(), cur.selectionEnd())
        idx = next((i + 1 for i, sp in enumerate(spans) if sp == sel), 0)
        self.lbl_count.setText(f"{idx} of {total}" if idx else f"0 of {total}")

    def step(self, *, backwards: bool = False) -> bool:
        needle = self.ed_find.text()
        if not needle:
            return False
        if self.chk_regex.isChecked():
            spans = self._regex_spans(needle)
            if not spans:
                self.refresh_count()
                return False
            pos = self._ed.textCursor().position()
            if backwards:
                cand = [sp for sp in spans if sp[1] <= self._ed.textCursor().selectionStart()]
                target = cand[-1] if cand else spans[-1]
            else:
                cand = [sp for sp in spans if sp[0] >= pos]
                target = cand[0] if cand else spans[0]
            c = QTextCursor(self._ed.document())
            c.setPosition(target[0])
            c.setPosition(target[1], QTextCursor.MoveMode.KeepAnchor)
            self._ed.setTextCursor(c)
            self._ed.centerCursor()
            self.refresh_count()
            return True
        if hasattr(self._ed, "find_next"):
            ok = self._ed.find_next(
                needle,
                case_sensitive=self.chk_case.isChecked(),
                whole_word=self.chk_word.isChecked(),
                backwards=backwards,
            )
            self.refresh_count()
            return ok
        found = self._ed.find(needle, self._flags(backwards=backwards))
        self.refresh_count()
        return found

    def replace_current(self) -> bool:
        needle = self.ed_find.text()
        if not needle or self._ed.isReadOnly():
            return False
        cur = self._ed.textCursor()
        if not cur.hasSelection():
            return self.step(backwards=False)
        cur.insertText(self.ed_replace.text())
        self.step(backwards=False)
        return True

    def replace_all(self) -> int:
        needle = self.ed_find.text()
        if not needle or self._ed.isReadOnly():
            return 0
        if not self.chk_regex.isChecked() and hasattr(self._ed, "replace_all"):
            cnt = self._ed.replace_all(
                needle,
                self.ed_replace.text(),
                case_sensitive=self.chk_case.isChecked(),
                whole_word=self.chk_word.isChecked(),
            )
            self.refresh_count()
            return cnt
        spans = self._regex_spans(needle)
        if not spans:
            return 0
        group = QTextCursor(self._ed.document())
        group.beginEditBlock()
        for start, end in reversed(spans):
            group.setPosition(start)
            group.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            group.insertText(self.ed_replace.text())
        group.endEditBlock()
        self.refresh_count()
        return len(spans)
