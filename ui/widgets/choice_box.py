"""A menu of choices with a line under each, and "Custom" for the teacher's own words (v2.9.1).

``ChoiceBox`` stays a combo box to code, keyboard and screen readers. While own words are used it holds one
extra entry, the "Custom ..." one, whose data is the nearest listed choice: that one is used where only a
listed choice will do, such as building offline.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional, Sequence

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from domain.ai_studio.models import OWN_WORDS_MAX, tidy_words
from ui import chrome
from ui.widgets.form_popover import FormPopover
from ui.widgets.row_paint import paint_row


@dataclass(frozen=True)
class Choice:
    label: str
    value: Any
    line: str = ""


class PillCombo(QComboBox):
    """A combo box drawn as a pill, as wide as what it says, that opens one of our own panels."""

    def __init__(self, name: str, parent: Optional[QWidget] = None, *, field: bool = False) -> None:
        super().__init__(parent)
        self._field = field
        if not field:
            self.setObjectName("choicePill")
            self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(name)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.panel: Optional[FormPopover] = None
        self.currentTextChanged.connect(lambda _t: self.updateGeometry())

    def sizeHint(self) -> QSize:  # noqa: N802
        hint = super().sizeHint()
        if self._field:
            return hint
        self.ensurePolished()
        return QSize(self.fontMetrics().horizontalAdvance(self.currentText()) + 46, hint.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(90 if self._field else min(84, self.sizeHint().width()), self.sizeHint().height())

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()  # scrolling the page past a menu must not change it

    def _make_panel(self) -> FormPopover:
        raise TypeError(f"{type(self).__name__} has no panel of its own")

    def _first(self) -> Optional[QWidget]:
        return None

    def showPopup(self) -> None:  # noqa: N802 - Qt calls it for a click, Space, F4 and Alt+Down
        if self.panel is not None:
            self.panel.deleteLater()
        self.panel = self._make_panel()
        self.panel.closed.connect(lambda: self._mark_open(False))
        self._mark_open(True)
        self.panel.open_beside(self, self._first())

    def _mark_open(self, on: bool) -> None:
        self.setProperty("open", on)
        chrome.repolish((self,))


class ChoiceRow(QAbstractButton):
    """One choice: its name, a line under it, and a tick when it is the one in use."""

    def __init__(self, choice: Choice, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setText(choice.label)
        self.setCheckable(True)
        self.setAccessibleName(choice.label)
        self.setAccessibleDescription(choice.line)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 10, 8)
        words = QVBoxLayout()
        words.setSpacing(1)
        self.lbl_title = QLabel(choice.label, self)
        self.lbl_title.setObjectName("rowTitle")
        self.lbl_line = QLabel(choice.line, self)
        self.lbl_line.setObjectName("rowLine")
        self.lbl_line.setVisible(bool(choice.line))
        words.addWidget(self.lbl_title)
        words.addWidget(self.lbl_line)
        row.addLayout(words, 1)
        self.tick = QLabel(self)
        self.tick.setFixedSize(16, 16)
        row.addWidget(self.tick)
        for w in (self.lbl_title, self.lbl_line, self.tick):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def setChecked(self, on: bool) -> None:  # noqa: N802
        super().setChecked(on)
        self.tick.setPixmap(chrome.icon("check", role="text", size=15).pixmap(15, 15) if on else QPixmap())

    def nextCheckState(self) -> None:  # noqa: N802 - a press chooses; it never takes the tick away
        pass

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.layout().sizeHint()

    def paintEvent(self, _event) -> None:  # noqa: N802
        paint_row(self)


class ChoicePanel(FormPopover):
    picked = Signal(int)
    written = Signal(str)

    def __init__(self, box: "ChoiceBox") -> None:
        super().__init__(box.window(), width=box.panel_width)
        self.rows: list[ChoiceRow] = []
        self.btn_custom: Optional[ChoiceRow] = None
        own = box.own_words()
        for i, choice in enumerate(box.choices):
            row = ChoiceRow(choice, self.body_widget)
            row.setChecked(not own and i == box.listed_index())
            row.clicked.connect(lambda _c=False, n=i: self._pick(n))
            self.body_layout.addWidget(row)
            self.rows.append(row)
        if not box.own_name:
            return
        self.custom = QFrame(self.body_widget)
        self.custom.setObjectName("choiceCustom")
        col = QVBoxLayout(self.custom)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.btn_custom = ChoiceRow(Choice("Custom", None, "" if own else "In your own words"), self.custom)
        self.btn_custom.setAccessibleDescription(box.own_hint)
        self.btn_custom.setChecked(bool(own))
        self.btn_custom.clicked.connect(lambda _c=False: self.open_custom())
        col.addWidget(self.btn_custom)
        self.write = QWidget(self.custom)
        wl = QVBoxLayout(self.write)
        wl.setContentsMargins(10, 0, 10, 10)
        wl.setSpacing(6)
        self.lbl_hint = QLabel(box.own_hint, self.write)
        self.lbl_hint.setObjectName("rowLine")
        self.lbl_hint.setWordWrap(True)
        wl.addWidget(self.lbl_hint)
        line = QHBoxLayout()
        line.setSpacing(6)
        self.ed_own = QLineEdit(own, self.write)
        self.ed_own.setMaxLength(OWN_WORDS_MAX)
        self.ed_own.setPlaceholderText(box.own_example)
        self.ed_own.setAccessibleName(box.own_hint or box.own_name)
        self.ed_own.setMinimumWidth(100)
        self.ed_own.returnPressed.connect(self._use)
        self.ed_own.textChanged.connect(lambda t: self.btn_use.setEnabled(bool(tidy_words(t))))
        self.btn_use = QPushButton("Use this", self.write)
        self.btn_use.setObjectName("primaryButton")
        self.btn_use.setEnabled(bool(own))
        self.btn_use.clicked.connect(self._use)
        line.addWidget(self.ed_own, 1)
        line.addWidget(self.btn_use)
        wl.addLayout(line)
        col.addWidget(self.write)
        self.write.setVisible(bool(own))
        self.body_layout.addWidget(self.custom)

    def stops(self) -> list[QWidget]:
        return [*self.rows, *([self.btn_custom] if self.btn_custom else [])]

    def open_custom(self) -> None:
        self.btn_custom.lbl_line.hide()
        self.write.show()
        self.refit()
        self.ed_own.setFocus()
        self.ed_own.selectAll()

    def _pick(self, index: int) -> None:
        self.close_popover()
        self.picked.emit(index)

    def _use(self) -> None:
        words = tidy_words(self.ed_own.text())
        if words:
            self.close_popover()
            self.written.emit(words)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        step = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1}.get(event.key())
        if step is None:
            super().keyPressEvent(event)
            return
        stops = self.stops()
        at = next((i for i, w in enumerate(stops) if w.hasFocus()), -1 if step > 0 else 0)
        stops[(at + step) % len(stops)].setFocus(Qt.FocusReason.TabFocusReason)
        event.accept()


class ChoiceBox(PillCombo):
    own_words_changed = Signal(str)

    def __init__(self, choices: Sequence[Choice], *, name: str, own_name: str = "", own_hint: str = "",
                 own_example: str = "", field: bool = False, parent: Optional[QWidget] = None) -> None:
        """``own_name``: what the menu shows while own words are used. Without it there is no Custom."""
        super().__init__(name, parent, field=field)
        self.choices = tuple(choices)
        self.own_name, self.own_hint, self.own_example = own_name, own_hint, own_example
        self.panel_width = 340 if own_name else 260
        self._own = ""
        for c in self.choices:
            self.addItem(c.label, c.value)
        self.currentIndexChanged.connect(self._on_index)

    def own_words(self) -> str:
        return self._own

    def listed_index(self) -> int:
        """The listed choice in use, or the nearest one while own words are used."""
        return next((i for i, c in enumerate(self.choices) if c.value == self.currentData()), 0)

    def choose(self, value: Any) -> bool:
        """Use a listed choice; own words stay, with this as their nearest one."""
        index = next((i for i, c in enumerate(self.choices) if c.value == value), -1)
        if index < 0:
            return False
        if self._own:
            self.setItemData(len(self.choices), value)
        else:
            self.setCurrentIndex(index)
        return True

    def set_own_words(self, words: str) -> None:
        words = tidy_words(words) if self.own_name else ""
        if words == self._own:
            return
        nearest, extra = self.listed_index(), len(self.choices)
        if not words:
            self.setCurrentIndex(nearest)  # and that drops the own words
            return
        self._own = words
        shown = words if self._field else self.own_name
        if self.count() == extra:
            self.addItem(shown, self.choices[nearest].value)
        self.setItemText(extra, shown)
        self.setCurrentIndex(extra)
        self.setToolTip(f"{self.own_name}: {words}")
        self.updateGeometry()
        self.own_words_changed.emit(words)

    def _on_index(self, index: int) -> None:
        """A listed choice, from the panel or with the arrow keys, takes the place of own words."""
        if not self._own or not 0 <= index < len(self.choices):
            return
        self._own = ""
        self.removeItem(len(self.choices))
        self.setToolTip("")
        self.updateGeometry()
        self.own_words_changed.emit("")

    def _make_panel(self) -> ChoicePanel:
        panel = ChoicePanel(self)
        panel.picked.connect(self._on_picked)
        panel.written.connect(self.set_own_words)
        return panel

    def _first(self) -> Optional[QWidget]:
        if self._own:
            return self.panel.ed_own
        return self.panel.rows[self.listed_index()]

    def _on_picked(self, index: int) -> None:
        self.set_own_words("")
        self.setCurrentIndex(index)
