"""The pieces AI Studio adds for changing a lesson that is already built.

Each widget only shows what it is given and reports what was pressed: the page owns the lesson,
the background work and the saved versions.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from application.ai_studio.mcp_server import client_config
from ui.labels import ai_studio as ai_labels


def _words(text: str, parent: QWidget, name: str = "") -> QLabel:
    """A wrapping, selectable label that never reads its text as markup (model output is shown in it)."""
    label = QLabel(parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setText(text)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if name:
        label.setObjectName(name)
    return label


def _button(text: str, parent: QWidget, kind: str = "outlineButton") -> QPushButton:
    button = QPushButton(text, parent)
    button.setObjectName(kind)
    return button


@dataclass
class ChangeView:
    """What one change card shows. It is kept on the chat message, so a redraw keeps it."""

    request: str = ""
    title: str = ""  # said once finished
    steps: List[str] = field(default_factory=list)
    changes: List[str] = field(default_factory=list)
    answer: str = ""
    suggestions: List[Tuple[str, str, str]] = field(default_factory=list)  # (feature, why, command id)
    note: str = ""
    finished: bool = False
    stoppable: bool = True
    stopping: bool = False
    mark: str = ""  # names the saved version Undo goes back to


class ChangeCard(QFrame):
    """One change: its steps while it runs, then what changed, with Stop or Undo."""

    stop_requested = Signal()
    undo_requested = Signal()
    open_requested = Signal(str)

    def __init__(
        self, view: ChangeView, *, can_undo: bool, can_open: bool, parent: Optional[QWidget] = None
    ) -> None:
        super().__init__(parent)
        self.setObjectName("studioCard")
        self.view = view
        self.finished = view.finished
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 12)
        lay.setSpacing(6)
        title = view.title if view.finished else ai_labels.CHANGE_RUNNING
        self.setAccessibleName(title or ai_labels.CHANGE_DONE)
        lay.addWidget(_words(title or ai_labels.CHANGE_DONE, self, "cardTitle"))
        for line in (view.changes if view.finished else view.steps):
            lay.addWidget(_words(f"• {line}", self))
        if view.answer:
            lay.addWidget(_words(view.answer, self))
        self.feature_buttons: List[QPushButton] = []
        for name, why, command in view.suggestions:
            lay.addWidget(_words(f"{name}: {why}", self, "softText"))
            if can_open and command:
                open_it = _button(f"Open {name}", self, "ghostButton")
                open_it.clicked.connect(lambda _c=False, cid=command: self.open_requested.emit(cid))
                lay.addWidget(open_it, 0, Qt.AlignmentFlag.AlignLeft)
                self.feature_buttons.append(open_it)
        if view.note:
            lay.addWidget(_words(view.note, self, "softText"))

        row = QHBoxLayout()
        self.btn_stop = _button(ai_labels.CHANGE_STOPPING if view.stopping else ai_labels.CHANGE_STOP, self)
        self.btn_stop.setEnabled(not view.stopping)
        self.btn_stop.setVisible(not view.finished and view.stoppable)
        self.btn_stop.clicked.connect(self.stop_requested.emit)
        self.btn_undo = _button(ai_labels.CHANGE_UNDO, self)
        self.btn_undo.setToolTip(ai_labels.CHANGE_UNDO_TIP)
        self.btn_undo.setVisible(view.finished and can_undo)
        self.btn_undo.clicked.connect(self.undo_requested.emit)
        row.addWidget(self.btn_stop)
        row.addWidget(self.btn_undo)
        row.addStretch(1)
        lay.addLayout(row)

    def text(self) -> str:
        return "\n".join(label.text() for label in self.findChildren(QLabel))


class ChangeBar(QFrame):
    """Sits in the composer and says which lesson the next message will change."""

    new_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("bannerInfo")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 4, 6, 4)
        self.label = _words("", self)
        row.addWidget(self.label, 1)
        self.btn_new = _button(ai_labels.CHANGE_START_NEW, self, "ghostButton")
        self.btn_new.clicked.connect(self.new_requested.emit)
        row.addWidget(self.btn_new)

    def show_for(self, title: str) -> None:
        self.label.setText(f"{ai_labels.CHANGE_BAR}: {title}")


class LocalModelPicker(QWidget):
    """The models Ollama has here, with an honest word about how long they take."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(_words(ai_labels.LOCAL_MODEL_LABEL, self, "softText"))
        self.combo = QComboBox(self)
        self.combo.setAccessibleName(ai_labels.LOCAL_MODEL_LABEL)
        lay.addWidget(self.combo)
        self.note = _words("", self, "softText")
        lay.addWidget(self.note)


class PasteProblem(QWidget):
    """Why a pasted answer could not be used, with a short message to send back to the chatbot."""

    def __init__(self, on_status: Callable[[str], None], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._fix = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.label = _words("", self, "attentionLine")
        lay.addWidget(self.label)
        self.button = _button(ai_labels.PASTE_FIX, self)
        self.button.clicked.connect(
            lambda: (QGuiApplication.clipboard().setText(self._fix), on_status(ai_labels.PASTE_FIX_COPIED))
        )
        lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignLeft)
        self.say("", "")

    def say(self, why: str, fix: str) -> None:
        """Show what is wrong with the answer; nothing when ``why`` is empty."""
        self._fix = fix
        self.label.setText(why)
        self.label.setVisible(bool(why))
        self.button.setVisible(bool(why))
        self.setVisible(bool(why))


class AssistantDialog(QDialog):
    """Connect the teacher's own assistant to this lesson folder over MCP."""

    def __init__(self, folder: Path, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(ai_labels.ASSISTANT_TITLE)
        self.setMinimumWidth(520)
        config = client_config(folder)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)
        lay.addWidget(_words(ai_labels.ASSISTANT_INTRO, self))
        self.ed_settings = QPlainTextEdit(self)
        self.ed_settings.setReadOnly(True)
        self.ed_settings.setAccessibleName(ai_labels.ASSISTANT_SETTINGS)
        self.ed_settings.setPlainText(json.dumps(config["json"], indent=2))
        self.ed_settings.setMinimumHeight(150)
        lay.addWidget(self.ed_settings)
        self.ed_command = QLineEdit(config["command_line"], self)
        self.ed_command.setReadOnly(True)
        self.ed_command.setCursorPosition(0)
        self.ed_command.setAccessibleName(ai_labels.ASSISTANT_COMMAND)
        lay.addWidget(self.ed_command)
        self.lbl_privacy = _words(ai_labels.ASSISTANT_PRIVACY, self, "softText")
        lay.addWidget(self.lbl_privacy)
        self.lbl_done = _words("", self, "softText")
        lay.addWidget(self.lbl_done)

        row = QHBoxLayout()
        self.btn_copy_settings = _button(ai_labels.ASSISTANT_COPY_SETTINGS, self)
        self.btn_copy_settings.clicked.connect(lambda: self._copy(self.ed_settings.toPlainText()))
        self.btn_copy_command = _button(ai_labels.ASSISTANT_COPY_COMMAND, self)
        self.btn_copy_command.clicked.connect(lambda: self._copy(self.ed_command.text()))
        self.btn_close = _button(ai_labels.ASSISTANT_CLOSE, self, "ghostButton")
        self.btn_close.clicked.connect(self.accept)
        for button in (self.btn_copy_settings, self.btn_copy_command):
            row.addWidget(button)
        row.addStretch(1)
        row.addWidget(self.btn_close)
        lay.addLayout(row)

    def _copy(self, text: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self.lbl_done.setText(ai_labels.ASSISTANT_COPIED)
