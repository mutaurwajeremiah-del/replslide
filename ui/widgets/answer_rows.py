"""The answers of a poll: a letter, a box to type in and a cross for each (v2.9.1)."""
from __future__ import annotations

import string
from typing import Iterable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget

from domain.polls import MAX_OPTIONS
from ui import chrome

FEWEST, AT_FIRST, IN_SIGHT = 2, 3, 4


class _Box(QLineEdit):
    lines_pasted = Signal(list)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.matches(QKeySequence.StandardKey.Paste):
            lines = [line.strip() for line in QGuiApplication.clipboard().text().splitlines() if line.strip()]
            if len(lines) > 1:
                self.lines_pasted.emit(lines)
                return
        super().keyPressEvent(event)


class AnswerRows(QWidget):
    resized = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAccessibleName("Answers")
        self.boxes: list[_Box] = []
        self.letters: list[QLabel] = []
        self._rows: list[QWidget] = []
        self._hint = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("bareScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        page = QWidget(self._scroll)
        page.setObjectName("plainPage")
        self._list = QVBoxLayout(page)
        self._list.setContentsMargins(0, 0, 0, 0)
        self._list.setSpacing(6)
        self._scroll.setWidget(page)
        page.setAutoFillBackground(False)
        lay.addWidget(self._scroll)
        self.btn_add = QPushButton("Add an answer", self)
        self.btn_add.setObjectName("ghostButton")
        self.btn_add.setAutoDefault(False)
        self.btn_add.clicked.connect(self._add_and_type)
        lay.addWidget(self.btn_add, 0, Qt.AlignmentFlag.AlignLeft)
        self.set_texts([])

    def texts(self) -> list[str]:
        return [b.text().strip() for b in self.boxes if b.text().strip()]

    def set_texts(self, texts: Iterable[str]) -> None:
        wanted = list(texts)[:MAX_OPTIONS]
        while len(self.boxes) < max(len(wanted), AT_FIRST):
            self._add()
        while len(self.boxes) > max(len(wanted), AT_FIRST if not wanted else FEWEST):
            self._drop(len(self.boxes) - 1)
        for i, box in enumerate(self.boxes):
            box.setText(wanted[i] if i < len(wanted) else "")
        self._tidy()

    def set_hint(self, text: str) -> None:
        """Grey words in the first box while it is empty."""
        self._hint = text
        self._tidy()

    def remove(self, index: int) -> None:
        if len(self.boxes) <= FEWEST:
            self.boxes[index].clear()
            return
        self._drop(index)
        self._tidy()

    # -- rows ----------------------------------------------------------------------------------

    def _add(self) -> None:
        line = QWidget(self._scroll.widget())
        row = QHBoxLayout(line)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        letter = QLabel("", line)
        letter.setObjectName("stepNumber")
        letter.setFixedSize(26, 26)
        letter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box = _Box(line)
        box.lines_pasted.connect(lambda lines, b=box: self._paste(b, lines))
        cross = QToolButton(line)
        cross.setObjectName("floatingBarButton")
        chrome.bind_icon(cross, "x", role="muted")
        cross.clicked.connect(lambda _on=False, r=line: self.remove(self._rows.index(r)))
        row.addWidget(letter)
        row.addWidget(box, 1)
        row.addWidget(cross)
        self._list.addWidget(line)
        self._rows.append(line)
        self.boxes.append(box)
        self.letters.append(letter)
        line.cross = cross
        line.show()

    def _drop(self, index: int) -> None:
        line = self._rows.pop(index)
        self.boxes.pop(index)
        self.letters.pop(index)
        self._list.removeWidget(line)
        line.hide()
        line.deleteLater()

    def _add_and_type(self) -> None:
        if len(self.boxes) >= MAX_OPTIONS:
            return
        self._add()
        self._tidy()
        self.boxes[-1].setFocus()
        self._list.activate()
        self._scroll.widget().adjustSize()
        self._scroll.verticalScrollBar().setValue(self._scroll.verticalScrollBar().maximum())

    def _paste(self, box: _Box, lines: list[str]) -> None:
        """A copied list fills one box for each line, from this box on."""
        at = self.boxes.index(box)
        now = [b.text() for b in self.boxes]
        self.set_texts(now[:at] + lines + now[at + len(lines):])

    def _tidy(self) -> None:
        for i, box in enumerate(self.boxes):
            name = string.ascii_uppercase[i]
            self.letters[i].setText(name)
            box.setAccessibleName(f"Answer {name}")
            box.setPlaceholderText("" if i else self._hint)
            self._rows[i].cross.setAccessibleName(f"Remove answer {name}")
            self._rows[i].cross.setToolTip(f"Remove answer {name}")
        self.btn_add.setEnabled(len(self.boxes) < MAX_OPTIONS)
        shown = min(len(self.boxes), IN_SIGHT)
        tall = max(r.sizeHint().height() for r in self._rows)
        self._scroll.setFixedHeight(shown * tall + (shown - 1) * self._list.spacing())
        self.resized.emit()
