"""The result rows of Search everything: groups with a small heading, one round row for each result (v2.9.1)."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import PurePosixPath

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter
from PySide6.QtWidgets import QListWidget, QStyledItemDelegate

from application import ribbon_map as rm
from ui import chrome
from ui.widgets.explorer_sidebar import file_icon

HEADING_ROLE = int(Qt.ItemDataRole.UserRole) + 1
HEADINGS = {"recent": "Recent", "file": "Files", "slide": "Slides", "command": "Commands", "symbol": "Names in your code"}
ROW, HEADING = 37, 31
_SLIDE_LABEL = re.compile(r"^#(\d+) (.*)$", re.DOTALL)


@lru_cache(maxsize=1)
def _command_homes() -> dict[str, tuple[str, str]]:
    """Each command's icon and the tab it is on."""
    homes: dict[str, tuple[str, str]] = {}

    def add(items, tab: str) -> None:
        for item in items:
            if item.command_id and (item.command_id not in homes or not homes[item.command_id][0]):
                homes[item.command_id] = (item.icon, tab)
            add(item.children, tab)

    for tab in rm.TABS:
        for group in tab.groups:
            add(group.items, tab.label)
    return homes


def _keys(shortcut: str) -> tuple[str, ...]:
    keys: list[str] = []
    for chord in shortcut.split(", "):
        plus = chord.endswith("++")
        keys += [k for k in chord.split("+") if k] + (["+"] if plus else [])
    return tuple(keys)


def row_parts(entry) -> tuple[str, str, tuple[str, ...]]:
    """What a row shows: its name, where it is (or why it cannot be used now), and its keys."""
    if entry.kind == "file":
        path = PurePosixPath(entry.label.replace("\\", "/"))
        return path.name, "" if str(path.parent) == "." else str(path.parent), ()
    if entry.kind == "slide":
        found = _SLIDE_LABEL.match(entry.label)
        if not found:
            return entry.label, "Hidden" if entry.detail == "Hidden" else "", ()
        return found.group(2), f"Slide {found.group(1)}" + (", hidden" if entry.detail == "Hidden" else ""), ()
    if entry.kind == "symbol":
        path, line = entry.payload
        return entry.label.lstrip("@"), f"{PurePosixPath(str(path)).name}, line {line}", ()
    name = entry.label.rsplit("    [", 1)[0] if entry.shortcut else entry.label
    if not entry.enabled:
        return name, entry.detail, ()
    if entry.shortcut:
        return name, "", _keys(entry.shortcut)
    return name, _command_homes().get(str(entry.payload), ("", ""))[1], ()


def _icon(entry) -> QIcon:
    if entry.kind == "file":
        return file_icon(str(entry.payload[0]))
    if entry.kind == "command":
        return chrome.icon(_command_homes().get(str(entry.payload), ("", ""))[0] or "chevron-right", size=15)
    return chrome.icon("presentation" if entry.kind == "slide" else "code", size=15)


class PaletteRows(QStyledItemDelegate):
    """The heading is part of the first row of its group, so the arrow keys only meet results."""

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(200, ROW + (HEADING if index.data(HEADING_ROLE) else 0))

    def paint(self, painter: QPainter, option, index) -> None:
        entry = index.data(Qt.ItemDataRole.UserRole)
        if entry is None:
            return
        colors, box = chrome.current_colors(), QRect(option.rect)
        view: QListWidget = self.parent()
        colour = lambda key: QColor(colors.get(key, "gray"))  # noqa: E731
        small = QFont(option.font)
        small.setPixelSize(11)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        heading = index.data(HEADING_ROLE)
        if heading:
            painter.setFont(small)
            painter.setPen(colour("text-muted"))
            painter.drawText(QRect(box.left() + 10, box.top() + 10, box.width() - 20, 16), int(Qt.AlignmentFlag.AlignVCenter), heading)
            box.setTop(box.top() + HEADING)
        chosen = index.row() == view.currentRow()
        over = view.underMouse() and index == view.indexAt(view.viewport().mapFromGlobal(view.cursor().pos()))
        if chosen or over:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colour("surface-active" if chosen else "surface-hover"))
            painter.drawRoundedRect(QRectF(box).adjusted(0, 0, 0, -1), 18, 18)
        name, place, keys = row_parts(entry)
        _icon(entry).paint(painter, QRect(box.left() + 10, box.center().y() - 7, 15, 15),
                           mode=QIcon.Mode.Normal if entry.enabled else QIcon.Mode.Disabled)
        right, metrics = box.right() - 10, QFontMetrics(small)
        middle = int(Qt.AlignmentFlag.AlignVCenter)
        painter.setFont(small)
        for key in reversed(keys):
            width = metrics.horizontalAdvance(key) + 16
            chip = QRectF(right - width, box.center().y() - 11, width, 22)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colour("control" if chosen else "surface-elevated"))
            painter.drawRoundedRect(chip, 8, 8)
            painter.setPen(colour("text"))
            painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, key)
            right -= width + 4
        big = QFontMetrics(option.font)
        room = right - box.left() - 35 - 10
        if place:
            wide = min(metrics.horizontalAdvance(place) + 4, max(60, room - min(big.horizontalAdvance(name), room // 2) - 12))
            painter.setPen(colour("text-muted"))
            painter.drawText(QRect(right - wide, box.top(), wide, box.height()), middle | int(Qt.AlignmentFlag.AlignRight),
                             metrics.elidedText(place, Qt.TextElideMode.ElideRight, wide))
            room -= wide + 12
        painter.setFont(option.font)
        painter.setPen(colour("text" if entry.enabled else "text-disabled"))
        painter.drawText(QRect(box.left() + 35, box.top(), room, box.height()), middle,
                         big.elidedText(name, Qt.TextElideMode.ElideRight, room))
        painter.restore()
