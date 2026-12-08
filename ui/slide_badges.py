"""Hidden-slide badges (P3-30): crossed-eye badge + dimmed thumbnail in the slide sorter and
the Go to Slide list. The hidden flag comes from COM (``SlideShowTransition.Hidden``) or OOXML
(``<p:sld show="0">``) via ``SlideSummary.hidden``.
"""
from __future__ import annotations

from typing import Optional, Sequence

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from contracts.view_states import SlideSummary
from ui import chrome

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


class GoToSlideDialog(QDialog):
    """Type a number or part of a title; hidden slides are listed, dimmed, with the badge."""

    def __init__(self, slides: Sequence[SlideSummary], current: int, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Go to Slide")
        self.resize(420, 460)
        self._slides = list(slides)
        lay = QVBoxLayout(self)
        self.filter = QLineEdit(self)
        self.filter.setPlaceholderText("Slide number or title…")
        self.filter.setAccessibleName("Filter slides")
        self.filter.textChanged.connect(self._apply_filter)
        lay.addWidget(self.filter)
        self.list = QListWidget(self)
        self.list.setIconSize(THUMB_SIZE)
        self.list.setAccessibleName("Slides")
        self.list.itemActivated.connect(lambda _i: self.accept())
        lay.addWidget(self.list, 1)
        n_hidden = sum(1 for s in self._slides if s.hidden)
        self.lbl_hidden = QLabel(f"{n_hidden} hidden slide{'s' if n_hidden != 1 else ''}: the slideshow skips "
                                 f"{'them' if n_hidden != 1 else 'it'}." if n_hidden else "", self)
        self.lbl_hidden.setObjectName("captionLabel")
        self.lbl_hidden.setVisible(bool(n_hidden))
        lay.addWidget(self.lbl_hidden)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("Go")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        for s in self._slides:
            self.list.addItem(decorate_item(QListWidgetItem(), s, label_width=48))
        if 1 <= current <= self.list.count():
            self.list.setCurrentRow(current - 1)
        self.filter.installEventFilter(self)
        self.filter.setFocus()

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

    def selected_slide(self) -> int:
        item = self.list.currentItem()
        if item is None or item.isHidden():
            return 0
        return int(item.data(Qt.ItemDataRole.UserRole))
