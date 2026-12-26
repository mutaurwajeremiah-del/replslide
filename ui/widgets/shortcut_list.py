"""The commands with the part of the app they belong to and their keys, in one clean list (v2.9.1)."""
from __future__ import annotations

from typing import Mapping, Optional

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QStyledItemDelegate, QWidget

from contracts.commands import COMMAND_TABLE, FORMER_NAMES
from ui import chrome
from ui.labels.shell import COMMAND_HELP
from ui.widgets.row_paint import draw_keys, key_names

NOT_SET = "Not set"
ROW = 38
ID = int(Qt.ItemDataRole.UserRole)
AREA, KEYS = ID + 1, ID + 2
_AREAS = {"file": "File", "edit": "Editor", "editor": "Editor", "tabs": "Editor", "view": "View", "focus": "View", "bench": "View",
          "projector": "Projector", "present": "Slide Show", "cue": "Lecture cues", "annot": "Drawing", "notes": "Notes", "run": "Code",
          "session": "Replay", "share": "Class", "tools": "Tools", "help": "Help"}
AREAS = tuple(dict.fromkeys(_AREAS.values()))


def area_of(command_id: str) -> str:
    return _AREAS.get(command_id.split(".", 1)[0], "Other")


def name_of(label: str) -> str:
    return label.rstrip("…").strip()


class _Rows(QStyledItemDelegate):
    def sizeHint(self, _option, _index) -> QSize:  # noqa: N802
        return QSize(200, ROW)

    def paint(self, p: QPainter, option, index) -> None:
        colors, box = chrome.current_colors(), QRect(option.rect)
        view: QListWidget = self.parent()
        colour = lambda key: QColor(colors.get(key) or "gray")  # noqa: E731
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        chosen = index.row() == view.currentRow()
        over = view.viewport().underMouse() and index == view.indexAt(view.viewport().mapFromGlobal(view.cursor().pos()))
        if chosen or over:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(colour("surface-active" if chosen else "surface-hover"))
            p.drawRoundedRect(QRectF(box).adjusted(0, 1, 0, -1), 18, 18)
        middle, keys = int(Qt.AlignmentFlag.AlignVCenter), index.data(KEYS)
        small = QFont(option.font)
        small.setPixelSize(12)
        few = QFontMetrics(small)
        p.setFont(small)
        right = box.right() - 10
        if keys:
            right = draw_keys(p, key_names(keys), right, box.center().y() + 0.5, chosen=chosen)
        else:
            p.setPen(colour("text-muted"))
            p.drawText(QRect(box.left(), box.top(), right - box.left(), box.height()), middle | int(Qt.AlignmentFlag.AlignRight), NOT_SET)
            right -= few.horizontalAdvance(NOT_SET)
        area_at = box.left() + int(box.width() * 0.57)
        p.setFont(small)
        p.setPen(colour("text-muted"))
        room = max(0, right - area_at - 8)
        p.drawText(QRect(area_at, box.top(), room, box.height()), middle, few.elidedText(index.data(AREA), Qt.TextElideMode.ElideRight, room))
        p.setFont(option.font)
        p.setPen(colour("text"))
        room = area_at - box.left() - 24
        p.drawText(QRect(box.left() + 12, box.top(), room, box.height()), middle,
                   QFontMetrics(option.font).elidedText(index.data(Qt.ItemDataRole.DisplayRole), Qt.TextElideMode.ElideRight, room))
        p.restore()


class ShortcutList(QListWidget):
    """Click a row, or press Enter on it, to change its keys; right-click it for the rest."""

    picked = Signal(str)
    more = Signal(str, QPoint)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("shortcutList")
        self.setAccessibleName("Commands and their keys")
        self.setItemDelegate(_Rows(self))
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self._at: dict[str, QListWidgetItem] = {}
        for cmd in COMMAND_TABLE:
            item = QListWidgetItem(name_of(cmd.label), self)
            item.setData(ID, cmd.id)
            item.setData(AREA, area_of(cmd.id))
            item.setToolTip(COMMAND_HELP.get(cmd.id, ""))
            self._at[cmd.id] = item
        self._ids = tuple(self._at)
        self.itemClicked.connect(lambda item: self.picked.emit(item.data(ID)))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_menu)

    def show_keys(self, keys: Mapping[str, str]) -> None:
        for command_id, item in self._at.items():
            said = keys.get(command_id, "")
            item.setData(KEYS, said)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{item.text()}, {item.data(AREA)}, {said or NOT_SET}")

    def keys_of(self, command_id: str) -> str:
        return str(self._at[command_id].data(KEYS) or "")

    def current_id(self) -> str:
        item = self.currentItem()
        return str(item.data(ID)) if item is not None and not item.isHidden() else ""

    def select(self, command_id: str) -> None:
        self.setCurrentItem(self._at[command_id])

    def shown_ids(self) -> list[str]:
        return [str(self.item(i).data(ID)) for i in range(self.count()) if not self.item(i).isHidden()]

    def name(self, command_id: str) -> str:
        return self._at[command_id].text() if command_id in self._at else ""

    def narrow(self, typed: str, area: str = "", only: tuple[str, ...] = ()) -> int:
        """Show only what matches the name, the keys or what the command does. Gives back how many do."""
        words = typed.casefold().split()
        found = 0
        order = [*only, *(cid for cid in self._ids if cid not in only)]  # the ones asked for, in that order
        if order != [self.item(i).data(ID) for i in range(self.count())]:
            for at, command_id in enumerate(order):
                self.insertItem(at, self.takeItem(self.row(self._at[command_id])))
        for command_id, item in self._at.items():
            hay = f"{item.text()} {command_id} {item.data(AREA)} {item.data(KEYS)} {item.toolTip()} " \
                  f"{FORMER_NAMES.get(command_id, '')}".casefold()
            fits = all(w in hay for w in words) and (not area or item.data(AREA) == area) and (not only or command_id in only)
            item.setHidden(not fits)
            found += fits
        return found

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.current_id():
            self.picked.emit(self.current_id())
            return
        super().keyPressEvent(event)

    def _on_menu(self, pos: QPoint) -> None:
        item = self.itemAt(pos) or self.currentItem()
        if item is not None:
            self.setCurrentItem(item)
            self.more.emit(str(item.data(ID)), self.viewport().mapToGlobal(pos))
