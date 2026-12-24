"""Pace-Along rehearsal typing in the editor (P2-12). Logic: application/pace_along.py.

Ctrl+Shift+Space types the next statement from the attached Reference at a human pace.
Any key or mouse click stops it at once (that key or click then works normally), and so
does switching file or workbench mode or closing the window. The typed text is one undo step.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Optional

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QApplication

from application.pace_along import Keystroke, NextStatement, next_statement, typing_plan

if TYPE_CHECKING:  # pragma: no cover
    from ui.main_window import MainWindow


class PaceAlong(QObject):
    def __init__(self, window: "MainWindow", *, base_ms: Callable[[], int] = lambda: 45) -> None:
        super().__init__(window)
        self._w = window
        self._base_ms = base_ms
        self._plan: list[Keystroke] = []
        self._pos = 0
        self._first = True
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._type_next)
        self.last: Optional[NextStatement] = None
        self._doc = None  # the editor document being typed into
        self._key: Optional[str] = None  # and its tab
        self._mode_hooked = False  # the workbench is built after this object

    @property
    def active(self) -> bool:
        return bool(self._plan) and self._pos < len(self._plan)

    def start(self) -> bool:
        """Type the next reference statement; False (with a toast) when there is none."""
        if self.active:
            self.stop()
            return False
        ed = self._w.workbench.editor
        if ed.isReadOnly():
            return False
        refs = self._w.controller.reference_sources()
        if not refs:
            self._w.toast.show_toast("Pace-Along types your prepared answer for you. Attach the finished file first: File → Attach → Reference…")
            return False
        nxt = next_statement(ed.toPlainText(), ed.textCursor().position(), refs)
        if nxt is None:
            self._w.toast.show_toast("Pace-Along: couldn't find where you are in the reference.")
            return False
        if not self._mode_hooked:
            self._w.workbench.mode_changed.connect(lambda *_a: self.stop())
            self._mode_hooked = True
        self.last = nxt
        self._doc = ed.document()
        self._key = self._w.controller.tabs.active
        self._plan = typing_plan(nxt.text, base_ms=max(10, int(self._base_ms())))
        self._pos = 0
        self._first = True
        QApplication.instance().installEventFilter(self)
        self._timer.start(self._plan[0].delay_ms)
        return True

    def stop(self) -> None:
        self._timer.stop()
        self._plan = []
        self._pos = 0
        self._doc = None
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)

    def _type_next(self) -> None:
        if not self.active:
            self.stop()
            return
        ed = self._w.workbench.editor
        if (ed.document() is not self._doc or ed.isReadOnly() or not ed.isVisible()
                or self._w.controller.tabs.active != self._key):
            self.stop()  # another file, a read-only view, another mode, or the window closed
            return
        cur = ed.textCursor()
        if self._first:
            cur.beginEditBlock()
            self._first = False
        else:
            cur.joinPreviousEditBlock()
        cur.insertText(self._plan[self._pos].text)
        cur.endEditBlock()
        ed.setTextCursor(cur)
        ed.ensureCursorVisible()
        self._pos += 1
        if self.active:
            self._timer.start(self._plan[self._pos].delay_ms)
        else:
            self.stop()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if self.active and event.type() in (
            QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick,
        ):
            self.stop()  # the lecturer took over; their key or click goes through untouched
        return False
