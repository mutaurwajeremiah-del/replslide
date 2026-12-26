"""The bar of a running show: what my screen shows, what students see, and End show (v2.9.1).

Presenter View and the main window each hold one, at the same place, so the choices do not move
when the lecturer changes screens. It only reports clicks and shows what it is told: pressed
buttons follow the real screens. Narrow windows fold it step by step; what loses its button is
still in a menu.
"""
from __future__ import annotations

from typing import Optional, Sequence

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QFrame, QSizePolicy, QStackedWidget, QToolButton, QWidget

from application.projector_layout import PROJECTOR_SOURCES
from application.teaching_scenes import Scene
from ui import chrome, motion
from ui.labels import presenter as L

BLANK = "blank"
SLIDES = "slides"
HEIGHT = 48
_ON_BAR = {"slides": "Slides", "code": "Code", "whiteboard": "Board", BLANK: "Blank"}


class ShowBar(QFrame):
    my_screen_chosen = Signal(str)
    view_chosen = Signal(str)  # a projector view, or BLANK
    scene_requested = Signal(str)
    command_requested = Signal(str)
    end_show_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None, *, scenes: Sequence[Scene] = ()) -> None:
        super().__init__(parent)
        self.setObjectName("showBar")
        self.setAccessibleName("Slide show controls")
        self.setFixedHeight(HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._stack = QStackedWidget(self)
        self.controls = QWidget(self._stack)
        self._question = QWidget(self._stack)
        self._stack.addWidget(self.controls)
        self._stack.addWidget(self._question)
        self._run_visible = False
        self._code = False

        row = QHBoxLayout(self.controls)
        row.setContentsMargins(18, 6, 6, 6)
        row.setSpacing(10)
        self._row = row
        self.lbl_my_screen = self._caption(L.MY_SCREEN)
        row.addWidget(self.lbl_my_screen)
        self.my_screen: dict[str, QToolButton] = {}
        for key, label in L.MY_SCREEN_CHOICES.items():
            b = self._segment(label, L.my_screen(label), L.MY_SCREEN_HINTS[key])
            b.clicked.connect(lambda _c=False, k=key: self._pressed(self.my_screen_chosen, k))
            self.my_screen[key] = b
        self._my_group = chrome.segmented(self.controls, tuple(self.my_screen.values()))
        self._my_group.setAccessibleName(L.MY_SCREEN)
        row.addWidget(self._my_group)
        self.btn_mode = QToolButton(self.controls)  # the three choices in one button, when narrow
        self.mode_menu = QMenu(self.btn_mode)
        self.mode_actions = {
            key: self._action(self.mode_menu, label, lambda k=key: self.my_screen_chosen.emit(k))
            for key, label in L.MY_SCREEN_CHOICES.items()
        }
        self._menu_button(self.btn_mode, self.mode_menu, L.MY_SCREEN, "What your own screen shows; students keep their view")
        row.addWidget(self.btn_mode)

        self.lbl_students = self._caption(L.STUDENTS_SEE)
        row.addSpacing(10)
        row.addWidget(self.lbl_students)
        self.views: dict[str, QToolButton] = {}
        for key, label in _ON_BAR.items():
            hint = {
                SLIDES: L.BACK_TO_SLIDES_TIP,
                BLANK: "A blank screen until you press it again or choose a view",
            }.get(key, "Put this on the projector and keep it there")
            b = self._segment(label, L.students_see(L.STUDENTS_SEE_CHOICES.get(key, L.BLANK_SHOWN)), hint)
            b.clicked.connect(lambda _c=False, k=key: self._pressed(self.view_chosen, k))
            self.views[key] = b
        self.btn_more = self._segment(L.MORE_VIEWS, "More for the projector", "Other views, and scenes that set both screens")
        self.more_menu = QMenu(self.btn_more)
        self._menu_button(self.btn_more, self.more_menu, "", "")
        self._views_group = chrome.segmented(self.controls, (*self.views.values(), self.btn_more))
        self._views_group.setAccessibleName(L.STUDENTS_SEE)
        row.addWidget(self._views_group)

        self.view_actions = {
            key: self._action(self.more_menu, L.STUDENTS_SEE_CHOICES.get(key, L.BLANK_SHOWN),
                              lambda k=key: self.view_chosen.emit(k))
            for key in (*PROJECTOR_SOURCES, BLANK)
        }
        self.more_menu.addSeparator()
        self.scene_actions: dict[str, QAction] = {}
        for scene in scenes:
            name = L.SCENES.get(scene.id, scene.id)
            both = f"{L.STUDENTS_SEE_CHOICES[scene.projector]}, {L.MY_SCREEN_CHOICES[scene.laptop].lower()} for me"
            act = self._action(self.more_menu, f"{name}: {both}", lambda s=scene.id: self.scene_requested.emit(s))
            act.setToolTip("Sets both screens at once")
            self.scene_actions[scene.id] = act
        self._size_separator = self.more_menu.addSeparator()
        self._size_actions = [
            self._action(self.more_menu, text, lambda c=command: self.command_requested.emit(c), checkable=False)
            for text, command in ((L.CODE_LARGER, "projector.code_larger"), (L.CODE_SMALLER, "projector.code_smaller"))
        ]

        self.lbl_live = QLabel(L.LIVE, self.controls)
        self.lbl_live.setObjectName("showLive")
        self.lbl_live.setAccessibleName("Projector status")
        row.addWidget(self.lbl_live)
        self.btn_code_smaller, self.btn_code_larger = (
            self._plain(text, tip, lambda c=command: self.command_requested.emit(c))
            for text, tip, command in (("A−", L.CODE_SMALLER, "projector.code_smaller"),
                                       ("A+", L.CODE_LARGER, "projector.code_larger"))
        )
        row.addWidget(self.btn_code_smaller)
        row.addWidget(self.btn_code_larger)
        row.addStretch(1)
        self.lbl_time = QLabel("", self.controls)
        self.lbl_time.setObjectName("showTime")
        self.lbl_time.setAccessibleName("Elapsed time")
        motion.apply_tabular_digits(self.lbl_time)
        row.addWidget(self.lbl_time)
        self.btn_run = self._plain(L.RUN, "Run the program (Ctrl+F5)", self._run_or_stop)
        chrome.bind_icon(self.btn_run, "play", role="success", size=15)
        row.addWidget(self.btn_run)
        self.btn_end = self._plain(L.END_SHOW, "End the slide show (asks first)", self.ask_end)
        row.addWidget(self.btn_end)

        ask = QHBoxLayout(self._question)
        ask.setContentsMargins(18, 6, 6, 6)
        ask.setSpacing(8)
        self.lbl_ask = QLabel(L.END_SHOW_QUESTION, self._question)
        self.lbl_ask.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        ask.addWidget(self.lbl_ask, 1)
        self.btn_keep = QPushButton(L.KEEP_PRESENTING, self._question)
        self.btn_keep.setObjectName("primaryButton")
        self.btn_keep.setAccessibleName(L.KEEP_PRESENTING)
        self.btn_keep.setAutoDefault(True)
        self.btn_keep.clicked.connect(self.keep_presenting)
        ask.addWidget(self.btn_keep)
        self.btn_end_confirm = QPushButton(L.END_SHOW, self._question)
        self.btn_end_confirm.setObjectName("dangerButton")
        self.btn_end_confirm.setAccessibleName(L.END_SHOW)
        self.btn_end_confirm.clicked.connect(self._confirm_end)
        ask.addWidget(self.btn_end_confirm)

        self.lbl_time.hide()
        self.btn_run.hide()
        self.btn_code_smaller.hide()
        self.btn_code_larger.hide()
        self._fold_to(0)

    # -- parts
    def _caption(self, text: str) -> QLabel:
        lab = QLabel(text, self.controls)
        lab.setObjectName("mutedLabel")
        return lab

    def _segment(self, text: str, name: str, tip: str) -> QToolButton:
        b = QToolButton(self)
        b.setText(text)
        b.setCheckable(True)
        b.setAccessibleName(name)
        b.setToolTip(f"{name}\n{tip}" if tip else name)
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # a click leaves the typing where it was
        return b

    def _plain(self, text: str, tip: str, run) -> QPushButton:
        b = QPushButton(text, self.controls)
        b.setToolTip(tip)
        b.setAccessibleName(text if len(text) > 2 else tip)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(lambda _c=False: run())
        return b

    def _action(self, menu: QMenu, text: str, run, *, checkable: bool = True) -> QAction:
        act = menu.addAction(text)
        act.setCheckable(checkable)
        act.triggered.connect(lambda _c=False: run())
        return act

    def _menu_button(self, b: QToolButton, menu: QMenu, name: str, tip: str) -> None:
        if name:
            b.setAccessibleName(name)
            b.setToolTip(tip)
            b.setObjectName("showMenuButton")
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        b.setMenu(menu)
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        b.setProperty("opensMenu", True)

    def _pressed(self, signal, key: str) -> None:
        signal.emit(key)
        self._show_choices()  # a click must not leave a button pressed that the screens do not back up

    # -- what both screens show
    def apply(self, *, mode: str, seen: str, view: str, scene: Optional[str], live: bool, output: str,
              running: bool = False, code: bool = False, following: bool = False) -> None:
        """``seen`` is what the room sees in words; ``view`` its key when it is one of the views."""
        now = (mode, seen, view, scene, live, output, running, code, following)
        if now == getattr(self, "_told", None):
            return
        self._told = now
        self._mode, self._view, self._seen, self._following = mode, view, seen, following
        for sid, act in self.scene_actions.items():
            act.setChecked(sid == scene)
        chrome.set_object_name(self.lbl_live, "showLive" if live else "chip")
        self.lbl_live.setText(L.LIVE if live else L.NO_PROJECTOR)
        self.lbl_live.setToolTip(L.projector_chip(output) if live and output else L.PREVIEW_NO_PROJECTOR)
        self.btn_run.setText(L.STOP if running else L.RUN)
        chrome.bind_icon(self.btn_run, "square-filled" if running else "play", role="error" if running else "success", size=15)
        self._code = code
        self._show_choices()
        self._refit()

    def _show_choices(self) -> None:
        if not hasattr(self, "_told"):
            return
        for key, b in self.my_screen.items():
            b.setChecked(key == self._mode)
            self.mode_actions[key].setChecked(key == self._mode)
        self.btn_mode.setText(L.MY_SCREEN_CHOICES.get(self._mode, ""))
        has_button = self._view in self.views and not self.views[self._view].isHidden()
        for key, b in self.views.items():
            b.setChecked(key == self._view)
        for key, act in self.view_actions.items():
            act.setChecked(key == ("follow" if self._following else self._view))
        named = not has_button and bool(self._seen) and self._seen != L.NO_PROJECTOR
        follow = L.STUDENTS_SEE_CHOICES["follow"]  # the pressed view alone would not say that it can change
        self.btn_more.setText(self._seen.replace("&", "&&") if named else follow if self._following else L.MORE_VIEWS)
        self.btn_more.setChecked(named)
        note = L.FOLLOWING_YOU_TIP if self._following else L.FIXED_TIP
        self.btn_more.setToolTip(f"{L.students_see(self._seen)}\n{note}")

    def set_time(self, text: str) -> None:
        """The clock of the show; empty where a larger one is on the same screen."""
        if text != self.lbl_time.text():
            grew = len(text) != len(self.lbl_time.text())
            self.lbl_time.setText(text)
            if grew:
                self._refit()

    def set_run_visible(self, on: bool) -> None:
        if on != self._run_visible:
            self._run_visible = on
            self._refit()

    def _run_or_stop(self) -> None:
        self.command_requested.emit("run.stop" if self.btn_run.text() == L.STOP else "run.run")

    # -- End show: ask in place; nothing expires
    @property
    def asking_end(self) -> bool:
        return self._stack.currentWidget() is self._question

    def ask_end(self) -> None:
        motion.animate_stack_slide(self._stack, 1, direction=1)
        self.btn_keep.setDefault(True)
        self.btn_keep.setFocus(Qt.FocusReason.OtherFocusReason)

    def keep_presenting(self) -> None:
        motion.animate_stack_slide(self._stack, 0, direction=-1)

    def _confirm_end(self) -> None:
        self.keep_presenting()
        self.end_show_requested.emit()

    # -- fitting: fold one thing at a time until the row has room
    def _fold_to(self, level: int) -> None:
        self.lbl_my_screen.setVisible(level < 1)
        self.lbl_students.setVisible(level < 1)
        self._my_group.setVisible(level < 2)
        self.btn_mode.setVisible(level >= 2)
        self.lbl_live.setVisible(level < 3)
        for key in ("whiteboard", BLANK):
            self.views[key].setVisible(level < 4)
        self.lbl_time.setVisible(bool(self.lbl_time.text()) and level < 5)
        for b in (self.btn_code_smaller, self.btn_code_larger):
            b.setVisible(self._code and level < 3)
        self.btn_run.setVisible(self._run_visible)
        for key, act in self.view_actions.items():
            act.setVisible(key not in self.views or self.views[key].isHidden())
        self._size_separator.setVisible(self._code)
        for act in self._size_actions:
            act.setVisible(self._code)

    def _refit(self) -> None:
        self._stack.setGeometry(self.rect())
        for level in range(6):
            self._fold_to(level)
            self._show_choices()
            for group in (self._my_group, self._views_group):
                group.updateGeometry()
            self._row.invalidate()
            if self._row.minimumSize().width() <= self.width():
                break

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._refit()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self._refit()  # the style, and so the widths, may have changed while it was hidden

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(400, HEIGHT)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(0, HEIGHT)
