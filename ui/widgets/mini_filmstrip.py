"""The strip under the slide: the lesson's slides and its cues, in the order they come (v2.9.1)."""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Sequence

from PySide6.QtCore import QEvent, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QMouseEvent, QPainter, QPainterPath, QPaintEvent, QPen, QPixmap
from PySide6.QtWidgets import QScrollArea, QSizePolicy, QToolTip, QWidget

from application.cue_service import CueRow
from contracts.view_states import SlideSummary
from domain.cues import CueKind
from ui import chrome

CUE_ICONS = {
    CueKind.RUN_FILE: "play",
    CueKind.OPEN_FILE: "file-code",
    CueKind.RESTORE_CHECKPOINT: "flag",
    CueKind.SPOTLIGHT: "sun",
}


def cue_label(row: CueRow) -> str:
    text = row.cue.describe()
    return text[:1].upper() + text[1:]


class _FilmstripCanvas(QWidget):
    """Draws the slides as small 16:9 cards and each cue as a pill after its slide."""

    slide_clicked = Signal(int)
    cue_clicked = Signal(str)

    THUMB_W = 84
    THUMB_H = 47
    GAP = 8
    PAD_X = 16
    PAD_Y = 2
    RADIUS = 8.0

    def __init__(self, parent: Optional[QWidget] = None, *, large: bool = False) -> None:
        super().__init__(parent)
        self._cue_min = 0
        self.set_large(large)
        self._slides: tuple[SlideSummary, ...] = ()
        self._cues: tuple[CueRow, ...] = ()
        self._items: list[tuple[str, object, QRect]] = []  # ("slide", SlideSummary) | ("cue", CueRow)
        self._current: int = 0
        self._thumb_cache: dict[tuple[str, int, int], QPixmap] = {}
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Slide mini filmstrip")

    def set_large(self, on: bool) -> None:
        """The larger cards of Presenter View, where a cue is as easy to hit as a slide."""
        self.THUMB_W, self.THUMB_H, self._cue_min = (150, 84, 213) if on else (84, 47, 0)
        if hasattr(self, "_items"):
            self._thumb_cache.clear()
            self._lay_out()

    def _cue_font(self) -> QFont:
        f = QFont(self.font())
        f.setPixelSize(13)
        return f

    def _lay_out(self) -> None:
        self._items = []
        metrics = QFontMetrics(self._cue_font())
        after: dict[int, list[CueRow]] = {}
        for row in self._cues:
            after.setdefault(row.cue.slide, []).append(row)
        x = self.PAD_X
        for s in self._slides:
            self._items.append(("slide", s, QRect(x, self.PAD_Y, self.THUMB_W, self.THUMB_H)))
            x += self.THUMB_W + self.GAP
            for row in sorted(after.get(s.index, ()), key=lambda r: r.cue.build_step or 0):
                w = max(self._cue_min, 16 + 15 + 8 + metrics.horizontalAdvance(cue_label(row)) + 18)
                self._items.append(("cue", row, QRect(x, self.PAD_Y, w, self.THUMB_H)))
                x += w + self.GAP
        self.setFixedSize(max(1, x - self.GAP + self.PAD_X), self.THUMB_H + 2 * self.PAD_Y)
        self.update()

    def set_slides(self, slides: Sequence[SlideSummary], current_index: int) -> None:
        tup = tuple(slides)
        self._current = int(current_index)
        if tup != self._slides:
            self._slides = tup
            # Drop stale cache entries when slide signature changes.
            valid = {(s.thumbnail_path or "", self.THUMB_W, self.THUMB_H) for s in self._slides if s.thumbnail_path}
            self._thumb_cache = {k: v for k, v in self._thumb_cache.items() if k in valid}
            self._lay_out()
        self.update()

    def set_cues(self, rows: Sequence[CueRow]) -> None:
        if tuple(rows) != self._cues:
            self._cues = tuple(rows)
            self._lay_out()

    def set_current(self, current_index: int) -> None:
        if self._current != int(current_index):
            self._current = int(current_index)
            self.update()

    def card_rect(self, zero_idx: int) -> QRect:
        return [rect for kind, _item, rect in self._items if kind == "slide"][zero_idx]

    def _pixmap_for(self, slide: SlideSummary) -> Optional[QPixmap]:
        path = slide.thumbnail_path or ""
        if not path:
            return None
        key = (path, self.THUMB_W, self.THUMB_H)
        if key in self._thumb_cache:
            return self._thumb_cache[key]
        if not Path(path).is_file():
            return None
        raw = QPixmap(path)
        if raw.isNull():
            return None
        scaled = raw.scaled(
            QSize(self.THUMB_W, self.THUMB_H),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._thumb_cache[key] = scaled
        return scaled

    def _item_at(self, pos):
        return next(((kind, item) for kind, item, rect in self._items if rect.contains(pos)), (None, None))

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt naming
        if event.button() == Qt.MouseButton.LeftButton:
            kind, item = self._item_at(event.position().toPoint())
            if kind is not None:
                if kind == "slide":
                    self.slide_clicked.emit(item.index)
                else:
                    self.cue_clicked.emit(item.cue.id)
                event.accept()
                return
        super().mousePressEvent(event)

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            kind, item = self._item_at(event.pos())
            if kind == "slide":
                text = f"Slide {item.index}: {item.title}" if item.title else f"Slide {item.index}"
            elif kind == "cue":
                text = f"{cue_label(item)} ({item.cue.position_text()})"
                if item.broken:
                    text += f"\nThis cue does not work: {item.broken}"
            else:
                text = ""
            QToolTip.showText(event.globalPos(), text, self)
            return True
        return super().event(event)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt naming
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        colors = chrome.current_colors()
        for kind, item, rect in self._items:
            if kind == "slide":
                self._paint_slide(p, item, rect, colors)
            else:
                self._paint_cue(p, item, rect, colors)
        p.end()

    def _paint_slide(self, p: QPainter, s: SlideSummary, rect: QRect, colors: dict[str, str]) -> None:
        text_c = QColor(colors.get("text", "white"))
        card = QPainterPath()
        card.addRoundedRect(QRectF(rect), self.RADIUS, self.RADIUS)
        p.save()
        if s.hidden:
            p.setOpacity(0.4)
        p.setPen(Qt.PenStyle.NoPen)
        p.fillPath(card, QColor(colors.get("control", "gray")))
        f = QFont(self.font())
        f.setPixelSize(10)
        p.setFont(f)
        pm = self._pixmap_for(s)
        if pm is not None and not pm.isNull():
            p.save()
            p.setClipPath(card)
            p.drawPixmap(rect.x() + (rect.width() - pm.width()) // 2, rect.y() + (rect.height() - pm.height()) // 2, pm)
            p.restore()
        else:
            p.setPen(QColor(colors.get("text-muted", "gray")))
            p.drawText(
                rect.adjusted(6, 4, -6, -4),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                (s.title or f"Slide {s.index}")[:24],
            )
        if s.hidden:
            p.setPen(text_c)
            p.drawText(rect.adjusted(6, 4, -6, -4), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight, "Hidden")
        p.restore()
        if s.index == self._current:
            p.setPen(QPen(text_c, 2.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(rect).adjusted(-1, -1, 1, 1), self.RADIUS + 1, self.RADIUS + 1)

    def _paint_cue(self, p: QPainter, row: CueRow, rect: QRect, colors: dict[str, str]) -> None:
        role = "error" if row.broken else "success" if row.cue.kind is CueKind.RUN_FILE else "muted"
        tone = QColor(colors.get("text-muted" if role == "muted" else role, "gray"))
        fill = QColor(tone)
        fill.setAlphaF(0.18)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(rect), rect.height() / 2, rect.height() / 2)
        icon = chrome.icon(CUE_ICONS.get(row.cue.kind, "columns"), role=role, size=15)
        words = 15 + 8 + QFontMetrics(self._cue_font()).horizontalAdvance(cue_label(row))
        left = max(16, (rect.width() - words) // 2) if self._cue_min else 16
        icon.paint(p, QRect(rect.x() + left, rect.y() + (rect.height() - 15) // 2, 15, 15))
        p.setFont(self._cue_font())
        p.setPen(QColor(colors.get("text", "white")) if role == "muted" else tone)
        p.drawText(rect.adjusted(left + 15 + 8, 0, -8, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   cue_label(row))


class MiniFilmstrip(QScrollArea):
    """Scrolls the strip sideways and keeps the current slide in view."""

    slide_clicked = Signal(int)
    cue_clicked = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None, *, large: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("stageFilmstrip")
        self.setWidgetResizable(False)
        self.setFrameShape(QScrollArea.Shape.StyledPanel)
        # The wheel and the current slide move it; a bar would cover the cards.
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._canvas = _FilmstripCanvas(self, large=large)
        self._fit_height()
        self._canvas.slide_clicked.connect(self.slide_clicked.emit)
        self._canvas.cue_clicked.connect(self.cue_clicked.emit)
        self.setWidget(self._canvas)
        self.setAccessibleName("Slide preview filmstrip")

    def _fit_height(self) -> None:
        self.setFixedHeight(self._canvas.THUMB_H + 2 * self._canvas.PAD_Y + 4)

    def set_large(self, on: bool) -> None:
        self._canvas.set_large(on)
        self._fit_height()
        self.ensure_current_visible()

    def count(self) -> int:
        return len(self._canvas._slides)

    def current_slide(self) -> int:
        return self._canvas._current

    def set_slides(self, slides: Sequence[SlideSummary], current_index: int) -> None:
        before = self._canvas._slides, self._canvas._current
        self._canvas.set_slides(slides, current_index)
        if (self._canvas._slides, self._canvas._current) != before:  # else it stays where the teacher scrolled it
            self.ensure_current_visible()

    def set_cues(self, rows: Sequence[CueRow]) -> None:
        self._canvas.set_cues(rows)

    def entries(self) -> list[tuple[str, object]]:
        return [(kind, item.index if kind == "slide" else item.cue.id) for kind, item, _r in self._canvas._items]

    def cue_text(self, cue_id: str) -> str:
        return next(cue_label(i) for kind, i, _r in self._canvas._items if kind == "cue" and i.cue.id == cue_id)

    def wheelEvent(self, event) -> None:  # noqa: N802
        delta = event.angleDelta()
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - (delta.x() or delta.y()))
        event.accept()

    def ensure_current_visible(self) -> None:
        slides = self._canvas._slides
        cur = self._canvas._current
        for i, s in enumerate(slides):
            if s.index == cur:
                r = self._canvas.card_rect(i)
                self.ensureVisible(r.center().x(), r.center().y(), max(40, self.viewport().width() // 3), 0)
                break
