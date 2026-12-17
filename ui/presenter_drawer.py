"""Slide strip for the Presenter View (Build File 3.1.6).

Collapsed (the default, decided 16 Dec): a narrow strip of slide numbers down the left edge.
Expanded on click: thumbnails with titles, like the Stage's sorter. A click jumps there; so
does typing a number + Enter anywhere in the Presenter View (handled by the window).
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Sequence

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont, QIcon, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QFrame, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget

from contracts.view_states import SlideSummary
from ui.labels import presenter as L

COLLAPSED_W = 56
EXPANDED_W = 232
_THUMB = QSize(96, 54)


class SlideDrawer(QFrame):
    slide_chosen = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("toolbarStrip")
        self.setAccessibleName("Slide strip")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        self.btn_toggle = QPushButton(L.SLIDES_DRAWER, self)
        self.btn_toggle.setObjectName("ghostButton")
        self.btn_toggle.setCheckable(True)
        self.btn_toggle.setMinimumHeight(32)
        self.btn_toggle.setAccessibleName("Show slide thumbnails")
        self.btn_toggle.setToolTip("Show the slides with pictures and titles")
        self.btn_toggle.toggled.connect(self.set_expanded)
        lay.addWidget(self.btn_toggle)
        self.list = QListWidget(self)
        self.list.setAccessibleName("Slides")
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # digits typed go to the jump, not here
        self.list.itemClicked.connect(self._on_item)
        lay.addWidget(self.list, 1)
        self._slides: tuple[SlideSummary, ...] = ()
        self._count = 0
        self._current = 0
        self.expanded = False
        self.set_expanded(False)

    def set_expanded(self, on: bool) -> None:
        self.expanded = bool(on)
        if self.btn_toggle.isChecked() != self.expanded:
            self.btn_toggle.setChecked(self.expanded)
        self.setFixedWidth(EXPANDED_W if self.expanded else COLLAPSED_W)
        self.btn_toggle.setText(L.SLIDES_DRAWER if self.expanded else "≡")
        self.list.setIconSize(_THUMB if self.expanded else QSize(0, 0))
        self._rebuild()

    def set_slides(self, slides: Sequence[SlideSummary], slide_count: int, current: int) -> None:
        tup, count = tuple(slides), int(slide_count)
        if (tup, count) != (self._slides, self._count):
            self._slides, self._count = tup, count
            self._rebuild()
        self.set_current(current)

    def set_current(self, current: int) -> None:
        self._current = int(current)
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == self._current:
                if not item.isSelected():
                    self.list.setCurrentItem(item)
                    self.list.scrollToItem(item)
                return

    def _rows(self) -> list[SlideSummary]:
        if self._slides:
            return sorted(self._slides, key=lambda s: s.index)
        return [SlideSummary(i, "") for i in range(1, self._count + 1)]

    def _rebuild(self) -> None:
        self.list.clear()
        for s in self._rows():
            text = str(s.index)
            if self.expanded:
                text = f"{s.index}  {s.title}" if s.title else text
                if s.hidden:
                    text += "  (hidden)"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, s.index)
            item.setToolTip(f"Slide {s.index}" + (f": {s.title}" if s.title else ""))
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter if not self.expanded else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            if s.hidden:
                f = QFont(item.font())
                f.setItalic(True)
                item.setFont(f)
            if self.expanded and s.thumbnail_path and Path(s.thumbnail_path).is_file():
                pix = QPixmap(s.thumbnail_path).scaled(_THUMB, Qt.AspectRatioMode.KeepAspectRatio,
                                                       Qt.TransformationMode.SmoothTransformation)
                item.setIcon(QIcon(pix))
            self.list.addItem(item)
        self.set_current(self._current)

    def _on_item(self, item: QListWidgetItem) -> None:
        idx = int(item.data(Qt.ItemDataRole.UserRole) or 0)
        if idx > 0:
            self.slide_chosen.emit(idx)
