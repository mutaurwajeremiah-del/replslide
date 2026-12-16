"""Compact horizontal mini slide filmstrip for Stage Mode (Slice F, spec 2.8)."""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Sequence

from PySide6.QtCore import QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPaintEvent, QPen, QPixmap
from PySide6.QtWidgets import QScrollArea, QSizePolicy, QWidget

from contracts.view_states import SlideSummary
from ui import chrome


class _FilmstripCanvas(QWidget):
    """Draws cached 16:9 ~44 px mini thumbnails with active ring and dimmed hidden slides."""

    slide_clicked = Signal(int)

    THUMB_W = 78
    THUMB_H = 44
    GAP = 6
    PAD_X = 6
    PAD_Y = 4

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._slides: tuple[SlideSummary, ...] = ()
        self._current: int = 0
        self._thumb_cache: dict[tuple[str, int, int], QPixmap] = {}
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Slide mini filmstrip")

    def set_slides(self, slides: Sequence[SlideSummary], current_index: int) -> None:
        tup = tuple(slides)
        changed = tup != self._slides
        self._slides = tup
        self._current = int(current_index)
        if changed:
            # Drop stale cache entries when slide signature changes.
            valid = {(s.thumbnail_path or "", self.THUMB_W, self.THUMB_H) for s in self._slides if s.thumbnail_path}
            self._thumb_cache = {k: v for k, v in self._thumb_cache.items() if k in valid}
            w = max(1, 2 * self.PAD_X + len(self._slides) * self.THUMB_W + max(0, len(self._slides) - 1) * self.GAP)
            self.setFixedSize(w, self.THUMB_H + 2 * self.PAD_Y)
        self.update()

    def set_current(self, current_index: int) -> None:
        if self._current != int(current_index):
            self._current = int(current_index)
            self.update()

    def card_rect(self, zero_idx: int) -> QRect:
        x = self.PAD_X + zero_idx * (self.THUMB_W + self.GAP)
        return QRect(x, self.PAD_Y, self.THUMB_W, self.THUMB_H)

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

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt naming
        if event.button() == Qt.MouseButton.LeftButton and self._slides:
            pos = event.position().toPoint()
            for i, s in enumerate(self._slides):
                if self.card_rect(i).contains(pos):
                    self.slide_clicked.emit(s.index)
                    event.accept()
                    return
        super().mousePressEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt naming
        if not self._slides:
            return
        colors = chrome.current_colors()
        bg_card = QColor(colors.get("surface-2", "gray"))
        border = QColor(colors.get("border", "gray"))
        accent = QColor(colors.get("accent", "blue"))
        text_c = QColor(colors.get("text", "white"))
        muted_c = QColor(colors.get("text-muted", "gray"))
        badge_bg = QColor(colors.get("chrome-bg", "black"))
        badge_bg.setAlpha(185)

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        f = QFont(self.font())
        f.setPixelSize(10)
        p.setFont(f)

        for i, s in enumerate(self._slides):
            rect = self.card_rect(i)
            active = s.index == self._current
            p.save()
            if s.hidden:
                p.setOpacity(0.4)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg_card)
            p.drawRoundedRect(QRectF(rect), 4.0, 4.0)

            pm = self._pixmap_for(s)
            if pm is not None and not pm.isNull():
                p.save()
                p.setClipRect(rect.adjusted(1, 1, -1, -1))
                x_off = rect.x() + (rect.width() - pm.width()) // 2
                y_off = rect.y() + (rect.height() - pm.height()) // 2
                p.drawPixmap(x_off, y_off, pm)
                p.restore()
            else:
                p.setPen(muted_c)
                p.drawText(
                    rect.adjusted(4, 4, -4, -12),
                    Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                    (s.title or f"Slide {s.index}")[:24],
                )

            # Small slide number pill in bottom-left.
            num_rect = QRectF(rect.left() + 3, rect.bottom() - 14, 20, 12)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(badge_bg)
            p.drawRoundedRect(num_rect, 3.0, 3.0)
            p.setPen(text_c)
            tag = f"{s.index}H" if s.hidden else str(s.index)
            p.drawText(num_rect, Qt.AlignmentFlag.AlignCenter, tag)
            p.restore()

            # Active ring rendered crisp at full opacity.
            pen = QPen(accent, 2.0) if active else QPen(border, 1.0)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 4.0, 4.0)

        p.end()


class MiniFilmstrip(QScrollArea):
    """Scrollable horizontal strip of ~44 px slide thumbnails that auto-centers the active slide."""

    slide_clicked = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("stageFilmstrip")
        self.setWidgetResizable(False)
        self.setFrameShape(QScrollArea.Shape.StyledPanel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedHeight(_FilmstripCanvas.THUMB_H + 2 * _FilmstripCanvas.PAD_Y + 2)
        self._canvas = _FilmstripCanvas(self)
        self._canvas.slide_clicked.connect(self.slide_clicked.emit)
        self.setWidget(self._canvas)
        self.setAccessibleName("Slide preview filmstrip")

    def count(self) -> int:
        return len(self._canvas._slides)

    def current_slide(self) -> int:
        return self._canvas._current

    def set_slides(self, slides: Sequence[SlideSummary], current_index: int) -> None:
        self._canvas.set_slides(slides, current_index)
        self.ensure_current_visible()

    def ensure_current_visible(self) -> None:
        slides = self._canvas._slides
        cur = self._canvas._current
        for i, s in enumerate(slides):
            if s.index == cur:
                r = self._canvas.card_rect(i)
                self.ensureVisible(r.center().x(), r.center().y(), max(40, self.viewport().width() // 3), 0)
                break
