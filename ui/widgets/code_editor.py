from __future__ import annotations

import dataclasses

from typing import Callable, Mapping, Optional

from PySide6.QtCore import QPointF, QRect, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontDatabase,
    QInputMethodEvent,
    QKeyEvent,
    QPalette,
    QPainter,
    QPen,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextOption,
    QWheelEvent,
)
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit

from application.suggestion_machine import (
    EditorSnapshot,
    SuggestionMachine,
    TabKind,
)
from domain.language_profile import LanguageProfile
from domain.text_edit_rules import (
    auto_indent,
    find_matching_bracket,
    indent_lines,
    should_auto_close,
    should_overtype,
    split_brace_indent,
    tab_insertion,
    toggle_comment as toggle_comment_lines,
)
from ui.widgets.ghost_text import GhostText, ProvenanceChip
from ui.widgets.highlighter import RuleHighlighter
from ui.widgets.line_number_area import LineNumberArea


class CodeEditor(QPlainTextEdit):
    """Behaviour-focused code editor for C and Python language profiles."""

    revision_changed = Signal(int)
    caret_moved = Signal(int, int)
    font_size_changed = Signal(int)
    reference_requested = Signal(str, int)
    read_only_edit_attempted = Signal()
    tab_moves_focus_changed = Signal(bool)

    def __init__(
        self,
        profile: LanguageProfile,
        machine: Optional[SuggestionMachine] = None,
        parent=None,
    ) -> None:
        """Create the editor, gutter, syntax highlighter, and suggestion overlays."""
        super().__init__(parent)
        self._profile = profile
        self._machine = machine
        self._has_references: Callable[[], bool] = lambda: False
        self._reference_set_version: Callable[[], int] = lambda: 0
        self._colors: dict[str, str] = {}
        self._reference_mode = False
        self._large_file_mode = False
        self._tab_moves_focus = False
        self._ime_preedit = False
        self._font_size = 16
        self._cached_revision = -1
        self._cached_text = ""
        self._suggestion = None
        self._indent_guides_enabled = True
        self._base_profile = profile
        self._opt_tab_width: Optional[int] = None
        self._opt_use_spaces: Optional[bool] = None
        self._opt_auto_close = True
        self._opt_line_numbers = True
        self._opt_current_line = True
        self._opt_indent_guides = True
        self._diagnostics: dict[int, str] = {}

        self.setObjectName("codeEditor")
        self.setAccessibleName("Code editor")
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setUndoRedoEnabled(True)
        fixed_font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        self.set_font_family(fixed_font.family())
        self.highlighter = RuleHighlighter(self.document(), profile, self._colors)
        self.ghost = GhostText()
        self.line_area = LineNumberArea(self)
        self.provenance_chip = ProvenanceChip(self.viewport())
        self.provenance_chip.open_requested.connect(self.reference_requested)

        self.document().contentsChanged.connect(self._on_contents_changed)
        self.cursorPositionChanged.connect(self._on_cursor_position_changed)
        self.selectionChanged.connect(self._notify_machine)
        self.blockCountChanged.connect(self._update_line_number_area_width)
        self.updateRequest.connect(self._update_line_number_area)
        self._update_line_number_area_width()
        self._update_extra_selections()

    def _color(self, key: str, fallback_role: QPalette.ColorRole = QPalette.ColorRole.Text) -> QColor:
        value = self._colors.get(key)
        if value:
            color = QColor(value)
            if color.isValid():
                return color
        return self.palette().color(fallback_role)

    def set_colors(self, colors: Mapping[str, str]) -> None:
        """Apply theme values to the editor, gutter, selections, and ghost text."""
        self._colors = dict(colors)
        self.highlighter.set_colors(self._colors)
        palette = self.palette()
        background_key = "surface-sunken" if self._reference_mode else "ed-bg"
        palette.setColor(QPalette.ColorRole.Base, self._color(background_key, QPalette.ColorRole.Base))
        palette.setColor(QPalette.ColorRole.Text, self._color("ed-text") if self._colors.get("ed-text") else self._color("text"))
        palette.setColor(QPalette.ColorRole.Highlight, self._color("ed-selection", QPalette.ColorRole.Highlight))
        palette.setBrush(QPalette.ColorRole.HighlightedText, QBrush())  # keep syntax colours inside selections
        self.setPalette(palette)
        self.line_area.update()
        self.viewport().update()
        self._update_extra_selections()

    def set_font_family(self, family: str) -> None:
        """Set the editor's monospace family and profile-sized tab stop."""
        font = QFont(self.font())
        font.setFamily(family)
        font.setPixelSize(self._font_size)
        self.setFont(font)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * self._profile.indent_width)
        if hasattr(self, "line_area"):
            self._update_line_number_area_width()

    def _effective_profile(self, base: LanguageProfile) -> LanguageProfile:
        changes: dict = {}
        if self._opt_tab_width is not None:
            changes["indent_width"] = max(1, min(8, int(self._opt_tab_width)))
        if self._opt_use_spaces is not None:
            changes["indent_with_spaces"] = bool(self._opt_use_spaces)
        if not self._opt_auto_close:
            changes["auto_close_pairs"] = {}
        return dataclasses.replace(base, **changes) if changes else base

    def set_editor_options(
        self,
        *,
        tab_width: Optional[int] = None,
        use_spaces: Optional[bool] = None,
        auto_close: bool = True,
        line_numbers: bool = True,
        current_line: bool = True,
        indent_guides: bool = True,
    ) -> None:
        """Apply the Editor settings (tab width, spaces, auto-close, gutter and guides)."""
        self._opt_tab_width = tab_width
        self._opt_use_spaces = use_spaces
        self._opt_auto_close = bool(auto_close)
        self._opt_line_numbers = bool(line_numbers)
        self._opt_current_line = bool(current_line)
        self._opt_indent_guides = bool(indent_guides)
        self.line_area.setVisible(self._opt_line_numbers)
        self.set_profile(self._base_profile)
        self._update_line_number_area_width()
        self.viewport().update()

    def set_profile(self, profile: LanguageProfile) -> None:
        """Change language rules and invalidate any completion tied to the old profile."""
        self._base_profile = profile
        profile = self._effective_profile(profile)
        self._profile = profile
        self.highlighter.set_profile(profile)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * profile.indent_width)
        self._notify_machine()
        self._update_extra_selections()

    def set_reference_mode(self, on: bool) -> None:
        """Make the reference buffer read-only and use the sunken editor surface."""
        self._reference_mode = bool(on)
        self.setReadOnly(self._reference_mode)
        palette = self.palette()
        background_key = "surface-sunken" if self._reference_mode else "ed-bg"
        palette.setColor(QPalette.ColorRole.Base, self._color(background_key, QPalette.ColorRole.Base))
        self.setPalette(palette)

    def set_machine(
        self,
        machine: Optional[SuggestionMachine],
        *,
        has_references: Callable[[], bool],
        reference_set_version: Callable[[], int],
    ) -> None:
        """Attach the suggestion machine and live reference-state providers."""
        self._machine = machine
        self._has_references = has_references
        self._reference_set_version = reference_set_version
        self._clear_suggestion()
        self._notify_machine()

    def apply_display_options(
        self,
        *,
        word_wrap: bool = False,
        render_whitespace: str = "none",
        font_ligatures: bool = False,
        line_height: int = 125,
        cursor_style: str = "line",
    ) -> None:
        """Apply VS Code-like display settings: wrap, whitespace visibility, ligatures & cursor style."""
        self.setLineWrapMode(
            QPlainTextEdit.LineWrapMode.WidgetWidth if word_wrap else QPlainTextEdit.LineWrapMode.NoWrap
        )
        opt = self.document().defaultTextOption()
        flags = opt.flags()
        if render_whitespace in ("all", "selection"):
            flags |= QTextOption.Flag.ShowTabsAndSpaces
        else:
            flags &= ~QTextOption.Flag.ShowTabsAndSpaces
        opt.setFlags(flags)
        self.document().setDefaultTextOption(opt)
        font = QFont(self.font())
        if font_ligatures:
            font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        else:
            font.setStyleStrategy(QFont.StyleStrategy.PreferDefault)
        self.setFont(font)
        self.setCursorWidth(9 if cursor_style == "block" else 2 if cursor_style == "line" else 1)
        self._line_height_pct = max(100, min(200, int(line_height or 125)))
        self.viewport().update()

    def set_gutter_markers(self, markers: dict[int, str]) -> None:
        """Replace 1-based diagnostic markers and refresh squiggly underlines."""
        self._diagnostics = dict(markers)
        self.line_area.set_markers(markers)
        self._update_extra_selections()

    def set_large_file_mode(self, on: bool) -> None:
        """Reduce syntax work and turn off bracket matching for large files."""
        self._large_file_mode = bool(on)
        self._indent_guides_enabled = not self._large_file_mode
        self.highlighter.set_reduced(self._large_file_mode)
        self._update_extra_selections()

    def zoom_to(self, px: int) -> None:
        """Set a clamped code font size without changing document contents."""
        size = max(10, min(40, int(px)))
        if size == self._font_size:
            return
        self._font_size = size
        font = QFont(self.font())
        font.setPixelSize(size)
        self.setFont(font)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * self._profile.indent_width)
        self.font_size_changed.emit(size)
        self._update_line_number_area_width()
        self._update_extra_selections()

    def zoom_in(self) -> None:
        """Increase code font size by one point."""
        self.zoom_to(self._font_size + 1)

    def zoom_out(self) -> None:
        """Decrease code font size by one point."""
        self.zoom_to(self._font_size - 1)

    def zoom_reset(self, default_px: int = 16) -> None:
        """Restore the requested default font size, clamped to the supported range."""
        self.zoom_to(default_px)

    def goto_line(self, line: int) -> None:
        """Move to and centre a 1-based line number."""
        target = self.document().findBlockByNumber(max(0, int(line) - 1))
        if not target.isValid():
            target = self.document().lastBlock()
        cursor = QTextCursor(target)
        self.setTextCursor(cursor)
        self.centerCursor()

    def set_tab_moves_focus(self, on: bool) -> None:
        """Switch whether Tab changes focus instead of editing text."""
        enabled = bool(on)
        if enabled == self._tab_moves_focus:
            return
        self._tab_moves_focus = enabled
        self.setTabChangesFocus(enabled)
        self.tab_moves_focus_changed.emit(enabled)

    @staticmethod
    def _find_flags(*, case_sensitive: bool, whole_word: bool, backwards: bool = False) -> QTextDocument.FindFlags:
        flags = QTextDocument.FindFlag(0)
        if case_sensitive:
            flags |= QTextDocument.FindFlag.FindCaseSensitively
        if whole_word:
            flags |= QTextDocument.FindFlag.FindWholeWords
        if backwards:
            flags |= QTextDocument.FindFlag.FindBackward
        return flags

    def find_all_count(self, needle: str, *, case_sensitive: bool = False, whole_word: bool = False) -> int:
        """Count non-overlapping QTextDocument matches without changing the selection."""
        if not needle:
            return 0
        flags = self._find_flags(case_sensitive=case_sensitive, whole_word=whole_word)
        cursor = QTextCursor(self.document())
        count = 0
        while True:
            cursor = self.document().find(needle, cursor, flags)
            if cursor.isNull():
                break
            count += 1
        return count

    def find_next(
        self,
        needle: str,
        *,
        case_sensitive: bool = False,
        whole_word: bool = False,
        backwards: bool = False,
    ) -> bool:
        """Select the next match and wrap once at the document boundary."""
        if not needle:
            return False
        current = self.textCursor()
        if backwards:
            start = current.selectionStart() if current.hasSelection() else current.position()
            search_cursor = QTextCursor(self.document())
            search_cursor.setPosition(start)
        else:
            start = current.selectionEnd() if current.hasSelection() else current.position()
            search_cursor = QTextCursor(self.document())
            search_cursor.setPosition(start)
        flags = self._find_flags(
            case_sensitive=case_sensitive,
            whole_word=whole_word,
            backwards=backwards,
        )
        found = self.document().find(needle, search_cursor, flags)
        if found.isNull():
            boundary = QTextCursor(self.document())
            boundary.setPosition(self.document().characterCount() - 1 if backwards else 0)
            found = self.document().find(needle, boundary, flags)
        if found.isNull():
            return False
        self.setTextCursor(found)
        self.centerCursor()
        return True

    def replace_all(
        self,
        needle: str,
        replacement: str,
        *,
        case_sensitive: bool = False,
        whole_word: bool = False,
    ) -> int:
        """Replace every match in one edit block so Undo restores the full text."""
        if not needle:
            return 0
        flags = self._find_flags(case_sensitive=case_sensitive, whole_word=whole_word)
        group = QTextCursor(self.document())
        group.beginEditBlock()
        count = 0
        search = QTextCursor(self.document())
        while True:
            found = self.document().find(needle, search, flags)
            if found.isNull():
                break
            found.insertText(replacement)
            search = QTextCursor(self.document())
            search.setPosition(found.position())
            count += 1
        group.endEditBlock()
        return count

    def line_number_area_width(self) -> int:
        """Return a digit-aware gutter width, with room for at least three digits."""
        if not getattr(self, "_opt_line_numbers", True):
            return 0
        digits = max(3, len(str(max(1, self.blockCount()))))
        advance = self.fontMetrics().horizontalAdvance("9")
        # VS Code keeps ~2 characters of breathing room between numbers and code.
        return 10 + advance * digits + advance * 2

    def line_number_area_paint(self, event) -> None:
        """Paint right-aligned line numbers and neutral diagnostic marker dots."""
        painter = QPainter(self.line_area)
        painter.fillRect(event.rect(), self._color("ed-gutter-bg", QPalette.ColorRole.Base))
        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        bottom = top + self.blockBoundingRect(block).height()
        width = self.line_area.width()
        metrics = self.fontMetrics()
        current_line = self.textCursor().blockNumber() + 1
        number_pen = self._color("ed-line-number") if self._colors.get("ed-line-number") else self._color("text-muted")
        active_pen = self._color("ed-line-number-active") if self._colors.get("ed-line-number-active") else self._color("text")
        painter.setFont(self.font())
        gap = metrics.horizontalAdvance("9") * 2
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                line = block_number + 1
                painter.setPen(active_pen if line == current_line else number_pen)
                painter.drawText(
                    QRect(0, int(top), width - gap, metrics.height()),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    str(line),
                )
                marker = self.line_area.markers.get(line)
                marker_key = {"error": "error", "warning": "warning", "difference": "text-muted"}.get(marker)
                if line in self.line_area.breakpoints:
                    diameter = max(6.0, metrics.height() * 0.45)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(self._color("error"))
                    center_y = top + metrics.height() / 2.0
                    painter.drawEllipse(QPointF(diameter * 0.75, center_y), diameter / 2.0, diameter / 2.0)
                elif marker_key is not None:
                    diameter = max(2.0, metrics.height() / 4.0)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(self._color(marker_key))
                    center_y = top + metrics.height() / 2.0
                    painter.drawEllipse(QPointF(diameter, center_y), diameter / 2.0, diameter / 2.0)
            block = block.next()
            top = bottom
            bottom = top + self.blockBoundingRect(block).height()
            block_number += 1
        painter.end()

    def line_at_gutter_y(self, y: float) -> int:
        """Map a vertical gutter pixel coordinate to a 1-based document line number."""
        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        while block.isValid():
            bottom = top + self.blockBoundingRect(block).height()
            if top <= y < bottom:
                return block_number + 1
            block = block.next()
            top = bottom
            block_number += 1
        return 0

    def toggle_comment(self) -> None:
        """Toggle comments for selected lines as one undoable edit."""
        cursor = self.textCursor()
        if cursor.hasSelection():
            start_pos = cursor.selectionStart()
            end_pos = cursor.selectionEnd()
        else:
            start_pos = cursor.block().position()
            end_pos = start_pos + len(cursor.block().text())
        first = self.document().findBlock(start_pos)
        last = self.document().findBlock(max(start_pos, end_pos - 1))
        blocks = []
        block = first
        while block.isValid():
            blocks.append(block)
            if block == last:
                break
            block = block.next()
        if not blocks:
            return
        original = [block.text() for block in blocks]
        changed = toggle_comment_lines(original, self._profile)
        region = QTextCursor(self.document())
        region.setPosition(first.position())
        region.setPosition(last.position() + len(last.text()), QTextCursor.MoveMode.KeepAnchor)
        region.beginEditBlock()
        region.insertText("\n".join(changed))
        region.endEditBlock()
        self.setTextCursor(region)

    def _snapshot(self, *, include_text: bool = False) -> EditorSnapshot:
        cursor = self.textCursor()
        return EditorSnapshot(
            revision=self.document().revision(),
            line=cursor.blockNumber(),
            col=cursor.positionInBlock(),
            language=self._profile.id,
            reference_set_version=self._reference_set_version(),
            has_selection=cursor.hasSelection(),
            ime_active=self._ime_preedit,
            read_only=self.isReadOnly(),
            has_references=self._has_references(),
            text=self._full_text() if include_text else "",
        )

    def _full_text(self) -> str:
        revision = self.document().revision()
        if revision != self._cached_revision:
            self._cached_text = self.toPlainText()
            self._cached_revision = revision
        return self._cached_text

    def _notify_machine(self) -> None:
        machine = self._machine
        if machine is None:
            return
        was_shown = machine.shown is not None
        machine.notify(self._snapshot())
        if was_shown and machine.shown is None:
            self._clear_suggestion()

    def setPlainText(self, text: str) -> None:  # noqa: N802 (Qt override)
        """Replace the whole buffer, then refresh the editor once on the finished document.

        QPlainTextEdit rebuilds its document inside setPlainText and announces contentsChanged
        while the old blocks are being torn down. Reading the text, the cursor or setting the
        current-line highlight at that moment corrupted memory and crashed the app on the next
        file load (live check 2026-12-10: Close Project, open it again, crash). So the change
        handler waits until the new document is complete."""
        self._replacing_text = True
        self.line_area.set_breakpoints(set())  # they belong to the old text; the owner sets the new ones
        try:
            super().setPlainText(text)
        finally:
            self._replacing_text = False
        self._on_contents_changed()
        self._on_cursor_position_changed()

    def _on_contents_changed(self) -> None:
        if getattr(self, "_replacing_text", False):
            return
        self._cached_revision = -1
        self.line_area.follow_text()
        self.revision_changed.emit(self.document().revision())
        self._notify_machine()
        self._update_extra_selections()

    def _on_cursor_position_changed(self) -> None:
        if getattr(self, "_replacing_text", False):
            return  # setPlainText refreshes once the new document is complete
        cursor = self.textCursor()
        self.caret_moved.emit(cursor.blockNumber() + 1, cursor.positionInBlock() + 1)
        self._notify_machine()
        self._update_extra_selections()
        self._position_provenance_chip()

    def _clear_suggestion(self) -> None:
        self._suggestion = None
        self.ghost.clear()
        self.provenance_chip.set_suggestion(None)
        self.viewport().update()

    def _show_suggestion(self, suggestion) -> None:
        self._suggestion = suggestion
        cursor = self.textCursor()
        text = suggestion.text
        if cursor.block().text()[cursor.positionInBlock() :]:
            text = text.splitlines()[0] if text.splitlines() else text
        self.ghost.set(text, cursor.blockNumber(), cursor.positionInBlock())
        self.provenance_chip.set_suggestion(suggestion)
        self._position_provenance_chip()
        self.viewport().update()

    def _position_provenance_chip(self) -> None:
        if not self.provenance_chip.isVisible():
            return
        caret = self.cursorRect()
        x = min(caret.right() + self.fontMetrics().horizontalAdvance(" "), self.viewport().width() - self.provenance_chip.sizeHint().width())
        y = max(0, min(caret.top(), self.viewport().height() - self.provenance_chip.sizeHint().height()))
        self.provenance_chip.move(x, y)

    def _insert_indent(self, dedent: bool = False) -> None:
        cursor = self.textCursor()
        if not cursor.hasSelection():
            if dedent:
                return
            cursor.insertText(tab_insertion(self._profile, cursor.positionInBlock()))
            self.setTextCursor(cursor)
            return
        selection_start = cursor.selectionStart()
        selection_end = cursor.selectionEnd()
        first = self.document().findBlock(selection_start)
        last = self.document().findBlock(max(selection_start, selection_end - 1))
        blocks = []
        block = first
        while block.isValid():
            blocks.append(block)
            if block == last:
                break
            block = block.next()
        new_lines = indent_lines([item.text() for item in blocks], self._profile, dedent=dedent)
        region = QTextCursor(self.document())
        region.setPosition(first.position())
        region.setPosition(last.position() + len(last.text()), QTextCursor.MoveMode.KeepAnchor)
        region.beginEditBlock()
        region.insertText("\n".join(new_lines))
        region.endEditBlock()
        self.setTextCursor(region)

    def trigger_or_accept_suggestion(self) -> bool:
        """Menu / command version of Tab: show a suggestion, or accept the one shown.

        Unlike the Tab key it never inserts indentation."""
        if self._machine is None or self.isReadOnly():
            return False
        outcome = self._machine.on_tab(self._snapshot(include_text=True))
        if outcome.kind == TabKind.SHOW_SUGGESTION and outcome.suggestion is not None:
            self._show_suggestion(outcome.suggestion)
            return True
        if outcome.kind == TabKind.ACCEPT_SUGGESTION and outcome.suggestion is not None:
            cursor = self.textCursor()
            cursor.beginEditBlock()
            cursor.insertText(outcome.suggestion.text)
            cursor.endEditBlock()
            self.setTextCursor(cursor)
            self._clear_suggestion()
            return True
        return False

    def _handle_tab(self, event: QKeyEvent) -> bool:
        if self._tab_moves_focus:
            return False
        cursor = self.textCursor()
        if self._machine is None:
            self._insert_indent(bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            return True
        outcome = self._machine.on_tab(self._snapshot(include_text=True))
        if outcome.kind == TabKind.IGNORE:
            return False
        if outcome.kind == TabKind.INDENT:
            self._insert_indent()
            return True
        if outcome.kind == TabKind.INDENT_SELECTION:
            self._insert_indent(bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier) or event.key() == Qt.Key.Key_Backtab)
            return True
        if outcome.kind == TabKind.SHOW_SUGGESTION:
            if outcome.suggestion is not None:
                self._show_suggestion(outcome.suggestion)
            return True
        if outcome.kind == TabKind.ACCEPT_SUGGESTION:
            if outcome.suggestion is not None:
                cursor.beginEditBlock()
                cursor.insertText(outcome.suggestion.text)
                cursor.endEditBlock()
                self.setTextCursor(cursor)
            self._clear_suggestion()
            return True
        return False

    def _handle_enter(self) -> bool:
        cursor = self.textCursor()
        if cursor.hasSelection():
            return False
        block_text = cursor.block().text()
        col = cursor.positionInBlock()
        before, after = block_text[:col], block_text[col:]
        split = split_brace_indent(self._profile, before, after)
        if split is not None:
            inner, closing = split
            cursor.insertText("\n" + inner + "\n" + closing)
            cursor.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.MoveAnchor, len(closing) + 1)
            self.setTextCursor(cursor)
            return True
        indentation = auto_indent(self._profile, before, after)
        cursor.insertText("\n" + indentation)
        self.setTextCursor(cursor)
        return True

    def _handle_auto_close(self, text: str) -> bool:
        if len(text) != 1:
            return False
        cursor = self.textCursor()
        if cursor.hasSelection():
            return False
        position = cursor.position()
        previous = self._char_at(position - 1)
        following = self._char_at(position)
        if should_overtype(text, following):
            cursor.movePosition(QTextCursor.MoveOperation.Right)
            self.setTextCursor(cursor)
            return True
        closing = should_auto_close(self._profile, text, previous, following)
        if closing is None:
            return False
        cursor.insertText(text + closing)
        cursor.movePosition(QTextCursor.MoveOperation.Left)
        self.setTextCursor(cursor)
        return True

    def _char_at(self, position: int) -> str:
        """One character of the document ('' outside it or at a line break), without copying the text."""
        doc = self.document()
        if position < 0 or position >= doc.characterCount() - 1:
            return ""
        ch = doc.characterAt(position)
        # QTextDocument reports block separators as U+2029; callers expect plain text.
        return "" if ch in (chr(0x2029), chr(0x2028)) else ch

    def _handle_backspace_pair(self) -> bool:
        cursor = self.textCursor()
        if cursor.hasSelection() or cursor.position() <= 0:
            return False
        position = cursor.position()
        opener = self._char_at(position - 1)
        closer = self._char_at(position)
        if self._profile.auto_close_pairs.get(opener) != closer or not closer:
            return False
        cursor.setPosition(position - 1)
        cursor.setPosition(position + 1, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        self.setTextCursor(cursor)
        return True

    @staticmethod
    def _is_file_drop(event) -> bool:
        md = event.mimeData()
        return md is not None and md.hasUrls() and any(u.isLocalFile() for u in md.urls())

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        # A file dragged from Explorer must open (handled by the main window), never be pasted
        # into the code as a file:/// URL and autosaved.
        if self._is_file_drop(event):
            event.ignore()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if self._is_file_drop(event):
            event.ignore()
            return
        super().dragMoveEvent(event)

    def canInsertFromMimeData(self, source) -> bool:  # noqa: N802
        if source is not None and source.hasUrls() and any(u.isLocalFile() for u in source.urls()):
            return False
        return super().canInsertFromMimeData(source)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Apply editing and suggestion rules before handing other keys to Qt."""
        if self._ime_preedit:
            super().keyPressEvent(event)
            return
        if self.isReadOnly():
            if event.text() and any(character.isprintable() for character in event.text()):
                self.read_only_edit_attempted.emit()
            super().keyPressEvent(event)
            return

        if event.key() in {Qt.Key.Key_Tab, Qt.Key.Key_Backtab}:
            if self._handle_tab(event):
                event.accept()
                return
        if event.key() == Qt.Key.Key_Escape and self._machine is not None:
            if self._machine.on_escape():
                self._clear_suggestion()
                event.accept()
                return
        if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter} and self._handle_enter():
            event.accept()
            return
        if event.key() == Qt.Key.Key_Backspace and self._handle_backspace_pair():
            event.accept()
            return
        if event.key() == Qt.Key.Key_Slash and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.toggle_comment()
            event.accept()
            return
        if event.key() == Qt.Key.Key_M and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.set_tab_moves_focus(not self._tab_moves_focus)
            event.accept()
            return
        if not event.modifiers() & (
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.MetaModifier
        ) and self._handle_auto_close(event.text()):
            event.accept()
            return
        super().keyPressEvent(event)

    def inputMethodEvent(self, event: QInputMethodEvent) -> None:
        """Track preedit composition so Tab remains owned by the input method."""
        self._ime_preedit = bool(event.preeditString())
        super().inputMethodEvent(event)
        self._notify_machine()

    def focusOutEvent(self, event) -> None:
        """Invalidate a visible completion when focus leaves the editor."""
        super().focusOutEvent(event)
        if self._machine is not None and self._machine.shown is not None:
            self._machine.invalidate("focus_lost")
            self._clear_suggestion()
        self._notify_machine()

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Use Ctrl+wheel for font zoom while preserving normal scrolling."""
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.angleDelta().y() > 0:
                self.zoom_in()
            elif event.angleDelta().y() < 0:
                self.zoom_out()
            event.accept()
            return
        super().wheelEvent(event)

    def _paint_indent_guides(self, event) -> None:
        """Thin VS Code-style indent guides for the visible blocks only (cheap per frame)."""
        if self._large_file_mode or not self._opt_indent_guides or not self._colors.get("ed-indent-guide"):
            return
        indent = max(1, int(getattr(self._profile, "indent_width", 4) or 4))
        space = self.fontMetrics().horizontalAdvance(" ")
        if space <= 0:
            return
        offset = self.contentOffset()
        x0 = offset.x() + self.document().documentMargin()
        painter = QPainter(self.viewport())
        painter.setPen(QPen(self._color("ed-indent-guide"), 1))
        block = self.firstVisibleBlock()
        rect = event.rect()
        last_levels = 0
        while block.isValid():
            geom = self.blockBoundingGeometry(block).translated(offset)
            if geom.top() > rect.bottom():
                break
            text = block.text()
            stripped = text.lstrip(" \t")
            if stripped:
                lead = len(text[: len(text) - len(stripped)].replace("\t", " " * indent))
                levels = lead // indent
                last_levels = levels
            else:
                levels = last_levels  # blank lines keep the surrounding guides continuous
            if geom.bottom() >= rect.top():
                for level in range(levels):
                    x = int(x0 + level * indent * space)
                    painter.drawLine(x, int(geom.top()), x, int(geom.bottom()))
            block = block.next()
        painter.end()

    def paintEvent(self, event) -> None:
        """Paint the text first, then indent guides and the non-document completion overlay."""
        super().paintEvent(event)
        self._paint_indent_guides(event)
        if not self.ghost.active:
            return
        caret = self.cursorRect()
        painter = QPainter(self.viewport())
        self.ghost.paint(
            painter,
            origin_x=float(caret.left()),
            baseline_y=float(caret.top() + self.fontMetrics().ascent()),
            line_height=float(self.fontMetrics().height()),
            font=self.font(),
            color=self._color("ed-ghost"),
        )
        painter.end()

    def resizeEvent(self, event) -> None:
        """Keep the gutter sized and positioned when the editor is resized."""
        super().resizeEvent(event)
        rect = self.contentsRect()
        self.line_area.setGeometry(QRect(rect.left(), rect.top(), self.line_number_area_width(), rect.height()))
        self._position_provenance_chip()

    def _update_line_number_area_width(self, _count: Optional[int] = None) -> None:
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)
        self.line_area.update()

    def _update_line_number_area(self, rect: QRect, dy: int) -> None:
        if dy:
            self.line_area.scroll(0, dy)
        else:
            self.line_area.update(0, rect.y(), self.line_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_line_number_area_width()

    def _update_extra_selections(self) -> None:
        selections: list[QTextEdit.ExtraSelection] = []
        if getattr(self, "_opt_current_line", True):
            current = QTextEdit.ExtraSelection()
            current.cursor = self.textCursor()
            current.cursor.clearSelection()
            current.format = QTextCharFormat()
            current.format.setBackground(self._color("ed-current-line", QPalette.ColorRole.Base))
            current.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            selections.append(current)

        if not self._large_file_mode:
            text = self._full_text()
            cursor = self.textCursor()
            match = find_matching_bracket(text, cursor.position(), self._profile)
            if match is not None:
                for position in (match, cursor.position() if cursor.position() < len(text) else cursor.position() - 1):
                    if 0 <= position < len(text):
                        bracket = QTextEdit.ExtraSelection()
                        bracket.cursor = QTextCursor(self.document())
                        bracket.cursor.setPosition(position)
                        bracket.cursor.movePosition(QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor)
                        bracket.format = QTextCharFormat()
                        bracket.format.setBackground(self._color("ed-selection", QPalette.ColorRole.Highlight))
                        selections.append(bracket)
        for line_no, kind in getattr(self, "_diagnostics", {}).items():
            if line_no <= 0 or kind == "difference":
                continue
            block = self.document().findBlockByNumber(line_no - 1)
            if not block.isValid() or not block.text().strip():
                continue
            diag = QTextEdit.ExtraSelection()
            diag.cursor = QTextCursor(block)
            diag.cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            diag.format = QTextCharFormat()
            diag.format.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
            diag.format.setUnderlineColor(
                self._color("error" if kind == "error" else "warning", QPalette.ColorRole.Highlight)
            )
            selections.append(diag)
        self.setExtraSelections(selections)

