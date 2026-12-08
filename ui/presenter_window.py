"""Dual-display Presenter Command Center (P1-2).

While F11 Stage Mode is on the projector, the laptop screen shows this window: current
and next slide/build, private notes for the slide, elapsed/remaining time with a pacing
bar, and large Prev / Next / Blank / Spotlight / Apply Cue buttons.

On a single display it never opens and Stage Mode behaves as before. If the projector is
unplugged during the show, the window closes and Stage Mode falls back to the remaining
screen (``MainWindow._on_screens_changed``).
"""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional, Sequence

from PySide6.QtCore import QEvent, QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPalette, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from application.presenter_timer import format_clock
from application.presenter_view import (
    PacingLevel,
    ScreenInfo,
    SlidePeek,
    choose_presenter_screen,
    current_peek,
    next_peek,
    pacing,
    private_notes,
)
from contracts.commands import COMMAND_BY_ID
from contracts.enums import BlankKind
from contracts.view_states import PresentationViewState
from ui import chrome

if TYPE_CHECKING:  # pragma: no cover
    from ui.main_window import MainWindow

_PACING_COLOR_KEY = {
    PacingLevel.NONE: "accent",
    PacingLevel.OK: "accent",
    PacingLevel.AMBER: "warning",
    PacingLevel.RED: "error",
}


class _Peek(QFrame):
    """A slide preview: still image when there is one, otherwise the title."""

    def __init__(self, heading: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("toolbarStrip")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 8)
        lay.setSpacing(4)
        self.lbl_heading = QLabel(heading, self)
        self.lbl_heading.setObjectName("crumbSection")
        lay.addWidget(self.lbl_heading)
        self.image = QLabel(self)
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setMinimumSize(160, 90)
        self.image.setWordWrap(True)
        lay.addWidget(self.image, 1)
        self.caption = QLabel("", self)
        self.caption.setObjectName("captionLabel")
        lay.addWidget(self.caption)

    def show_peek(self, peek: Optional[SlidePeek]) -> None:
        # The coordinator refreshes several times a second; only redo the work on a change.
        key = (peek, (self.image.width(), self.image.height()))
        if key == getattr(self, "_shown", None):
            return
        self._shown = key
        if peek is None:
            self.image.clear()
            self.image.setText("No slide")
            self.caption.setText("")
            return
        self.caption.setText(peek.caption + (f" — {peek.title}" if peek.title else ""))
        pix = QPixmap(peek.thumbnail_path) if peek.thumbnail_path and Path(peek.thumbnail_path).is_file() else QPixmap()
        if pix.isNull():
            self.image.setPixmap(QPixmap())
            self.image.setText(peek.title or peek.caption)
        else:
            self.image.setText("")
            self.image.setPixmap(
                pix.scaled(self.image.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )


class PresenterWindow(QWidget):
    prev_requested = Signal()
    next_requested = Signal()
    blank_requested = Signal()
    spotlight_requested = Signal()
    apply_cue_requested = Signal()

    def __init__(self, owner: Optional[QWidget] = None) -> None:
        super().__init__(owner, Qt.WindowType.Window)
        self.setObjectName("presenterWindow")
        self.setWindowTitle("Presenter View — ReplSlide")
        self.setAccessibleName("Presenter view")
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        peeks = QHBoxLayout()
        self.current = _Peek("CURRENT", self)
        self.next = _Peek("NEXT", self)
        peeks.addWidget(self.current, 3)
        peeks.addWidget(self.next, 2)
        root.addLayout(peeks, 3)

        mid = QHBoxLayout()
        self.notes = QTextBrowser(self)
        self.notes.setAccessibleName("Private notes for this slide")
        self.notes.setOpenLinks(False)
        mid.addWidget(self.notes, 3)

        clock = QVBoxLayout()
        self.lbl_elapsed = QLabel("Elapsed 00:00", self)
        self.lbl_elapsed.setObjectName("positionLabel")
        self.lbl_remaining = QLabel("", self)
        self.lbl_remaining.setObjectName("positionLabel")
        self.pacing_bar = QProgressBar(self)
        self.pacing_bar.setRange(0, 1000)
        self.pacing_bar.setTextVisible(False)
        self.pacing_bar.setAccessibleName("Pacing")
        clock.addWidget(self.lbl_elapsed)
        clock.addWidget(self.lbl_remaining)
        clock.addWidget(self.pacing_bar)
        clock.addStretch(1)
        mid.addLayout(clock, 1)
        root.addLayout(mid, 2)

        grid = QGridLayout()
        grid.setSpacing(8)
        self.btn_prev = self._big("Prev", "chevron-left", self.prev_requested)
        self.btn_next = self._big("Next", "chevron-right", self.next_requested, primary=True)
        self.btn_blank = self._big("Blank", "square-filled", self.blank_requested)
        self.btn_spot = self._big("Spotlight", "spotlight", self.spotlight_requested)
        self.btn_cue = self._big("Apply Cue", "check", self.apply_cue_requested)
        for col, b in enumerate((self.btn_prev, self.btn_next, self.btn_blank, self.btn_spot, self.btn_cue)):
            grid.addWidget(b, 0, col)
        root.addLayout(grid)
        self.pacing_level = PacingLevel.NONE

    def _big(self, text: str, icon: str, signal, *, primary: bool = False) -> QPushButton:
        b = QPushButton(text, self)
        b.setMinimumHeight(56)
        b.setAccessibleName(text)
        if primary:
            b.setObjectName("primaryButton")
        chrome.decorate(b, icon, role="on-accent" if primary else "text", size=20)
        b.clicked.connect(signal.emit)
        return b

    def set_key_router(self, router: Callable) -> None:
        self._key_router = router

    def keyPressEvent(self, event) -> None:
        router = getattr(self, "_key_router", None)
        if router is not None and router(event):
            event.accept()
            return
        super().keyPressEvent(event)

    def apply_state(self, st: PresentationViewState, notes_markdown: str, *, cue_available: bool = False) -> None:
        self.current.show_peek(current_peek(st))
        self.next.show_peek(next_peek(st))
        text = private_notes(notes_markdown, st) or "_No notes for this slide._"
        if text != getattr(self, "_notes_shown", None):  # keep the lecturer's scroll position
            self._notes_shown = text
            self.notes.setMarkdown(text)
        p = pacing(st.timer)
        self.lbl_elapsed.setText(f"Elapsed {format_clock(p.elapsed_s)}")
        if p.remaining_s is None:
            self.lbl_remaining.setText("No target length set")
            self.pacing_bar.setValue(0)
        else:
            over = p.remaining_s < 0
            self.lbl_remaining.setText(
                f"{'Over by' if over else 'Remaining'} {format_clock(abs(p.remaining_s))}"
            )
            self.pacing_bar.setValue(int(p.fraction * 1000))
        self._set_pacing_level(p.level)
        self.btn_blank.setText("Unblank" if st.blank is not BlankKind.NONE else "Blank")
        self.btn_cue.setEnabled(cue_available)

    def _set_pacing_level(self, level: PacingLevel) -> None:
        self.pacing_level = level
        color = chrome.current_colors().get(_PACING_COLOR_KEY[level])
        if color:
            pal = self.pacing_bar.palette()
            pal.setColor(QPalette.ColorRole.Highlight, QColor(color))
            self.pacing_bar.setPalette(pal)
        if self.pacing_bar.property("pacing") != level.value:
            self.pacing_bar.setProperty("pacing", level.value)
            # Re-polish so the [pacing="amber"/"red"] stylesheet rules take effect.
            self.pacing_bar.style().unpolish(self.pacing_bar)
            self.pacing_bar.style().polish(self.pacing_bar)
            self.pacing_bar.update()


def qt_screens() -> list[ScreenInfo]:
    primary = QGuiApplication.primaryScreen()
    out = []
    for scr in QGuiApplication.screens():
        g = scr.availableGeometry()
        out.append(ScreenInfo(scr.name(), scr is primary, (g.x(), g.y(), g.width(), g.height())))
    return out


class PresenterCoordinator(QObject):
    """Opens/closes the presenter window around Stage Mode and keeps it in sync."""

    def __init__(
        self,
        window: "MainWindow",
        *,
        screens: Callable[[], Sequence[ScreenInfo]] = qt_screens,
        stage_screen: Optional[Callable[[], Optional[str]]] = None,
    ) -> None:
        super().__init__(window)
        self._w = window
        self._screens = screens
        self._stage_screen = stage_screen or self._qt_stage_screen
        self.view = PresenterWindow(window)
        self.view.set_key_router(window._handle_routed_keypress)
        self.view.prev_requested.connect(lambda: window.execute_command("present.prev"))
        self.view.next_requested.connect(lambda: window.execute_command("present.next"))
        self.view.blank_requested.connect(self._toggle_blank)
        self.view.spotlight_requested.connect(lambda: window.execute_command("annot.spotlight_toggle"))
        self.view.apply_cue_requested.connect(lambda: window.execute_command("cue.apply"))
        window.stage_mode_window.installEventFilter(self)
        window.display_manager.screens_changed.connect(self.refresh_placement)
        window.controller.bus.subscribe(PresentationViewState, self._on_state)
        # The clock and pacing bar move even when no slide event is published (static decks).
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(lambda: self._on_state(self._w.controller.presentation.view_state()))

    def _toggle_blank(self) -> None:
        pres = self._w.controller.presentation
        current = pres.view_state().blank
        # set_blank toggles when given the active kind: unblank White with White, not Black.
        pres.set_blank(current if current is not BlankKind.NONE else BlankKind.BLACK)

    def _qt_stage_screen(self) -> Optional[str]:
        smw = self._w.stage_mode_window
        scr = smw.screen() if smw.isVisible() else None
        return scr.name() if scr is not None else None

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt naming
        if obj is self._w.stage_mode_window:
            if event.type() == QEvent.Type.Show:
                self.refresh_placement()
            elif event.type() in (QEvent.Type.Hide, QEvent.Type.Close):
                self.view.hide()
                self._tick.stop()
        return False

    def refresh_placement(self) -> None:
        """Show on the laptop screen while Stage Mode is on another one; hide otherwise."""
        if not self._w.stage_mode_window.isVisible():
            self.view.hide()
            return
        target = choose_presenter_screen(list(self._screens()), self._stage_screen())
        if target is None:
            self.view.hide()  # single display or projector unplugged: Stage Mode as today
            self._tick.stop()
            return
        x, y, w, h = target.geometry
        self.view.setGeometry(QRect(x, y, w, h))
        self._on_state(self._w.controller.presentation.view_state())
        if not self.view.isVisible():
            self.view.show()
            # Peeks are scaled to the label size, which is only known once the window is laid out.
            self.view.current._shown = None
            self.view.next._shown = None
            self._on_state(self._w.controller.presentation.view_state())
        self._tick.start()

    def _on_state(self, st: PresentationViewState) -> None:
        if not self.view.isVisible() and not self._w.stage_mode_window.isVisible():
            return
        try:
            notes = self._w.workbench.notes_view.text()
        except Exception:
            notes = ""
        self.view.apply_state(st, notes, cue_available="cue.apply" in COMMAND_BY_ID)
