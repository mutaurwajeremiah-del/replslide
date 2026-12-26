"""A card you pick one of: a picture, a name and a line saying what it is."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from ui import chrome


class ChoiceCard(QPushButton):
    def __init__(self, icon: str, title: str, line: str, choice_id: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.lang_id = choice_id
        self._icon = icon
        self.setObjectName("choiceCard")
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(title)
        self.setAccessibleDescription(line)

        col = QVBoxLayout(self)
        col.setContentsMargins(13, 13, 13, 11)
        col.setSpacing(0)
        self._pic = QToolButton(self)
        self._pic.setObjectName("cardPicture")
        self._pic.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        col.addWidget(self._pic, 0, Qt.AlignmentFlag.AlignLeft)
        col.addSpacing(6)
        lbl_title, lbl_line = QLabel(title, self), QLabel(line, self)
        lbl_title.setObjectName("rowTitle")
        lbl_line.setObjectName("rowLine")
        col.addWidget(lbl_title)
        col.addWidget(lbl_line)
        for w in (self._pic, lbl_title, lbl_line):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.set_selected(False)

    def set_selected(self, selected: bool) -> None:
        self.setChecked(selected)
        chrome.bind_icon(self._pic, self._icon, role="accent" if selected else "muted", size=18)

    def sizeHint(self):  # noqa: N802 - a button sizes itself to its own text, which this has none of
        return self.layout().sizeHint()

    def minimumSizeHint(self):  # noqa: N802
        return self.layout().minimumSize()
