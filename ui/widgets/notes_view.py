from __future__ import annotations

import math
import re
from typing import Any, Optional

import shiboken6
from PySide6.QtCore import QEvent, QSettings, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QFont, QImage, QPalette, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextFormat
from PySide6.QtWidgets import (
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTextBrowser,
    QTextEdit,
    QWidget,
)

from ui.chrome import monospace_font

from application.notes_sections import SECTION_RE, heading_line, insert_section, section_at_line

from application.math_notes import URL_SCHEME, CachedRenderer, MathRenderer, has_math, render_math_markdown


_FRONT_MATTER_LINE = re.compile(r"^([A-Za-z0-9_-]+):\s*(.*?)\s*$")
_DISPLAY_MATH = re.compile(r"\$\$(.+?)\$\$", re.DOTALL)
_INLINE_MATH = re.compile(r"(?<!\$)\$(?!\s)([^$\n]*?\S)\$(?!\$)")
_SPLIT_RATIO_SETTING = "appearance.notes_split_ratio"


def _inline_source(match: re.Match[str]) -> str:
    content = match.group(1)
    return match.group(0) if content.isdecimal() else "`" + content + "`"


def parse_front_matter(text: str) -> tuple[dict[str, str], str]:
    """Parse a leading, closed YAML-like key/value block and return its remaining body."""
    source = text.lstrip("\ufeff")
    lines = source.splitlines(keepends=True)
    if not lines or lines[0].rstrip() != "---":
        return {}, text
    closing = None
    for index in range(1, len(lines)):
        if lines[index].rstrip() == "---":
            closing = index
            break
    if closing is None:
        return {}, text
    metadata: dict[str, str] = {}
    for line in lines[1:closing]:
        match = _FRONT_MATTER_LINE.match(line.rstrip("\r\n"))
        if match:
            metadata[match.group(1)] = match.group(2)
    return metadata, "".join(lines[closing + 1 :])


def preview_markdown(text: str) -> str:
    """Remove front matter and render math expressions as source code spans or blocks."""
    _, body = parse_front_matter(text)
    body = _DISPLAY_MATH.sub(lambda match: "```text\n" + match.group(1).strip("\n") + "\n```", body)
    return _INLINE_MATH.sub(_inline_source, body)


_HEADINGS = {1: 1.7, 2: 1.3, 3: 1.15}  # times the text size, as drawn


class MathPreview(QTextBrowser):
    """QTextBrowser that serves rendered formulas from memory (P1-5)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.math_images: dict[str, QImage] = {}

    def show_markdown(self, body: str, renderer: Optional[MathRenderer], color: str = "") -> Optional[list[str]]:
        """Show ``body`` with its formulas drawn at the text's size. None when they could not be
        drawn at all (no renderer): nothing is changed then, so the caller shows plain text."""
        if renderer is None or not has_math(body):
            return None
        color = color or self.palette().color(QPalette.ColorRole.Text).name()
        size = max(10, self.font().pixelSize() if self.font().pixelSize() > 0 else 16)
        md, resources, errors = render_math_markdown(body, renderer, color=color, size_px=size)
        # Errors are "<formula>: <message>"; match the renderer's own message, not the formula.
        if any(e.rsplit(": ", 1)[-1].startswith("math renderer not installed") for e in errors):
            return None
        self.math_images = {r.url: QImage.fromData(r.png) for r in resources}
        self.show_plain(md)
        self._centre_formulas()
        return errors

    def show_plain(self, markdown: str) -> None:
        self.setMarkdown(markdown)
        self._dress()

    def _dress(self) -> None:
        """Calm headings (Qt makes the first one twice the text) and the app's own code letters."""
        body = self.document().defaultFont().pixelSize()
        if body <= 0:
            return
        code = monospace_font().family()
        changes, headings = [], []
        block = self.document().begin()
        while block.isValid():
            level = block.blockFormat().headingLevel()
            if level:
                headings.append(block.position())
            it = block.begin()
            while not it.atEnd():
                part = it.fragment()
                fmt = QTextCharFormat(part.charFormat())
                if level:
                    fmt.clearProperty(QTextFormat.Property.FontSizeAdjustment)  # it wins over a size
                    fmt.setProperty(QTextFormat.Property.FontPixelSize, round(body * _HEADINGS.get(level, 1.0)))
                    fmt.setFontWeight(QFont.Weight.DemiBold)
                if part.charFormat().fontFixedPitch():
                    fmt.setFontFamilies([code])
                if fmt != part.charFormat():
                    changes.append((part.position(), part.length(), fmt))
                it += 1
            block = block.next()
        cursor = QTextCursor(self.document())
        cursor.beginEditBlock()
        for start, length, fmt in changes:
            cursor.setPosition(start)
            cursor.setPosition(start + length, QTextCursor.MoveMode.KeepAnchor)
            cursor.setCharFormat(fmt)
        room = QTextBlockFormat()
        room.setBottomMargin(8)
        for start in headings:
            cursor.setPosition(start)
            cursor.mergeBlockFormat(room)
        cursor.endEditBlock()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:  # the text size buttons
            self._dress()

    def _centre_formulas(self) -> None:
        """Pictures stand on the text line; a formula reads better in the middle of it."""
        middle = QTextCharFormat.VerticalAlignment.AlignMiddle
        spots = []
        block = self.document().begin()
        while block.isValid():
            it = block.begin()
            while not it.atEnd():
                part = it.fragment()
                if part.charFormat().isImageFormat():
                    spots.append((part.position(), part.length(), QTextCharFormat(part.charFormat())))
                it += 1
            block = block.next()
        for pos, length, fmt in spots:
            fmt.setVerticalAlignment(middle)
            cur = QTextCursor(self.document())
            cur.setPosition(pos)
            cur.setPosition(pos + length, QTextCursor.MoveMode.KeepAnchor)
            cur.setCharFormat(fmt)

    def loadResource(self, kind: int, url: QUrl):  # noqa: N802 - Qt naming
        if url.scheme() == URL_SCHEME:
            img = self.math_images.get(url.toString())
            if img is not None:
                return img
        return super().loadResource(kind, url)


class NotesView(QWidget):
    """Text editor, rendered Markdown preview, and split display for slide notes."""

    text_changed = Signal(int)
    slide_linked = Signal(int)
    mode_changed = Signal(str)  # edit, preview or split
    jump_requested = Signal(int)  # P2-17: "Jump to slide N" chip clicked

    def __init__(self, parent=None, *, split_settings: Any = None) -> None:
        super().__init__(parent)
        self.setObjectName("notesView")
        self.setAccessibleName("Slide notes")
        self.editor = QPlainTextEdit(self)
        self.editor.setObjectName("notesEditor")
        self.editor.setAccessibleName("Notes text")
        self.preview = MathPreview(self)
        self._math_renderer: Optional[MathRenderer] = None
        self.math_errors: list[str] = []
        self.preview.setObjectName("notesPreview")
        self.preview.setAccessibleName("Notes preview")
        self.preview.setOpenLinks(False)
        self.preview.setOpenExternalLinks(False)
        self._splitter = QSplitter(self)
        self._splitter.setChildrenCollapsible(False)
        self._splitter.addWidget(self.editor)
        self._splitter.addWidget(self.preview)
        self._split_settings = split_settings if split_settings is not None else QSettings()
        self._split_ratio = self._read_split_ratio()
        self._splitter.splitterMoved.connect(self._save_split_ratio)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._splitter)
        self._mode = "edit"
        self.preview.hide()
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(150)
        self._preview_timer.timeout.connect(self._refresh_preview)
        # The front-matter "slide: N" link is only followed when N itself changes, and
        # only after typing pauses - otherwise every keystroke yanked the Stage back.
        self._last_linked_slide: Optional[int] = None
        self._link_timer = QTimer(self)
        self._link_timer.setSingleShot(True)
        self._link_timer.setInterval(400)
        self._link_timer.timeout.connect(self._check_slide_link)
        self.editor.textChanged.connect(self._on_text_changed)
        self._colors: dict[str, str] = {}

        # P2-17: per-slide sections + reverse sync chip.
        self.follow_slides = True
        self._stage_slide = 0
        self._pending_preview_slide: Optional[int] = None
        self.jump_chip = QPushButton("", self)
        self.jump_chip.setObjectName("ghostButton")
        self.jump_chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.jump_chip.setAccessibleName("Jump the slides to this notes section")
        self.jump_chip.hide()
        self.jump_chip.clicked.connect(self._on_jump_chip)
        self.editor.cursorPositionChanged.connect(self._update_jump_chip)

    def set_text(self, text: str) -> None:
        """Replace the editable note text without transforming the saved source."""
        self._last_linked_slide = self._front_matter_slide(text)
        self.editor.setPlainText(text)
        self._link_timer.stop()
        self._highlight_slide_section(self._stage_slide if self.follow_slides else 0)
        # P2-17: notes loaded after the Stage already moved - follow it now.
        if self.follow_slides and self._stage_slide > 0 and not self.editor.hasFocus():
            self.scroll_to_slide(self._stage_slide)

    # -- P2-17: per-slide sections ----------------------------------------------

    def caret_section(self) -> Optional[int]:
        return section_at_line(self.text(), self.editor.textCursor().blockNumber())

    def set_stage_slide(self, slide: int) -> bool:
        """Stage moved: scroll Notes to ``## Slide N`` (never while the lecturer is typing).
        Returns True when it scrolled."""
        self._stage_slide = int(slide or 0)
        self._highlight_slide_section(self._stage_slide if self.follow_slides else 0)
        scrolled = False
        if self.follow_slides and not self.editor.hasFocus():
            scrolled = self.scroll_to_slide(self._stage_slide)
        self._update_jump_chip()
        return scrolled

    @staticmethod
    def _normalise_split_ratio(value: object) -> float:
        try:
            ratio = float(value)
        except (TypeError, ValueError):
            return 0.5
        if not math.isfinite(ratio):
            return 0.5
        return min(0.9, max(0.1, ratio))

    def _read_split_ratio(self) -> float:
        return self._normalise_split_ratio(
            self._split_settings.value(_SPLIT_RATIO_SETTING, 0.5)
        )

    def _save_split_ratio(self, _position: int, _index: int) -> None:
        if self._mode != "split":
            return
        sizes = self._splitter.sizes()
        total = sum(sizes)
        if total <= 0 or len(sizes) < 2:
            return
        self._split_ratio = self._normalise_split_ratio(sizes[0] / total)
        self._split_settings.setValue(_SPLIT_RATIO_SETTING, self._split_ratio)
        sync = getattr(self._split_settings, "sync", None)
        if callable(sync):
            sync()

    def _restore_split_ratio(self) -> None:
        if self._mode != "split" or not shiboken6.isValid(self._splitter):
            return
        available = self._splitter.width() - self._splitter.handleWidth()
        if available <= 0:
            return
        left = round(available * self._split_ratio)
        self._splitter.setSizes([left, available - left])

    def _highlight_slide_section(self, slide: int) -> None:
        line = heading_line(self.text(), slide) if slide > 0 else None
        if line is None:
            self.editor.setExtraSelections([])
            return
        block = self.editor.document().findBlockByNumber(line)
        if not block.isValid():
            self.editor.setExtraSelections([])
            return
        cursor = QTextCursor(block)
        cursor.select(QTextCursor.SelectionType.LineUnderCursor)
        selection = QTextEdit.ExtraSelection()
        selection.cursor = cursor
        selection.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        palette = self.editor.palette()
        selection.format.setBackground(palette.color(QPalette.ColorRole.Highlight))
        selection.format.setForeground(palette.color(QPalette.ColorRole.HighlightedText))
        self.editor.setExtraSelections([selection])

    def scroll_to_slide(self, slide: int) -> bool:
        line = heading_line(self.text(), slide)
        if line is None:
            return False
        block = self.editor.document().findBlockByNumber(line)
        cur = self.editor.textCursor()
        # Put the heading at the top of the view: scroll to the end first, then back, so
        # ensureCursorVisible() leaves the heading at the top (word wrap safe: the scroll
        # bar counts wrapped lines, not blocks).
        cur.movePosition(cur.MoveOperation.End)
        self.editor.setTextCursor(cur)
        self.editor.ensureCursorVisible()
        cur.setPosition(block.position())
        self.editor.setTextCursor(cur)
        self.editor.ensureCursorVisible()
        if self._preview_timer.isActive():
            self._pending_preview_slide = slide  # the preview is about to be rebuilt
        self._scroll_preview_to(slide)
        return True

    def _scroll_preview_to(self, slide: int) -> None:
        doc = self.preview.document()
        block = doc.begin()
        while block.isValid():
            level = block.blockFormat().headingLevel()
            m = SECTION_RE.match("#" * level + " " + block.text().strip()) if 1 <= level <= 3 else None
            if m and int(m.group(1)) == slide:
                self.preview.verticalScrollBar().setValue(int(doc.documentLayout().blockBoundingRect(block).top()))
                return
            block = block.next()

    def _update_jump_chip(self) -> None:
        section = self.caret_section()
        show = section is not None and self._stage_slide > 0 and section != self._stage_slide
        if show:
            self.jump_chip.setText(f"Jump to slide {section}")
            self.jump_chip.adjustSize()
            self.jump_chip.move(max(4, self.width() - self.jump_chip.width() - 16), 8)
            self.jump_chip.raise_()
        self.jump_chip.setVisible(show)

    def _on_jump_chip(self) -> None:
        section = self.caret_section()
        if section is not None:
            self.jump_requested.emit(section)

    def add_section_for_slide(self, slide: int) -> int:
        """Insert (or find) ``## Slide N`` and put the caret under it. Returns the line."""
        text, line = insert_section(self.text(), slide)
        if text != self.text():
            cur = self.editor.textCursor()
            cur.select(cur.SelectionType.Document)
            cur.insertText(text)  # one undoable edit
        block = self.editor.document().findBlockByNumber(min(line + 1, self.editor.blockCount() - 1))
        cur = self.editor.textCursor()
        cur.setPosition(block.position())
        self.editor.setTextCursor(cur)
        self.editor.setFocus()
        return line

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.jump_chip.isVisible():
            self._update_jump_chip()

    def text(self) -> str:
        """Return the exact plain text currently stored by the editor."""
        return self.editor.toPlainText()

    def set_mode(self, mode: str) -> None:
        """Select edit, preview, or side-by-side split mode."""
        if mode not in {"edit", "preview", "split"}:
            raise ValueError("mode must be edit, preview, or split")
        if mode != self._mode:
            self.mode_changed.emit(mode)
        self._mode = mode
        self.editor.setVisible(mode in {"edit", "split"})
        self.preview.setVisible(mode in {"preview", "split"})
        if mode in {"preview", "split"}:
            self._preview_timer.start()
        if mode == "split":
            QTimer.singleShot(0, self, self._restore_split_ratio)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().showEvent(event)
        if self._mode == "split":
            QTimer.singleShot(0, self, self._restore_split_ratio)

    def revision(self) -> int:
        """Return the editor document's monotonically increasing revision number."""
        return int(self.editor.document().revision())

    def set_colors(self, colors: dict[str, str]) -> None:
        """Apply the editor and preview colors from active theme tokens."""
        self._colors = dict(colors)

    def _on_text_changed(self) -> None:
        revision = self.revision()
        self.text_changed.emit(revision)
        self._link_timer.start()
        self._preview_timer.start()

    @staticmethod
    def _front_matter_slide(text: str) -> Optional[int]:
        metadata, _ = parse_front_matter(text)
        slide = str(metadata.get("slide", "")).strip()
        return int(slide) if slide.isdecimal() else None

    def _check_slide_link(self) -> None:
        slide = self._front_matter_slide(self.text())
        if slide is not None and slide != self._last_linked_slide:
            self._last_linked_slide = slide
            self.slide_linked.emit(slide)
        elif slide is None:
            self._last_linked_slide = None

    def goto_line(self, line: int) -> None:
        """Put the cursor on a line of the text (1-based), with the text in sight."""
        if self._mode == "preview":
            self.set_mode("split")
        block = self.editor.document().findBlockByNumber(line - 1)
        if block.isValid():
            self.editor.setTextCursor(QTextCursor(block))
            self.editor.centerCursor()

    @property
    def math_renderer(self) -> Optional[MathRenderer]:
        return self._math_renderer

    def set_math_renderer(self, renderer: Optional[MathRenderer]) -> None:
        """P1-5: typeset $…$ / $$…$$ with an offline renderer (None = show as code)."""
        self._math_renderer = CachedRenderer(renderer) if renderer is not None else None
        if not self.preview.isHidden():
            self._preview_timer.start()

    def _refresh_preview(self) -> None:
        self._render_preview()
        pending, self._pending_preview_slide = self._pending_preview_slide, None
        if pending:
            self._scroll_preview_to(pending)

    def _render_preview(self) -> None:
        _, body = parse_front_matter(self.text())
        errors = self.preview.show_markdown(body, self._math_renderer, getattr(self, "_colors", {}).get("text", ""))
        self.math_errors = errors or []
        if errors is not None:
            return
        self.preview.math_images = {}
        self.preview.show_plain(preview_markdown(self.text()))
