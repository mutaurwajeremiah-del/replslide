"""What the four maths windows share: the formula drawn large, where it goes, and the matches to pick from (v2.9.1)."""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from domain.equation import readable
from domain.math_ink import Candidate
from ui import chrome

#: How sure the reader is, in words; the exact figure is in the hint.
SURE = {"high": ("Very likely", "chipSuccess"), "medium": ("Check this", "chipWarning"), "low": ("Only a guess", "chipError")}


class FormulaView(QFrame):
    """A formula as it will look. Without the maths renderer it is written out in one line."""

    def __init__(self, parent: Optional[QWidget] = None, *, renderer: Optional[Callable] = None) -> None:
        super().__init__(parent)
        self.setObjectName("formulaView")
        self._renderer = renderer
        self._shown = ("", "")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(16, 12, 16, 12)
        self.picture = QLabel("", self)
        self.picture.setObjectName("formulaText")
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setTextFormat(Qt.TextFormat.PlainText)
        self.picture.setWordWrap(True)
        self.picture.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)  # never pushes the window wider
        self.box.addWidget(self.picture, 1)

    def resizeEvent(self, event) -> None:  # noqa: N802 - a formula is drawn to fit
        super().resizeEvent(event)
        if self._shown[0]:
            self.show_formula(*self._shown)

    def show_formula(self, latex: str, plain: str = "") -> None:
        self._shown = (latex, plain)
        self.picture.setPixmap(QPixmap())
        self.picture.setText("")
        if not latex:
            return
        if self._renderer is None:
            self.picture.setText(plain or readable(latex))
            return
        try:
            ratio = self.devicePixelRatioF()
            ink = chrome.current_colors().get("text") or self.palette().text().color().name()
            res = self._renderer(latex, display=True, color=ink, size_px=round(22 * ratio))
            if getattr(res, "png", None):
                pm = QPixmap.fromImage(QImage.fromData(res.png))
                width, height = int(max(80, self.width() - 40) * ratio), int(max(60, self.height() - 34) * ratio)
                if pm.width() > width or pm.height() > height:
                    pm = pm.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                pm.setDevicePixelRatio(ratio)
                self.picture.setPixmap(pm)
                return
            self.picture.setText(getattr(res, "error", ""))
        except Exception as exc:  # the picture must never break editing
            self.picture.setText(str(exc))


def place_pills(parent: QWidget, row: QHBoxLayout, *, display: bool = False) -> tuple[QPushButton, QPushButton]:
    """"Place it: In the text / On its own line" at the start of ``row``. Returns the two pills."""
    label = QLabel("Place it", parent)
    label.setObjectName("softText")
    inline, own = QPushButton("In the text", parent), QPushButton("On its own line", parent)
    inline.setToolTip("Inside the sentence:  $…$")
    own.setToolTip("Centred on a line of its own:  $$…$$")
    group = QButtonGroup(parent)
    for b in (inline, own):
        b.setObjectName("ghostButton")
        b.setCheckable(True)
        b.setAutoDefault(False)
        group.addButton(b)
    (own if display else inline).setChecked(True)
    row.addWidget(label)
    row.addWidget(chrome.segmented(parent, (inline, own)))
    row.addStretch(1)
    return inline, own


class MatchList(QListWidget):
    """The best matches side by side as pills, the most likely first."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("matchList")
        self.setAccessibleName("Best matches")
        self.setFlow(QListWidget.Flow.LeftToRight)
        self.setWrapping(False)
        self.setSpacing(3)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setFixedHeight(38)

    def show_matches(self, found) -> None:
        self.clear()
        for c in found:
            text = readable(c.latex)
            item = QListWidgetItem(text, self)
            item.setData(Qt.ItemDataRole.UserRole, c)
            item.setToolTip(f"{c.latex}\n{round(c.confidence * 100)}% sure")
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            item.setSizeHint(QSize(self.fontMetrics().horizontalAdvance(text) + 28, 28))
        if self.count():
            self.setCurrentRow(0)


def say_how_sure(chip: QLabel, match: Optional[Candidate]) -> None:
    chip.setVisible(match is not None)
    if match is not None:
        words, name = SURE[match.band]
        chip.setObjectName(name)
        chrome.repolish((chip,))
        chip.setText(words)
        chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        chip.setMinimumWidth(chip.fontMetrics().horizontalAdvance(words) + 22)  # a restyled label keeps its old size
        chip.setToolTip(f"The reader is {round(match.confidence * 100)}% sure")
