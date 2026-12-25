"""The matches of Find in project, under the file they are in (v2.9.1)."""
from __future__ import annotations

from pathlib import PurePosixPath
from typing import Optional, Sequence

from PySide6.QtCore import QModelIndex, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QWidget

from application.find_in_project import SearchHit
from ui import chrome
from ui.widgets.explorer_sidebar import file_icon

_PLACE = int(Qt.ItemDataRole.UserRole)  # (file, line) on a match
_COUNT = _PLACE + 1  # number of matches, on a file


class _Row(QStyledItemDelegate):
    def __init__(self, code_font: QFont, parent: QTreeWidget) -> None:
        super().__init__(parent)
        self._code = code_font

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(100, 34 if index.data(_COUNT) else 32)

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        colors, box = chrome.current_colors(), QRect(option.rect)
        tree: QTreeWidget = self.parent()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        chosen = tree.selectionModel().isSelected(index)
        if chosen or (tree.underMouse() and index == tree.indexAt(tree.viewport().mapFromGlobal(tree.cursor().pos()))):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors.get("surface-active" if chosen else "surface-hover", "gray")))
            pill = QRectF(box).adjusted(0, 1, 0, -1)
            painter.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
        text, muted = QColor(colors.get("text", "gray")), QColor(colors.get("text-muted", "gray"))
        middle = Qt.AlignmentFlag.AlignVCenter
        count = index.data(_COUNT)
        if count:
            arrow = "chevron-down" if tree.isExpanded(index) else "chevron-right"
            chrome.icon(arrow, size=13).paint(painter, QRect(box.left() + 10, box.center().y() - 6, 13, 13))
            file_icon(index.data()).paint(painter, QRect(box.left() + 31, box.center().y() - 7, 15, 15))
            font = QFont(option.font)
            small = QFontMetrics(font)
            chip_w = small.horizontalAdvance(str(count)) + 16
            chip = QRectF(box.right() - 10 - chip_w, box.center().y() - 10, chip_w, 22)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors.get("surface-elevated", "gray")))
            painter.drawRoundedRect(chip, 11, 11)
            painter.setFont(font)
            painter.setPen(muted)
            painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, str(count))
            font.setWeight(QFont.Weight.Medium)
            painter.setFont(font)
            painter.setPen(text)
            room = QRect(box.left() + 54, box.top(), int(chip.left()) - box.left() - 62, box.height())
            painter.drawText(room, int(middle), QFontMetrics(font).elidedText(index.data(), Qt.TextElideMode.ElideMiddle, room.width()))
        else:
            painter.setFont(self._code)
            painter.setPen(muted)
            painter.drawText(QRect(box.left() + 10, box.top(), 48, box.height()), int(middle | Qt.AlignmentFlag.AlignRight), str(index.data(_PLACE)[1]))
            painter.setPen(text)
            room = QRect(box.left() + 70, box.top(), box.width() - 84, box.height())
            painter.drawText(room, int(middle), QFontMetrics(self._code).elidedText(index.data(), Qt.TextElideMode.ElideRight, room.width()))
        painter.restore()


class FindResults(QTreeWidget):
    chosen = Signal(str, int)  # file, line

    def __init__(self, code_font: QFont, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("findResults")
        self.setHeaderHidden(True)
        self.setIndentation(0)
        self.setRootIsDecorated(False)
        self.setMouseTracking(True)
        self.setExpandsOnDoubleClick(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setItemDelegate(_Row(code_font, self))
        self.itemActivated.connect(self._on_activated)
        self.itemClicked.connect(self._on_clicked)

    def show_hits(self, hits: Sequence[SearchHit]) -> None:
        self.clear()
        files: dict[str, QTreeWidgetItem] = {}
        for hit in hits:
            top = files.get(hit.file)
            if top is None:
                top = files[hit.file] = QTreeWidgetItem([PurePosixPath(hit.file.replace("\\", "/")).name])
                top.setToolTip(0, hit.file)
                top.setData(0, _COUNT, 0)
            row = QTreeWidgetItem([hit.text.rstrip().expandtabs(4)])
            row.setData(0, _PLACE, (hit.file, hit.line))
            row.setData(0, Qt.ItemDataRole.AccessibleTextRole, f"Line {hit.line}: {hit.text.strip()}")
            top.addChild(row)
            top.setData(0, _COUNT, top.childCount())
        self.addTopLevelItems(list(files.values()))
        self.expandAll()
        if files:
            self.setCurrentItem(self.topLevelItem(0).child(0))

    def _on_activated(self, item: QTreeWidgetItem, _column: int) -> None:
        place = item.data(0, _PLACE)
        if place:
            self.chosen.emit(str(place[0]), int(place[1]))

    def _on_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        if item.childCount():
            item.setExpanded(not item.isExpanded())
