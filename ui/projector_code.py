"""Projector "Code" view: the open file drawn at projector size (v2.9.0).

The projector used to show a stretched picture of the laptop's code pane, so a narrow pane meant
bars beside the code and cut-off lines. This view draws the same document itself: the laptop
editor's text, colours, selection and current line, in the projector's own text size, with long
lines wrapped under their own indentation. Ink and Spotlight are drawn on the laptop's code pane;
here they are moved to the same letters.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Mapping, Optional

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPalette,
    QRadialGradient,
    QTextBlock,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
    QTextLayout,
    QTextOption,
    QTransform,
)
from PySide6.QtWidgets import QWidget

from domain.annotations import spotlight_fade

_POLL_MS = 33
_FORCED_EVERY = 15  # repaint now and then even if nothing seems to have changed (re-coloured text)
_LINE_SPACING = 1.28
LINES_FULL = 20  # the text is sized so about this many lines fit on a whole projector
LINES_WITH_OUTPUT = 24  # Code + Output: slightly smaller, so the code keeps a useful length
_MIN_COLUMNS = 62  # beside a slide the text shrinks rather than wrap every line
_FIT_WHOLE = 0.8  # a file this close to fitting is shown whole
_CONTINUATION = 2  # wrapped lines start this many characters further in than the line itself
EMPTY = "Open a code file to show it here"


@dataclass
class CodeRow:
    """One line of the file as drawn: ``top``/``height`` in this view's pixels."""

    line: int  # 1-based
    top: float
    height: float
    layout: QTextLayout


def _cursor_x(line, position: int) -> float:
    x = line.cursorToX(position)  # PySide returns the (possibly moved) position with it
    return float(x[0] if isinstance(x, tuple) else x)


class ProjectorCodeView(QWidget):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("projectorCode")
        self.setAccessibleName("Code on the projector")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._editor = None
        self._overlay = None
        self._colors: dict[str, str] = {}
        self.rows: list[CodeRow] = []
        self.size_pct = 100
        self.lines_on_screen = LINES_FULL
        self._ref_height: Optional[Callable[[], int]] = None
        self._first = 0  # block shown at the top
        self._seen: dict[str, object] = {}
        self._signature: tuple = ()
        self._ticks = 0
        self._layout_key: tuple = ()
        self._timer = QTimer(self)
        self._timer.setInterval(_POLL_MS)
        self._timer.timeout.connect(self.refresh)

    # -- sources and settings ----------------------------------------------------------------

    def set_source(self, editor, overlay) -> None:
        """The laptop's code editor and the ink layer over it."""
        self._editor, self._overlay = editor, overlay
        self.refresh()

    def set_colors(self, colors: Mapping[str, str]) -> None:
        self._colors = dict(colors)
        self._invalidate()

    def set_size_pct(self, pct: int) -> None:
        if int(pct) != self.size_pct:
            self.size_pct = int(pct)
            self._invalidate()

    def set_lines_on_screen(self, lines: int, ref_height: Optional[Callable[[], int]] = None) -> None:
        self.lines_on_screen = int(lines)
        self._ref_height = ref_height
        self._invalidate()

    def _invalidate(self) -> None:
        self._layout_key = ()
        self.update()

    # -- text size ---------------------------------------------------------------------------

    @property
    def _asked_px(self) -> int:
        height = self._ref_height() if self._ref_height is not None else self.height()
        by_height = height / (self.lines_on_screen * _LINE_SPACING)
        by_width = self.width() / ((_MIN_COLUMNS + 6) * 0.6)
        return max(12, int(min(by_height, by_width) * self.size_pct / 100.0))

    def _font(self, px: int) -> QFont:
        font = QFont(self._editor.font()) if self._editor is not None else QFont(self.font())
        font.setPixelSize(px)
        return font

    @property
    def font_px(self) -> int:
        self._ensure_layout()
        return self._px

    def lines_that_fit(self) -> int:
        """Unwrapped lines that fit at the asked size."""
        px = self._asked_px
        return max(1, int((self.height() - px) / self._line_height(self._font(px))))

    @staticmethod
    def _line_height(font: QFont) -> float:
        return math.ceil(max(QFontMetricsF(font).height(), font.pixelSize() * _LINE_SPACING))

    # -- layout ------------------------------------------------------------------------------

    def _has_code(self) -> bool:
        return self._editor is not None and not self._editor.isHidden()

    def _ensure_layout(self) -> None:
        ed = self._editor
        if not self._has_code():
            self.rows, self._layout_key, self._px = [], (), self._asked_px
            self.setAccessibleDescription(EMPTY)
            return
        doc = ed.document()
        key = (doc.revision(), self.width(), self.height(), self._first, self._asked_px, ed.font().family(),
               ed.tabStopDistance(), self._ticks // _FORCED_EVERY)
        if key == self._layout_key and self.rows:
            return
        self._layout_key = key
        self._px = self._asked_px
        self._lay_out(self._px)
        if self.size_pct == 100 and doc.blockCount() <= self.lines_on_screen * 1.6 and not self._whole_file_shown():
            first = self._first
            for px in range(self._px - 1, int(self._px * _FIT_WHOLE) - 1, -1):
                self._first = 0
                self._lay_out(px)
                if self._whole_file_shown():
                    self._px = px
                    break
            else:
                self._first = first
                self._lay_out(self._px)
        elif self._whole_file_shown(from_top=False) and self._first:
            self._pull_down()
        self.setAccessibleDescription("\n".join(r.layout.text() for r in self.rows))

    def _whole_file_shown(self, from_top: bool = True) -> bool:
        if not self.rows or (from_top and self.rows[0].line != 1):
            return False
        last = self.rows[-1]
        return last.line == self._editor.document().blockCount() and last.top + last.height <= self.height()

    def _pull_down(self) -> None:
        """No empty half page under the last line when there are lines above it to show."""
        doc = self._editor.document()
        while self._first > 0:
            spare = self.height() - (self.rows[-1].top + self.rows[-1].height) - self._pad
            if self._block_height(doc.findBlockByNumber(self._first - 1)) > spare:
                return
            self._first -= 1
            self._lay_out(self._px)

    def _lay_out(self, px: int) -> None:
        ed, doc = self._editor, self._editor.document()
        self._draw_font = self._font(px)
        fm = QFontMetricsF(self._draw_font)
        self.char_width = fm.horizontalAdvance("0")
        self.line_height = self._line_height(self._draw_font)
        digits = max(2, len(str(doc.blockCount())))
        self._pad = px * 0.5
        self.gutter = self.char_width * (digits + 2.5) if ed.line_number_area_width() else self.char_width
        self.text_width = max(self.char_width * 8, self.width() - self.gutter - self._pad)
        tab_chars = max(1, round(ed.tabStopDistance() / max(1.0, QFontMetricsF(ed.font()).horizontalAdvance(" "))))
        self._tab_chars = tab_chars
        self.rows = []
        y = self._pad
        block = doc.findBlockByNumber(self._first)
        if not block.isValid():
            self._first = 0
            block = doc.begin()
        while block.isValid() and y < self.height():
            layout, height = self._block_layout(block)
            self.rows.append(CodeRow(block.blockNumber() + 1, y, height, layout))
            y += height
            block = block.next()

    def _columns(self, text: str) -> int:
        col = 0
        for ch in text:
            col += self._tab_chars - col % self._tab_chars if ch == "\t" else 1
        return col

    def _block_layout(self, block: QTextBlock) -> tuple[QTextLayout, float]:
        text = block.text()
        layout = QTextLayout(text, self._draw_font)
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        opt.setTabStopDistance(self._tab_chars * self.char_width)
        layout.setTextOption(opt)
        if block.layout() is not None:
            layout.setFormats(block.layout().formats())
        lead = self._columns(text[: len(text) - len(text.lstrip(" \t"))])
        hang = min((lead + _CONTINUATION) * self.char_width, self.text_width / 2)
        y = 0.0
        layout.beginLayout()
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            x = hang if y else 0.0
            line.setLineWidth(self.text_width - x)
            line.setPosition(QPointF(x, y))
            y += self.line_height
        layout.endLayout()
        return layout, max(y, self.line_height)

    def _block_height(self, block: QTextBlock) -> float:
        return self._block_layout(block)[1]

    # -- which lines ---------------------------------------------------------------------------

    def _follow(self) -> None:
        """Keep showing what the lecturer is busy with: scrolling, the caret, a new mark, the Spotlight."""
        ed = self._editor
        now: dict[str, object] = {
            "scroll": (ed.document(), ed.firstVisibleBlock().blockNumber()),
            "caret": (ed.document().revision(), ed.textCursor().position()),
        }
        ov = self._overlay
        if ov is not None:
            focus = ov.focus_point()
            now["ink"] = self._editor_line_at(focus.y()) if focus is not None else None
        changed = [k for k, v in now.items() if v != self._seen.get(k)]
        first_look = not self._seen
        self._seen = now
        if "scroll" in changed:
            bar = ed.verticalScrollBar()
            self._first = now["scroll"][1]
            if bar.maximum() > 0 and bar.value() >= bar.maximum():
                self._show_line(ed.document().blockCount() - 1, margin=0)
        if ("caret" in changed or first_look) and self._visible_in_editor(ed.textCursor().blockNumber()):
            self._show_line(ed.textCursor().blockNumber())
        if "ink" in changed and now.get("ink") is not None:
            self._show_line(int(now["ink"]))

    def _visible_in_editor(self, number: int) -> bool:
        r = self._editor.cursorRect()
        return number >= 0 and -1 <= r.top() <= self._editor.viewport().height()

    def _show_line(self, number: int, margin: int = 2) -> None:
        doc = self._editor.document()
        number = max(0, min(doc.blockCount() - 1, number))
        self._layout_key = ()
        self._ensure_layout()
        if number - margin < self._first:
            self._first = max(0, number - margin)
            return
        wanted = min(doc.blockCount() - 1, number + margin)
        need = sum(self._block_height(doc.findBlockByNumber(n)) for n in range(self._first, wanted + 1)) \
            if wanted - self._first <= 80 else math.inf
        if need <= self.height() - self._pad:
            return
        room = self.height() - self._pad
        first = wanted
        while first >= 0:
            room -= self._block_height(doc.findBlockByNumber(first))
            if room < 0:
                break
            first -= 1
        self._first = min(number, first + 1)

    def refresh(self) -> None:
        if not self.isVisible():
            return
        self._ticks += 1
        if not self._has_code():
            self._ensure_layout()
            self.update()
            return
        self._follow()
        ed, ov = self._editor, self._overlay
        cur = ed.textCursor()
        sig = (ed.document().revision(), cur.position(), cur.anchor(), self._first, self.width(), self.height(),
               ed.viewport().size().toTuple(), ed.contentOffset().toTuple(), self._ticks // _FORCED_EVERY)
        if sig != self._signature or (ov is not None and ov.is_changing()):
            self._signature = sig
            self.update()

    # -- laptop pixels to projector pixels -----------------------------------------------------

    def _editor_origin(self) -> QPointF:
        """Where the text of column 0 starts, in the ink layer's pixels."""
        ed = self._editor
        vp = ed.viewport().mapTo(ed.parentWidget(), ed.viewport().rect().topLeft())
        return QPointF(vp.x() + ed.contentOffset().x() + ed.document().documentMargin(), vp.y())

    def _editor_line_at(self, y: float) -> int:
        """0-based line under ``y`` of the ink layer (beyond the last line: counted on)."""
        ed = self._editor
        local = y - self._editor_origin().y()
        block, last_bottom = ed.firstVisibleBlock(), 0.0
        number = block.blockNumber()
        while block.isValid():
            geo = ed.blockBoundingGeometry(block).translated(ed.contentOffset())
            if local < geo.bottom():
                return block.blockNumber()
            number, last_bottom, block = block.blockNumber(), geo.bottom(), block.next()
        return number + 1 + int((local - last_bottom) / max(1.0, ed.fontMetrics().lineSpacing()))

    def _editor_line_top(self, number: int) -> float:
        ed = self._editor
        block = ed.document().findBlockByNumber(number)
        if block.isValid():
            return self._editor_origin().y() + ed.blockBoundingGeometry(block).translated(ed.contentOffset()).top()
        last = ed.document().lastBlock()
        bottom = ed.blockBoundingGeometry(last).translated(ed.contentOffset()).bottom()
        return self._editor_origin().y() + bottom + (number - last.blockNumber() - 1) * ed.fontMetrics().lineSpacing()

    def _row_top(self, number: int) -> float:
        for row in self.rows:
            if row.line == number + 1:
                return row.top
        if not self.rows or number < self.rows[0].line - 1:
            doc = self._editor.document()
            first = self.rows[0].line - 1 if self.rows else 0
            return self._pad - sum(self._block_height(doc.findBlockByNumber(n)) for n in range(max(0, number), first))
        last = self.rows[-1]
        return last.top + last.height + (number - last.line) * self.line_height

    def char_rect(self, line: int, position: int) -> QRectF:
        """The cell of a letter on the projector: 1-based line, 0-based position in it. Past the
        end of the line it counts on in letter widths, as the space beside the code is used too."""
        top = self._row_top(line - 1)
        row = next((r for r in self.rows if r.line == line), None)
        if row is None:
            return QRectF(self.gutter + position * self.char_width, top, self.char_width, self.line_height)
        length = len(row.layout.text())
        part = row.layout.lineForTextPosition(min(position, length))
        if not part.isValid():
            part = row.layout.lineAt(0)
        x = _cursor_x(part, min(position, length)) + max(0, position - length) * self.char_width
        return QRectF(self.gutter + x, top + part.y(), self.char_width, self.line_height)

    def _editor_spot(self, x: float, number: int, y: float) -> tuple[int, float, float, float]:
        """What is at (x, y) of the ink layer on that line of the laptop's editor: the position in
        the line, how far x is past that letter's left edge, and the top and height of its text row."""
        ed = self._editor
        origin = self._editor_origin()
        block = ed.document().findBlockByNumber(number)
        top, cw = self._editor_line_top(number), max(1.0, QFontMetricsF(ed.font()).horizontalAdvance("0"))
        spacing = float(max(1, ed.fontMetrics().lineSpacing()))
        layout = block.layout() if block.isValid() else None
        if layout is None or layout.lineCount() == 0:
            past = max(0, int((x - origin.x()) / cw))
            return past, x - origin.x() - past * cw, top, spacing
        part = layout.lineAt(0)
        for i in range(layout.lineCount()):  # more than one when the laptop wraps long lines too
            part = layout.lineAt(i)
            if y < top + part.y() + part.height():
                break
        end = part.textStart() + part.textLength()
        local = x - origin.x()
        if local > part.x() + part.naturalTextWidth():
            past = int((local - _cursor_x(part, end)) / cw)
            return end + past, local - _cursor_x(part, end) - past * cw, top + part.y(), part.height()
        pos = part.xToCursor(local)
        return pos, local - _cursor_x(part, pos), top + part.y(), part.height()

    def place_mark(self, box: QRectF) -> QTransform:
        """How to move something drawn over the laptop's code (``box``, in the ink layer's pixels)
        so that it sits on the same letters here. Its shape is only scaled, never bent."""
        self._ensure_layout()
        ed = self._editor
        origin = self._editor_origin()
        cw = max(1.0, QFontMetricsF(ed.font()).horizontalAdvance("0"))
        sx = self.char_width / cw
        y0, y1 = box.top() + 0.01, box.bottom() - 0.01
        middle, last = self._editor_line_at(box.center().y()), self._editor_line_at(y1)
        if self._editor_line_at(y0) == last or box.height() <= ed.fontMetrics().lineSpacing() * 1.6:
            # On one line: it goes with that line's letters, also when they moved to a wrapped part.
            position, rest, top, height = self._editor_spot(box.left(), middle, box.center().y())
            cell = self.char_rect(middle + 1, position)
            sy = self.line_height / max(1.0, height)
            return QTransform(sx, 0, 0, sy, cell.left() + (rest - box.left()) * sx, cell.top() - top * sy)
        ends = []
        for y in (y0, y1):
            n = self._editor_line_at(y)
            top, nxt = self._editor_line_top(n), self._editor_line_top(n + 1)
            share = (y - top) / max(1.0, nxt - top)
            here = self._row_top(n)
            ends.append(here + share * (self._row_top(n + 1) - here))
        sy = (ends[1] - ends[0]) / max(1.0, y1 - y0)
        sx = min(sx, (self.width() - self.gutter) / max(1.0, box.width()))
        dx = self.gutter + (box.left() - origin.x()) * sx - box.left() * sx
        over = box.right() * sx + dx - (self.width() - 4)
        if over > 0:  # past the right edge: the lines under it wrap, so pull it back in
            dx -= min(over, box.left() * sx + dx)
        return QTransform(sx, 0, 0, sy, dx, ends[0] - y0 * sy)

    # -- painting --------------------------------------------------------------------------------

    def _color(self, key: str, fallback: QColor) -> QColor:
        c = QColor(self._colors.get(key, ""))
        return c if c.isValid() else fallback

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        pal = self._editor.palette() if self._editor is not None else self.palette()
        paper, ink = pal.color(QPalette.ColorRole.Base), pal.color(QPalette.ColorRole.Text)
        p.fillRect(self.rect(), paper)
        self._ensure_layout()
        if not self._has_code():
            font = QFont(self.font())
            font.setPixelSize(max(16, self.height() // 28))
            p.setFont(font)
            p.setPen(self._color("text-muted", ink))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, EMPTY)
            p.end()
            return
        p.setFont(self._draw_font)
        marks = self._line_marks()
        number_ink = self._color("ed-line-number", self._color("text-muted", ink))
        current = self._editor.textCursor().blockNumber() + 1
        for row in self.rows:
            band, spans = marks.get(row.line, (None, []))
            if band is not None:
                p.fillRect(QRectF(0, row.top, self.width(), row.height), band)
            if self._editor.line_number_area_width():
                p.setPen(self._color("ed-line-number-active", ink) if row.line == current else number_ink)
                p.drawText(QRectF(0, row.top, self.gutter - self.char_width * 1.25, self.line_height),
                           Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop, str(row.line))
                self._paint_gutter_dot(p, row)
            p.setPen(ink)
            row.layout.draw(p, QPointF(self.gutter, row.top), spans)
        self._paint_caret(p, ink)
        self._paint_ink(p)
        p.end()

    def _paint_gutter_dot(self, p: QPainter, row: CodeRow) -> None:
        area = self._editor.line_area
        if row.line not in area.breakpoints and area.markers.get(row.line) != "error":
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._color("error", QColor(Qt.GlobalColor.red)))
        r = self.line_height * 0.16
        p.drawEllipse(QPointF(r * 1.6, row.top + self.line_height / 2), r, r)
        p.restore()

    def _line_marks(self) -> dict[int, tuple[Optional[QColor], list[QTextLayout.FormatRange]]]:
        """Per line: its band (the current or running line) and its spans (selection, errors...)."""
        ed = self._editor
        out: dict[int, tuple[Optional[QColor], list[QTextLayout.FormatRange]]] = {}
        shown = {r.line for r in self.rows}
        # Copies: the list is a temporary, and its cursors and formats die with it.
        picks = [(QTextCursor(s.cursor), QTextCharFormat(s.format)) for s in ed.extraSelections()]
        cur = ed.textCursor()
        if cur.hasSelection():
            fmt = QTextCharFormat()
            fmt.setBackground(ed.palette().color(QPalette.ColorRole.Highlight))
            picks.append((cur, fmt))
        doc = ed.document()
        for cursor, fmt in picks:
            if fmt.boolProperty(QTextFormat.Property.FullWidthSelection):
                line = cursor.blockNumber() + 1
                if line in shown:
                    out[line] = (fmt.background().color(), out.get(line, (None, []))[1])
                continue
            block = doc.findBlock(cursor.selectionStart())
            while block.isValid() and block.position() < cursor.selectionEnd():
                line = block.blockNumber() + 1
                if line in shown:
                    span = QTextLayout.FormatRange()
                    span.start = max(0, cursor.selectionStart() - block.position())
                    span.length = min(block.length() - 1, cursor.selectionEnd() - block.position()) - span.start
                    span.format = fmt
                    if span.length > 0:
                        out.setdefault(line, (None, []))[1].append(span)
                elif line > self.rows[-1].line:
                    break
                block = block.next()
        return out

    def _paint_caret(self, p: QPainter, ink: QColor) -> None:
        cur = self._editor.textCursor()
        row = next((r for r in self.rows if r.line == cur.blockNumber() + 1), None)
        if row is None or self._editor.isReadOnly():
            return
        cell = self.char_rect(row.line, cur.positionInBlock())
        p.fillRect(QRectF(cell.left() - 1, cell.top() + 2, max(2.0, self._px / 12), cell.height() - 4), ink)

    def _paint_ink(self, p: QPainter) -> None:
        ov = self._overlay
        if ov is None:
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        spot = ov.spotlight_on_screen()
        if spot is not None:
            (x, y), radius, feather, dim = spot
            t = self.place_mark(QRectF(x - 1, y - 1, 2, 2))
            r = radius * t.m11()
            inner, outer, stops = spotlight_fade(r, feather * t.m11())
            grad = QRadialGradient(t.map(QPointF(x, y)), outer)
            shade = QColor(dim)
            for place, dark in stops:
                shade.setAlphaF(dim.alphaF() * dark)
                grad.setColorAt((inner + (outer - inner) * place) / outer, shade)
            p.fillRect(self.rect(), grad)
        ov.paint_marks_placed(p, self.place_mark)

    # -- lifecycle ---------------------------------------------------------------------------------

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._invalidate()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._seen = {}
        self._timer.start()
        self.refresh()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._timer.stop()
