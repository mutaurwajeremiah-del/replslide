"""Pictures of lessons on Home (v2.9.1): the large cover, the shelf of cards and the template card."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Iterable, Mapping, Optional, Sequence

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame, QLabel, QListWidget, QListWidgetItem, QPushButton, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from application.lesson_cover import CoverPlan, colour_places, plan_cover
from application.lesson_preview import LessonPreview, opened_words, shown_name
from core.recents import RecentEntry
from ui import chrome, motion
from ui.widgets import cover_art
from ui.widgets.shared_chrome import token_qcolor

COVER_RADIUS, CARD_RADIUS = 20, 18
CARD_W, GAP = 256, 20
_WORDS_H = 60  # the two lines of text under a card, and the space to the next row
_NOTHING = LessonPreview()


def cover_colour(place: int) -> QColor:
    fills = motion._tokens().covers()["fills"]
    return QColor(fills[place % len(fills)])


def cover_places(names: Iterable[str]) -> dict[str, int]:
    """Which of the cover colours each lesson gets."""
    return colour_places(names, len(motion._tokens().covers()["fills"]))


class _Pictures:
    """Covers already at their size, so a repaint only copies them."""

    def __init__(self) -> None:
        self._kept: dict[tuple, QPixmap] = {}

    def get(self, path: str, size: QSize, dpr: float) -> Optional[QPixmap]:
        try:
            key = (path, Path(path).stat().st_mtime_ns, size.width(), size.height(), dpr)
        except OSError:
            return None
        if key not in self._kept:
            pic = QPixmap(path)
            if pic.isNull():
                return None
            want = QSize(round(size.width() * dpr), round(size.height() * dpr))
            pic = pic.scaled(want, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            pic = pic.copy((pic.width() - want.width()) // 2, (pic.height() - want.height()) // 2, want.width(), want.height())
            pic.setDevicePixelRatio(dpr)
            self._keep(key, pic)
        return self._kept[key]

    def drawn(self, plan: CoverPlan, place: int, size: QSize, dpr: float) -> QPixmap:
        key = (plan, place, size.width(), size.height(), dpr)
        if key not in self._kept:
            pic = QPixmap(round(size.width() * dpr), round(size.height() * dpr))
            pic.setDevicePixelRatio(dpr)
            colours = motion._tokens().covers()
            p = QPainter(pic)
            cover_art.paint(p, QRectF(0, 0, size.width(), size.height()), plan, cover_colour(place), QColor(colours["ink"]), QColor(colours["bright"]))
            p.end()
            self._keep(key, pic)
        return self._kept[key]

    def _keep(self, key: tuple, pic: QPixmap) -> None:
        if len(self._kept) > 60:
            self._kept.clear()
        self._kept[key] = pic


_pictures = _Pictures()


def paint_cover(p: QPainter, rect: QRect, radius: float, preview: LessonPreview, name: str, place: int) -> None:
    """The saved slide picture, or a cover drawn from what is in the lesson."""
    dpr = p.device().devicePixelRatioF()
    plan = plan_cover(name, preview)
    picture = _pictures.get(preview.picture, rect.size(), dpr) if preview.picture else None
    if picture is None:
        if plan.style == "slide":  # the picture has gone since the lesson was read
            plan = plan_cover(name, replace(preview, picture=""))
        picture = _pictures.drawn(plan, place, rect.size(), dpr)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.translate(rect.topLeft())  # the brush's own offset would be scaled by the screen's scaling
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(picture))  # a brush, not a clip: clipped corners are not smooth
    p.drawRoundedRect(QRectF(0, 0, rect.width(), rect.height()), radius, radius)
    p.restore()


class HeroCover(QWidget):
    """The slide the teacher stopped at, large."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._preview, self._name, self._place = _NOTHING, "", 0

    def set_lesson(self, preview: LessonPreview, name: str, place: int = 0) -> None:
        self._preview, self._name, self._place = preview, name, place
        self.setAccessibleName(f"Slide {preview.slide}" if preview.slide else f"Cover of {name}")
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        paint_cover(p, self.rect(), COVER_RADIUS, self._preview, self._name, self._place)
        p.end()


class Headline(QLabel):
    """A large title that gets smaller, never cut, when the name is long."""

    SIZES = (50, 42, 36, 30, 26)
    _LEADING = 1.05

    def __init__(self, parent: Optional[QWidget] = None, *, sizes: Sequence[int] = SIZES) -> None:
        super().__init__("", parent)
        self._sizes = tuple(sizes)
        self._lines: list[str] = []
        self._px = self._sizes[0]

    def lines(self) -> list[str]:
        return list(self._lines)

    def _font(self, px: int) -> QFont:
        f = QFont(self.font())
        f.setPixelSize(px)
        f.setWeight(QFont.Weight.DemiBold)
        return f

    @staticmethod
    def _wrap(fm: QFontMetrics, text: str, width: int) -> Optional[list[str]]:
        lines = [""]
        for word in text.split():
            longer = f"{lines[-1]} {word}".strip()
            if fm.horizontalAdvance(longer) <= width:
                lines[-1] = longer
            elif fm.horizontalAdvance(word) > width:
                return None
            else:
                lines.append(word)
        return lines

    def fit(self, width: int) -> None:
        """Take the largest size that gives two lines, or else three."""
        tries = [(px, self._wrap(QFontMetrics(self._font(px)), self.text(), width)) for px in self._sizes]
        for most in (2, 3):
            for px, lines in tries:
                if lines is not None and len(lines) <= most:
                    return self._take(px, lines, width)
        px = self._sizes[-1]
        fm = QFontMetrics(self._font(px))
        lines, rest = [], " ".join(self.text().split())
        while rest and len(lines) < 2:
            n = len(rest)
            while n > 1 and fm.horizontalAdvance(rest[:n]) > width:
                n -= 1
            cut = rest.rfind(" ", 0, n + 1) if n < len(rest) else n
            cut = cut if cut > 0 else n
            lines.append(rest[:cut].strip())
            rest = rest[cut:].strip()
        if rest:
            lines.append(fm.elidedText(rest, Qt.TextElideMode.ElideRight, width))
        self._take(px, lines, width)

    def _take(self, px: int, lines: list[str], width: int) -> None:
        self._px, self._lines = px, lines
        fm = QFontMetrics(self._font(px))
        self.setFixedSize(width, round(px * self._LEADING) * (len(lines) - 1) + fm.ascent() + fm.descent())
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setFont(self._font(self._px))
        p.setPen(token_qcolor("text", chrome.current_colors()))
        base = p.fontMetrics().ascent()
        for i, line in enumerate(self._lines):
            p.drawText(QPointF(0, base + i * round(self._px * self._LEADING)), line)
        p.end()


class _CardPainter(QStyledItemDelegate):
    def paint(self, p: QPainter, option, index) -> None:  # noqa: N802
        shelf: LessonCards = self.parent()  # type: ignore[assignment]
        colors = chrome.current_colors()
        entry: RecentEntry = index.data(LessonCards.ENTRY)
        name = shown_name(entry.name)
        arrived = shelf.arrived(index.row())
        cover = QRect(option.rect.left(), option.rect.top() + round((1 - arrived) * 6), shelf.card_width, shelf.cover_height)
        p.save()
        p.setOpacity(arrived)
        paint_cover(p, cover, CARD_RADIUS, shelf.preview_of(entry.path), name, shelf.place_of(name))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        state = option.state
        if state & QStyle.StateFlag.State_Selected and state & QStyle.StateFlag.State_Active:
            p.setPen(QPen(token_qcolor("accent" if shelf.hasFocus() else "text", colors), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(cover).adjusted(1, 1, -1, -1), CARD_RADIUS - 1, CARD_RADIUS - 1)
        elif state & QStyle.StateFlag.State_MouseOver:
            p.setPen(QPen(token_qcolor("border-strong", colors), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(cover).adjusted(1, 1, -1, -1), CARD_RADIUS - 1, CARD_RADIUS - 1)
        font = QFont(shelf.font())
        font.setPixelSize(14)
        font.setWeight(QFont.Weight.Medium)
        p.setFont(font)
        words = QRect(cover.left() + 2, cover.bottom() + 8, cover.width() - 4, 20)
        if shelf.is_pinned(entry.path):
            chrome.icon("pin", size=13).paint(p, QRect(words.right() - 14, words.top() + 3, 13, 13))
            words.setRight(words.right() - 20)
        p.setPen(token_qcolor("text", colors))
        flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        p.drawText(words, flags, p.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, words.width()))
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.Normal)
        p.setFont(font)
        p.setPen(token_qcolor("warning" if entry.missing else "text-muted", colors))
        under = QRect(cover.left() + 2, words.bottom() + 2, cover.width() - 4, 18)
        p.drawText(under, flags, p.fontMetrics().elidedText(shelf.words_of(entry), Qt.TextElideMode.ElideRight, under.width()))
        p.restore()

    def sizeHint(self, _option, _index) -> QSize:  # noqa: N802
        shelf: LessonCards = self.parent()  # type: ignore[assignment]
        return shelf.gridSize()


class LessonCards(QListWidget):
    """The lessons as picture cards. To code, keyboard and screen readers it stays a list."""

    ENTRY = int(Qt.ItemDataRole.UserRole) + 1

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("projectsList")
        self.setAccessibleName("Your lessons")
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setMovement(QListWidget.Movement.Static)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setUniformItemSizes(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.setItemDelegate(_CardPainter(self))
        self.card_width, self.cover_height = CARD_W, CARD_W * 9 // 16
        self._previews: dict[str, LessonPreview] = {}
        self._places: dict[str, int] = {}
        self._pinned: set[str] = set()
        self._samples: set[str] = set()
        self._delays: list[int] = []
        self._clock = QVariantAnimation(self)
        self._clock.valueChanged.connect(lambda _v: self.viewport().update())
        self._clock.finished.connect(self._delays.clear)

    # -- what the cards say --------------------------------------------------
    def set_facts(self, previews: Mapping[str, LessonPreview], pinned: set[str], samples: set[str], places: Mapping[str, int]) -> None:
        self._places = dict(places)
        self._previews, self._pinned, self._samples = dict(previews), set(pinned), set(samples)
        self.viewport().update()

    def preview_of(self, path: str) -> LessonPreview:
        return self._previews.get(path, _NOTHING)

    def place_of(self, name: str) -> int:
        return self._places.get(name, 0)

    def is_pinned(self, path: str) -> bool:
        return path in self._pinned

    def words_of(self, entry: RecentEntry) -> str:
        if entry.missing:
            return "Folder not found"
        parts = ["Sample" if entry.path in self._samples else "", self.preview_of(entry.path).kind, opened_words(entry.last_opened_utc)]
        return ", ".join(p for p in parts if p)

    def set_entries(self, entries: Sequence[RecentEntry]) -> None:
        self.clear()
        for entry in entries:
            item = QListWidgetItem(self)
            item.setData(Qt.ItemDataRole.UserRole, entry.path)
            item.setData(self.ENTRY, entry)
            item.setToolTip(entry.path)
            pinned = ", pinned" if entry.path in self._pinned else ""
            item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{shown_name(entry.name)}, {self.words_of(entry)}{pinned}")

    # -- size ----------------------------------------------------------------
    def set_card_width(self, width: int) -> None:
        self.card_width, self.cover_height = width, width * 9 // 16
        self.setGridSize(QSize(width + GAP, self.cover_height + _WORDS_H))

    def height_for(self, columns: int) -> int:
        rows = -(-self.count() // max(1, columns))
        return rows * self.gridSize().height()

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()  # the page scrolls, not the list

    # -- arriving one after another, once ------------------------------------
    def stagger(self, delays: Sequence[int]) -> None:
        length = motion.duration_for("dur-base")
        self._delays = list(delays) if length > 0 else []
        if not self._delays:
            return
        total = max(self._delays) + length
        self._clock.setDuration(total)
        self._clock.setStartValue(0.0)
        self._clock.setEndValue(float(total))
        self._clock.start()

    def arrived(self, row: int) -> float:
        if row >= len(self._delays) or self._clock.state() != QVariantAnimation.State.Running:
            return 1.0
        t = (float(self._clock.currentValue()) - self._delays[row]) / max(1, motion.duration_for("dur-base"))
        t = max(0.0, min(1.0, t))
        return 1 - (1 - t) ** 3


class TemplateCard(QWidget):
    """The last card on the shelf: three templates to start from, the gallery, or a blank lesson."""

    template_chosen = Signal(str)

    def __init__(self, choices: Sequence[tuple[str, str, str]], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.box = QFrame(self)
        self.box.setObjectName("templateCard")
        rows = QVBoxLayout(self.box)
        rows.setContentsMargins(12, 0, 12, 0)
        rows.setSpacing(4)
        rows.addStretch(1)
        self.buttons: list[QPushButton] = []
        for template_id, icon, words in choices:
            b = QPushButton(words, self.box)
            b.setObjectName("templateRow")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            chrome.decorate(b, icon)
            b.clicked.connect(lambda _c=False, t=template_id: self.template_chosen.emit(t))
            rows.addWidget(b)
            self.buttons.append(b)
        rows.addStretch(1)
        self.btn_all = QPushButton("Start from a template", self)
        self.btn_all.setObjectName("cardTitleButton")
        self.btn_all.setToolTip("See every template")
        self.btn_blank = QPushButton("Or begin with a blank lesson", self)
        self.btn_blank.setObjectName("cardLineButton")
        for b in (self.btn_all, self.btn_blank):
            b.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_card_width(self, width: int) -> None:
        cover = width * 9 // 16
        self.box.setGeometry(0, 0, width, cover)
        self.btn_all.setGeometry(2, cover + 7, width - 4, 21)
        self.btn_blank.setGeometry(2, cover + 28, width - 4, 21)
        self.setFixedSize(width, cover + _WORDS_H)


class Shelf(QWidget):
    """The cards, with the template card always at the right end of the first row."""

    def __init__(self, cards: LessonCards, templates: TemplateCard, nothing: QLabel, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.cards, self.templates, self.nothing = cards, templates, nothing
        for w in (cards, templates, nothing):
            w.setParent(self)

    def fit(self, width: int) -> None:
        columns = max(2, round((width + GAP) / (CARD_W + GAP)))
        card = (width + GAP) // columns - GAP
        self.cards.set_card_width(card)
        self.templates.set_card_width(card)
        lessons = columns - 1
        none = self.cards.count() == 0
        left = lessons * (card + GAP) if not (none and self.nothing.isHidden()) else 0
        height = max(self.templates.height(), self.cards.height_for(lessons))
        self.cards.setGeometry(0, 0, lessons * (card + GAP) + GAP // 2, height)  # Qt wraps a row that fits exactly
        self.templates.raise_()
        self.nothing.setGeometry(0, 0, max(0, left - GAP), self.cards.cover_height)
        self.templates.move(left, 0)
        self.setFixedSize(width, height)

    def event(self, e) -> bool:
        if e.type() == QEvent.Type.FontChange and self.width() > 0:
            self.fit(self.width())
        return super().event(e)
