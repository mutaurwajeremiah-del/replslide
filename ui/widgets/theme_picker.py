"""System, Light or Dark, as three cards (v2.9.1)."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QWidget

from ui.widgets.choice_card import ChoiceCard

_THEMES = (("system", "monitor", "System", "Same as Windows"), ("light", "sun", "Light", "Easier in a bright room"),
           ("dark", "moon", "Dark", "Easier in a dim room"))
_STEPS = {Qt.Key.Key_Left: -1, Qt.Key.Key_Up: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Down: 1}


class ThemePicker(QWidget):
    chosen = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        self.cards: dict[str, ChoiceCard] = {}
        for name, icon, title, line in _THEMES:
            card = ChoiceCard(icon, title, line, name, self)
            card.clicked.connect(lambda _c=False, n=name: self._choose(n))
            card.installEventFilter(self)
            self.cards[name] = card
            row.addWidget(card, 1)
        self.set_value("system")

    def value(self) -> str:
        return self._value

    def set_value(self, name: str) -> None:
        self._value = name if name in self.cards else "system"
        for key, card in self.cards.items():
            card.set_selected(key == self._value)

    def _choose(self, name: str) -> None:
        changed = name != self._value
        self.set_value(name)
        if changed:
            self.chosen.emit(name)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        """Arrow keys choose, as in a group of radio buttons."""
        if event.type() == QEvent.Type.KeyPress and event.key() in _STEPS:
            names = list(self.cards)
            name = names[(names.index(obj.lang_id) + _STEPS[event.key()]) % len(names)]
            self.cards[name].setFocus(Qt.FocusReason.TabFocusReason)
            self._choose(name)
            return True
        return super().eventFilter(obj, event)
