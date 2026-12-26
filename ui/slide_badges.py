"""Hidden-slide badges (P3-30): crossed-eye badge + dimmed thumbnail in the slide sorter and
the Go to Slide list. The hidden flag comes from COM (``SlideShowTransition.Hidden``) or OOXML
(``<p:sld show="0">``) via ``SlideSummary.hidden``.
"""
from __future__ import annotations

from typing import Optional, Sequence

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QListWidget, QListWidgetItem, QWidget

from contracts.view_states import SlideSummary
from ui import chrome
from ui.widgets.controls import SearchField
from ui.widgets.dialog_shell import DialogShell

HIDDEN_TIP = "Hidden slide: the slideshow skips it, but you can still go to it."
DIM_OPACITY = 0.38
THUMB_SIZE = QSize(96, 54)


def slide_label(s: SlideSummary, width: int = 22) -> str:
    title = (s.title or f"Slide {s.index}")[:width]
    return f"{s.index}. {title}"


def accessible_text(s: SlideSummary) -> str:
    return f"Slide {s.index}: {s.title or 'untitled'}" + (", hidden" if s.hidden else "")


def _badge(provider, colors: dict, size: int) -> QPixmap:
    if provider is None:
        return QPixmap()
    return provider.pixmap("eye-off", colors.get("text-muted") or colors.get("text", ""), size, 1.0)


def slide_icon(s: SlideSummary, size: QSize = THUMB_SIZE) -> QIcon:
    """Thumbnail (dimmed + badge when hidden), or just the badge when there is no thumbnail."""
    provider = chrome.current_icon_provider()
    colors = chrome.current_colors()
    thumb = QPixmap(s.thumbnail_path) if s.thumbnail_path else QPixmap()
    if thumb.isNull():
        return QIcon(_badge(provider, colors, 16)) if s.hidden else QIcon()
    thumb = thumb.scaled(size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    if not s.hidden:
        return QIcon(thumb)
    out = QPixmap(thumb.size())
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setOpacity(DIM_OPACITY)
    p.drawPixmap(0, 0, thumb)
    p.setOpacity(1.0)
    badge = _badge(provider, colors, 16)
    if not badge.isNull():
        r = QRectF(out.width() - 22, 2, 20, 20)
        bg = QColor(colors.get("surface") or colors.get("bg") or "transparent")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(bg))
        p.drawRoundedRect(r, 4, 4)
        p.drawPixmap(int(r.x()) + 2, int(r.y()) + 2, badge)
    p.end()
    return QIcon(out)


def decorate_item(item: QListWidgetItem, s: SlideSummary, *, label_width: int = 22) -> QListWidgetItem:
    item.setText(slide_label(s, label_width))
    item.setData(Qt.ItemDataRole.UserRole, s.index)
    item.setData(Qt.ItemDataRole.UserRole + 1, bool(s.hidden))
    item.setData(Qt.ItemDataRole.AccessibleTextRole, accessible_text(s))
    item.setToolTip(f"Slide {s.index}: {s.title}" + (f"\n{HIDDEN_TIP}" if s.hidden else ""))
    icon = slide_icon(s)
    if not icon.isNull():
        item.setIcon(icon)
    if s.hidden:
        muted = chrome.current_colors().get("text-muted")
        if muted:
            item.setForeground(QBrush(QColor(muted)))
    return item


def sorter_signature(slides: Sequence[SlideSummary]) -> tuple:
    """Rebuild the sorter when any of these change, not only the count."""
    return tuple((s.index, s.title, s.hidden, s.thumbnail_path) for s in slides)


TILE = QSize(52, 30)
GAP = 8  # after the tile, before the title


def tile_icon(s: SlideSummary) -> QIcon:
    """The slide's picture for a list row, or a white tile with its number when there is none."""
    pic = QPixmap(s.thumbnail_path) if s.thumbnail_path else QPixmap()
    out = QPixmap(QSize(TILE.width() + GAP, TILE.height()) * 2)
    out.setDevicePixelRatio(2)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    area = QRectF(0, 0, TILE.width(), TILE.height())
    path = QPainterPath()
    path.addRoundedRect(area, 3, 3)
    p.setClipPath(path)
    p.setOpacity(DIM_OPACITY if s.hidden else 1.0)
    p.fillRect(area, Qt.GlobalColor.white)
    if not pic.isNull():
        size = pic.size().scaled(TILE, Qt.AspectRatioMode.KeepAspectRatio)
        p.drawPixmap(QRectF((TILE.width() - size.width()) / 2, (TILE.height() - size.height()) / 2, size.width(), size.height()),
                     pic, QRectF(pic.rect()))
    else:
        font = QFont(QApplication.font())
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.Medium)
        p.setFont(font)
        p.setPen(Qt.GlobalColor.black)
        p.drawText(area, Qt.AlignmentFlag.AlignCenter, str(s.index))
    p.end()
    return QIcon(out)


class GoToSlideDialog(DialogShell):
    """Type a number or part of a title; hidden slides are listed, dimmed, and say so."""

    def __init__(self, slides: Sequence[SlideSummary], current: int, parent: Optional[QWidget] = None) -> None:
        super().__init__("Go to slide", parent=parent)
        self.setMinimumWidth(360)
        self.resize(420, 394)
        self._slides = list(slides)
        self.body.setSpacing(14)
        self.filter = SearchField(self)
        self.filter.setPlaceholderText("Slide number or title")
        self.filter.setAccessibleName("Filter slides")
        self.filter.textChanged.connect(self._apply_filter)
        self.body.addWidget(self.filter)
        self.list = QListWidget(self)
        self.list.setObjectName("cardList")
        self.list.setIconSize(QSize(TILE.width() + GAP, TILE.height()))
        self.list.setSpacing(1)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setAccessibleName("Slides")
        self.list.itemActivated.connect(lambda _i: self._go())
        self.body.addWidget(self.list, 1)
        n_hidden = sum(1 for s in self._slides if s.hidden)
        self.lbl_hidden = QLabel(f"{n_hidden} hidden slide{'s' if n_hidden != 1 else ''}: the slideshow skips "
                                 f"{'them' if n_hidden != 1 else 'it'}." if n_hidden else "", self)
        self.lbl_hidden.setObjectName("captionLabel")
        self.lbl_hidden.setVisible(bool(n_hidden))
        self.body.addWidget(self.lbl_hidden)
        self.buttons.addStretch(1)
        self.add_button("Cancel", "ghostButton").clicked.connect(self.reject)
        self.btn_go = self.add_button("Go", "primaryButton")
        self.btn_go.clicked.connect(self._go)
        for s in self._slides:
            item = decorate_item(QListWidgetItem(), s, label_width=80)
            title = s.title or "Untitled slide"
            item.setText((f"{s.index}. {title}" if s.thumbnail_path else title) + (" (hidden)" if s.hidden else ""))
            item.setIcon(tile_icon(s))
            item.setSizeHint(QSize(0, 46))
            self.list.addItem(item)
        if 1 <= current <= self.list.count():
            self.list.setCurrentRow(current - 1)
        self.filter.installEventFilter(self)
        self.filter.setFocus()

    def _go(self) -> None:
        if self.selected_slide():
            self.accept()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - arrows in the filter move the list
        from PySide6.QtCore import QEvent

        if obj is self.filter and event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.list.keyPressEvent(event)
            return True
        return super().eventFilter(obj, event)

    def _apply_filter(self, text: str) -> None:
        t = text.strip().lower()
        number = t.isascii() and t.isdigit()  # "²" or "١" pass isdigit() but are not slide numbers
        first = None
        exact = None
        for i in range(self.list.count()):
            s = self._slides[i]
            show = not t or (number and str(s.index).startswith(t)) or t in (s.title or "").lower()
            self.list.item(i).setHidden(not show)
            if show and first is None:
                first = i
            if number and s.index == int(t):
                exact = i  # match the slide number, not the row (rows need not be 1..n)
        if exact is not None:
            first = exact
        if first is not None:
            self.list.setCurrentRow(first)
        self.btn_go.setEnabled(first is not None)

    def selected_slide(self) -> int:
        item = self.list.currentItem()
        if item is None or item.isHidden():
            return 0
        return int(item.data(Qt.ItemDataRole.UserRole))
