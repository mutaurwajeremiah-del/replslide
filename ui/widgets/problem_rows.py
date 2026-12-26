"""The Problems list as drawn: one round row for each problem, without headings between (v2.9.1)."""
from __future__ import annotations

from PySide6.QtCore import QModelIndex, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QHeaderView, QStyledItemDelegate, QStyleOptionViewItem, QTreeView, QWidget

from ui import chrome
from ui.models.problems_model import STYLE_ROLE

ICON_COLUMN, MESSAGE_COLUMN, PLACE_COLUMN = 0, 1, 2
_ICON = 18
_ICON_WIDTH = 40
_PAD = 7  # above and below the words
_GAP = 2  # between two rows
_KINDS = {"error": ("x-circle", "error"), "warning": ("alert-triangle", "warning"), "neutral": ("git-compare", "file-c")}


def _is_problem(index: QModelIndex) -> bool:
    return bool(index.siblingAtColumn(0).data(STYLE_ROLE))


class _Row(QStyledItemDelegate):
    """Headings take no room; a long message takes as many lines as it needs."""

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        if not _is_problem(index):
            return QSize(0, 0)
        fm, text = option.fontMetrics, str(index.data() or "")
        if index.column() == ICON_COLUMN:
            return QSize(_ICON_WIDTH, _ICON + 2 * _PAD)
        if index.column() == PLACE_COLUMN:
            return QSize(fm.horizontalAdvance(text) + 28, fm.height() + 2 * _PAD)
        width = max(60, self.parent().columnWidth(MESSAGE_COLUMN) - 16)
        need = fm.boundingRect(0, 0, width, 9999, Qt.TextFlag.TextWordWrap, text)
        return QSize(120, max(fm.height(), need.height()) + 2 * _PAD + _GAP)

    def paint(self, painter, option, index) -> None:
        if not _is_problem(index):
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        kind = str(index.siblingAtColumn(0).data(STYLE_ROLE))
        if index.column() == ICON_COLUMN:
            name, role = _KINDS.get(kind, ("git-compare", "muted"))
            line = min(opt.rect.height(), opt.fontMetrics.height() + 2 * _PAD)  # level with the first line
            box = QRect(opt.rect.left() + 14, opt.rect.top() + (line - _ICON) // 2, _ICON, _ICON)
            chrome.icon(name, role=role, size=_ICON).paint(painter, box)
            return
        quiet = kind == "muted" or index.column() == PLACE_COLUMN
        colour = chrome.current_colors().get("text-muted" if quiet else "text")
        painter.save()
        painter.setFont(opt.font)
        if colour:
            painter.setPen(colour)
        box = opt.rect.adjusted(8, _PAD, -8 if index.column() == MESSAGE_COLUMN else -14, 0)
        flags = Qt.AlignmentFlag.AlignTop | (
            Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft
            if index.column() == MESSAGE_COLUMN else Qt.AlignmentFlag.AlignRight)
        painter.drawText(box, int(flags), str(index.data() or ""))
        painter.restore()


class ProblemRows(QTreeView):
    """The model keeps its groups (the filters and counts use them); the list shows the problems."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("problemRows")
        self.setIndentation(0)
        self.setRootIsDecorated(False)
        self.setItemsExpandable(False)
        self.setExpandsOnDoubleClick(False)
        self.setHeaderHidden(True)
        self.setUniformRowHeights(False)
        self.setWordWrap(True)
        self.setMouseTracking(True)
        self.setItemDelegate(_Row(self))

    def setModel(self, model) -> None:  # noqa: N802
        super().setModel(model)
        head = self.header()
        chrome.narrow_columns(self)
        head.setStretchLastSection(False)
        head.setSectionResizeMode(ICON_COLUMN, QHeaderView.ResizeMode.Fixed)
        head.setSectionResizeMode(MESSAGE_COLUMN, QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(PLACE_COLUMN, QHeaderView.ResizeMode.ResizeToContents)
        head.resizeSection(ICON_COLUMN, _ICON_WIDTH)
        head.sectionResized.connect(
            lambda i, _old, _new: self.scheduleDelayedItemsLayout() if i == MESSAGE_COLUMN else None)

    def drawRow(self, painter: QPainter, option, index) -> None:  # noqa: N802
        if not _is_problem(index):
            return
        chosen = self.selectionModel().isSelected(index)
        under = self.indexAt(self.viewport().mapFromGlobal(self.cursor().pos())) if self.underMouse() else QModelIndex()
        over = under.isValid() and under.siblingAtColumn(0) == index.siblingAtColumn(0)
        colors = chrome.current_colors()
        fill = colors.get("accent-subtle" if chosen else "surface-hover" if over else "control", "")
        if fill:
            row = QRectF(0, option.rect.top(), self.viewport().width(), option.rect.height() - _GAP)
            radius = min(17.0, row.height() / 2)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(fill))
            painter.drawRoundedRect(row, radius, radius)
            painter.restore()
        super().drawRow(painter, option, index)
