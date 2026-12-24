"""Notes contextual ribbon controls (spec 2.5): Markdown-aware writing tools.

Each button rewrites the Markdown source through ``application.notes_markdown`` and applies only
the changed span with a QTextCursor, so one click is one undo step and the file stays plain
Markdown. Text size zooms the editor and preview only; it never writes formatting to the file.
"""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QButtonGroup, QComboBox, QGridLayout, QPlainTextEdit, QToolButton, QWidget

from application import notes_markdown as md
from ui import chrome


def apply_edit(editor: QPlainTextEdit, edit: md.Edit) -> None:
    """Replace only the span that changed, as one undoable step, then select the result."""
    old = editor.toPlainText()
    new = edit.text
    if old != new:
        a = 0
        limit = min(len(old), len(new))
        while a < limit and old[a] == new[a]:
            a += 1
        b = 0
        while b < limit - a and old[len(old) - 1 - b] == new[len(new) - 1 - b]:
            b += 1
        cur = editor.textCursor()
        cur.beginEditBlock()
        cur.setPosition(a)
        cur.setPosition(len(old) - b, QTextCursor.MoveMode.KeepAnchor)
        cur.insertText(new[a : len(new) - b])
        cur.endEditBlock()
    cur = editor.textCursor()
    cur.setPosition(max(0, min(edit.start, len(new))))
    cur.setPosition(max(0, min(edit.end, len(new))), QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cur)
    editor.setFocus()


# On the Notes page and in the toolbar alike.
NOTES_MODES = (("Write", "edit"), ("Preview", "preview"), ("Both", "split"))


class NotesRibbonControls(QWidget):
    """Style · Format · Paragraph · Insert · View controls for the Notes editor."""

    def __init__(
        self,
        notes_view,
        *,
        link_to_slide: Callable[[], None],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("notesRibbonGroup")
        self.notes_view = notes_view
        self._zoom = 0
        self._base_px: Optional[int] = None
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(2)
        grid.setVerticalSpacing(2)

        self.heading_combo = QComboBox(self)
        self.heading_combo.setObjectName("ribbonCombo")
        self.heading_combo.setAccessibleName("Heading style")
        self.heading_combo.setToolTip("Style: Normal text or a heading")
        self.heading_combo.setFixedHeight(24)
        for label, level in (("Normal", 0), ("Heading 1", 1), ("Heading 2", 2), ("Heading 3", 3)):
            self.heading_combo.addItem(label, level)
        self.heading_combo.activated.connect(lambda _i: self._apply(lambda t, s, e: md.set_heading(t, s, e, int(self.heading_combo.currentData()))))
        grid.addWidget(self.heading_combo, 0, 0, 1, 3)
        notes_view.editor.cursorPositionChanged.connect(self._sync_heading)

        self.buttons: dict[str, QToolButton] = {}

        def add(key: str, tip: str, icon: str, row: int, col: int, fn, text: str = "") -> QToolButton:
            b = QToolButton(self)
            b.setObjectName("ribbonButton")
            b.setAutoRaise(True)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.setMinimumSize(24, 24)
            b.setFixedHeight(24)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            if icon:
                chrome.bind_icon(b, icon, role="muted", size=16)
            if text:
                b.setText(text)
            b.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextBesideIcon if (text and icon) else
                (Qt.ToolButtonStyle.ToolButtonTextOnly if text else Qt.ToolButtonStyle.ToolButtonIconOnly)
            )
            chrome.refresh_icon(b)
            b.clicked.connect(fn)
            grid.addWidget(b, row, col)
            self.buttons[key] = b
            return b

        # Format (row 1, under the style box)
        add("bold", "Bold (**text**)", "bold", 1, 0, lambda: self._apply(lambda t, s, e: md.toggle_inline(t, s, e, "**")))
        add("italic", "Italic (*text*)", "italic", 1, 1, lambda: self._apply(lambda t, s, e: md.toggle_inline(t, s, e, "*")))
        add("strike", "Strikethrough (~~text~~)", "strikethrough", 1, 2, lambda: self._apply(lambda t, s, e: md.toggle_inline(t, s, e, "~~")))
        add("code", "Inline code (`code`)", "code", 1, 3, lambda: self._apply(lambda t, s, e: md.toggle_inline(t, s, e, "`", "code")))
        # Paragraph
        add("bullets", "Bulleted list", "list", 0, 4, lambda: self._apply(md.bullet_list))
        add("numbered", "Numbered list", "list-ordered", 0, 5, lambda: self._apply(md.numbered_list))
        add("checklist", "Checklist", "list-checks", 0, 6, lambda: self._apply(md.checklist))
        add("quote", "Quote", "quote", 1, 4, lambda: self._apply(md.quote))
        add("code_block", "Code block", "file-code", 1, 5, lambda: self._apply(md.code_block))
        # Insert
        add("link", "Insert link", "link", 0, 7, lambda: self._apply(md.insert_link))
        add("table", "Insert table", "table", 1, 6, lambda: self._apply(md.insert_table))
        add("link_slide", "Link these notes to the slide showing now", "presentation", 1, 7, link_to_slide)
        # View: Write / Preview / Both and text size (zoom only)
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self.mode_buttons: dict[str, QToolButton] = {}
        mode_btns = []
        from PySide6.QtWidgets import QSizePolicy

        for label, mode in NOTES_MODES:
            b = QToolButton(self)
            b.setText(label)
            b.setCheckable(True)
            b.setChecked(mode == "split")
            b.setMinimumSize(max(42, b.fontMetrics().horizontalAdvance(label) + 16), 24)
            b.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            b.setAccessibleName(f"Notes {label} view")
            b.clicked.connect(lambda _c=False, m=mode: self.notes_view.set_mode(m))
            self._mode_group.addButton(b)
            self.mode_buttons[mode] = b
            mode_btns.append(b)
        seg = chrome.segmented(self, mode_btns)
        seg.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        grid.addWidget(seg, 0, 8, 1, 3)
        add("size_down", "Smaller text (view only)", "", 1, 8, lambda: self.zoom(-1), text="A−")
        add("size_up", "Larger text (view only)", "", 1, 9, lambda: self.zoom(1), text="A+")
        add("size_reset", "Reset text size", "rotate-ccw", 1, 10, lambda: self.zoom(-self._zoom))

    # -- actions ---------------------------------------------------------------------------

    def _apply(self, op) -> None:
        ed = self.notes_view.editor
        cur = ed.textCursor()
        s, e = sorted((cur.anchor(), cur.position()))
        apply_edit(ed, op(ed.toPlainText(), s, e))

    def _sync_heading(self) -> None:
        ed = self.notes_view.editor
        level = md.heading_level_at(ed.toPlainText(), ed.textCursor().position())
        idx = self.heading_combo.findData(level)
        if idx >= 0 and idx != self.heading_combo.currentIndex():
            self.heading_combo.blockSignals(True)
            self.heading_combo.setCurrentIndex(idx)
            self.heading_combo.blockSignals(False)

    def zoom(self, steps: int) -> None:
        """Change editor and preview text size; nothing is written to the Markdown file.

        The theme sizes text in pixels, which QPlainTextEdit.zoomIn ignores, so each step is
        2 px set as a widget-level font-size that wins over the app style sheet.
        """
        steps = max(-3 - self._zoom, min(8 - self._zoom, int(steps)))
        if not steps and self._zoom:
            return
        if self._base_px is None:
            px = self.notes_view.editor.font().pixelSize()
            self._base_px = px if px > 0 else 13
        self._zoom += steps
        size = self._base_px + 2 * self._zoom
        sheet = f"font-size: {size}px;"  # clearing a widget sheet doesn't restore the font
        for w in (self.notes_view.editor, self.notes_view.preview):
            w.setStyleSheet(sheet)

    @property
    def zoom_steps(self) -> int:
        return self._zoom

    def sync_mode(self, mode: str) -> None:
        b = self.mode_buttons.get(mode)
        if b is not None and not b.isChecked():
            b.setChecked(True)
