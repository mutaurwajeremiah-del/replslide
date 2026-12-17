"""Dual-display Presenter Command Center (P1-2).

While F11 Stage Mode is on the projector, the laptop screen shows this window: current
and next slide/build, private notes for the slide, elapsed/remaining time with a pacing
bar, and large Prev / Next / Blank / Spotlight / Apply Cue buttons.

On a single display it never opens and Stage Mode behaves as before. If the projector is
unplugged during the show, the window closes and Stage Mode falls back to the remaining
screen (``MainWindow._on_screens_changed``).
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional, Sequence, Union

from PySide6.QtCore import QEvent, QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QFont, QGuiApplication, QPalette, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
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
from contracts.enums import BlankKind, SessionState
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
        # A screen reader otherwise announces just "image"; the description carries the slide.
        self.image.setAccessibleName(f"{heading.capitalize()} preview")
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
            self.image.setAccessibleDescription("No slide")
            self.caption.setText("")
            return
        self.caption.setText(peek.caption + (f" — {peek.title}" if peek.title else ""))
        self.image.setAccessibleDescription(self.caption.text())
        pix = QPixmap(peek.thumbnail_path) if peek.thumbnail_path and Path(peek.thumbnail_path).is_file() else QPixmap()
        if pix.isNull():
            self.image.setPixmap(QPixmap())
            self.image.setText(peek.title or peek.caption)
        else:
            self.image.setText("")
            self.image.setPixmap(
                pix.scaled(self.image.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )


SLIDES = "slides"  # this Presenter View: notes, timer and the slide controls
APP = "app"  # the whole app on the laptop: code, Run, Benchmark, Polls, with the slide preview
CODE = "code"  # full-screen code on the laptop (Code Focus): no terminal or preview

CONTROL_LABELS = {
    SLIDES: "Slides (Presenter View)",
    APP: "Whole app (code, run, polls…)",
    CODE: "Code only (full screen)",
}


class PresenterWindow(QWidget):
    prev_requested = Signal()
    next_requested = Signal()
    blank_requested = Signal()
    spotlight_requested = Signal()
    apply_cue_requested = Signal()
    annotate_requested = Signal()
    end_show_requested = Signal()
    control_mode_requested = Signal(str)  # SLIDES / APP / CODE: what the laptop controls
    join_slide_requested = Signal()  # Classroom Share: show / hide the QR join slide
    timer_toggle_requested = Signal()
    timer_reset_requested = Signal()
    target_duration_requested = Signal(int)

    def __init__(self, owner: Optional[QWidget] = None) -> None:
        super().__init__(owner, Qt.WindowType.Window)
        self.setObjectName("presenterWindow")
        self.setWindowTitle("Presenter View — ReplSlide")
        self.setAccessibleName("Presenter view")
        self._notes_px = 15
        self._end_armed = False
        self._end_arm_timer = QTimer(self)
        self._end_arm_timer.setSingleShot(True)
        self._end_arm_timer.setInterval(3000)
        self._end_arm_timer.timeout.connect(self._disarm_end)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        # Top bar (spec 2.9): elapsed timer + Pause/Reset, wall clock, conditional Pacing / Set target, Shows & Control.
        top_bar = QFrame(self)
        top_bar.setObjectName("toolbarStrip")
        tl = QHBoxLayout(top_bar)
        tl.setContentsMargins(10, 6, 10, 6)
        tl.setSpacing(8)
        self.lbl_elapsed = QLabel("Elapsed 00:00", top_bar)
        self.lbl_elapsed.setObjectName("positionLabel")
        tl.addWidget(self.lbl_elapsed)
        self.btn_timer_pause = QPushButton("Pause", top_bar)
        self.btn_timer_pause.setObjectName("ghostButton")
        self.btn_timer_pause.setAccessibleName("Pause or resume timer")
        self.btn_timer_pause.clicked.connect(self.timer_toggle_requested.emit)
        tl.addWidget(self.btn_timer_pause)
        self.btn_timer_reset = QPushButton("Reset", top_bar)
        self.btn_timer_reset.setObjectName("ghostButton")
        self.btn_timer_reset.setAccessibleName("Reset presenter timer")
        self.btn_timer_reset.clicked.connect(self.timer_reset_requested.emit)
        tl.addWidget(self.btn_timer_reset)

        self.lbl_wall_clock = QLabel(datetime.now().strftime("%H:%M"), top_bar)
        self.lbl_wall_clock.setObjectName("mutedLabel")
        self.lbl_wall_clock.setAccessibleName("Wall clock")
        tl.addWidget(self.lbl_wall_clock)

        self.lbl_remaining = QLabel("", top_bar)
        self.lbl_remaining.setObjectName("positionLabel")
        self.pacing_bar = QProgressBar(top_bar)
        self.pacing_bar.setRange(0, 1000)
        self.pacing_bar.setTextVisible(False)
        self.pacing_bar.setFixedWidth(140)
        self.pacing_bar.setAccessibleName("Pacing")
        self.btn_set_target = QPushButton("Set target", top_bar)
        self.btn_set_target.setObjectName("ghostButton")
        self.btn_set_target.setToolTip("Set target lecture duration for pacing bar")
        self.btn_set_target.clicked.connect(self._prompt_target_duration)
        self.lbl_remaining.hide()
        self.pacing_bar.hide()
        tl.addWidget(self.lbl_remaining)
        tl.addWidget(self.pacing_bar)
        tl.addWidget(self.btn_set_target)
        tl.addStretch(1)

        self.btn_source = QPushButton("Shows: Slides", top_bar)
        src_font = QFont(self.btn_source.font())
        src_font.setBold(False)
        self.btn_source.setFont(src_font)
        self.btn_source.setObjectName("outlineButton")
        self.btn_source.setAccessibleName("Projector shows")
        self.btn_source.setToolTip("What the projector shows (Ctrl+Alt+P for the next view)")
        tl.addWidget(self.btn_source)

        self.btn_control = QPushButton("Control: Slides", top_bar)
        self.btn_control.setObjectName("outlineButton")
        self.btn_control.setAccessibleName("What you control")
        self.btn_control.setToolTip(
            "Switch what your screen controls; the students keep seeing the projector view.\n"
            "Back to this view from the app: Ctrl+Alt+V or the Presenter View button."
        )
        self.control_menu = QMenu(self.btn_control)
        group = QActionGroup(self.control_menu)
        group.setExclusive(True)
        self.control_actions: dict[str, QAction] = {}
        for key, label in CONTROL_LABELS.items():
            act = self.control_menu.addAction(label)
            act.setCheckable(True)
            group.addAction(act)
            act.triggered.connect(lambda _c=False, k=key: self.control_mode_requested.emit(k))
            self.control_actions[key] = act
        self.control_actions[SLIDES].setChecked(True)
        self.btn_control.setMenu(self.control_menu)
        tl.addWidget(self.btn_control)
        root.addWidget(top_bar)

        # Main 62% / 38% layout: large current 16:9 slide left; next slide + zoomable speaker notes right.
        body = QHBoxLayout()
        body.setSpacing(12)
        self.current = _Peek("CURRENT SLIDE", self)
        body.addWidget(self.current, 62)

        right_col = QVBoxLayout()
        right_col.setSpacing(10)
        self.next = _Peek("NEXT SLIDE", self)
        right_col.addWidget(self.next, 2)

        notes_card = QFrame(self)
        notes_card.setObjectName("ribbonCard")
        ncl = QVBoxLayout(notes_card)
        ncl.setContentsMargins(10, 8, 10, 8)
        ncl.setSpacing(6)
        nh = QHBoxLayout()
        lbl_nh = QLabel("Speaker notes", notes_card)
        lbl_nh.setObjectName("crumbSection")
        nh.addWidget(lbl_nh)
        nh.addStretch(1)
        self.btn_notes_smaller = QPushButton("A−", notes_card)
        self.btn_notes_smaller.setObjectName("ghostButton")
        self.btn_notes_smaller.setAccessibleName("Decrease notes text size")
        self.btn_notes_smaller.clicked.connect(lambda: self._zoom_notes(-2))
        nh.addWidget(self.btn_notes_smaller)
        self.btn_notes_larger = QPushButton("A+", notes_card)
        self.btn_notes_larger.setObjectName("ghostButton")
        self.btn_notes_larger.setAccessibleName("Increase notes text size")
        self.btn_notes_larger.clicked.connect(lambda: self._zoom_notes(2))
        nh.addWidget(self.btn_notes_larger)
        ncl.addLayout(nh)

        self.notes = QTextBrowser(notes_card)
        self.notes.setAccessibleName("Private notes for this slide")
        self.notes.setOpenLinks(False)
        nf = QFont(self.notes.font())
        nf.setPixelSize(self._notes_px)
        self.notes.setFont(nf)
        ncl.addWidget(self.notes, 1)
        right_col.addWidget(notes_card, 3)
        body.addLayout(right_col, 38)
        root.addLayout(body, 1)

        # Grouped bottom control bar with far-right 2-click End Show confirmation.
        bot = QFrame(self)
        bot.setObjectName("toolbarStrip")
        bl = QHBoxLayout(bot)
        bl.setContentsMargins(10, 8, 10, 8)
        bl.setSpacing(8)
        self.btn_prev = self._big("Prev", "chevron-left", self.prev_requested)
        self.btn_next = self._big("Next", "chevron-right", self.next_requested, primary=True)
        bl.addWidget(self.btn_prev)
        bl.addWidget(self.btn_next)
        sep = QFrame(bot)
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setObjectName("ribbonSeparator")
        bl.addWidget(sep)
        self.btn_blank = self._big("Blank", "square-filled", self.blank_requested)
        self.btn_spot = self._big("Spotlight", "spotlight", self.spotlight_requested)
        self.btn_annot = self._big("Annotate", "highlighter", self.annotate_requested)
        self.btn_annot.setCheckable(True)
        self.btn_cue = self._big("Apply Cue", "check", self.apply_cue_requested)
        self.btn_join = QPushButton("Hide Join Slide", bot)
        self.btn_join.setMinimumHeight(44)
        self.btn_join.setAccessibleName("Show or hide the class join slide")
        self.btn_join.setToolTip("Classroom Share: show or hide the QR join slide on the projector (Ctrl+Alt+J)")
        self.btn_join.clicked.connect(self.join_slide_requested.emit)
        self.btn_join.hide()  # only while Classroom Share is on
        for b in (self.btn_blank, self.btn_spot, self.btn_annot, self.btn_cue, self.btn_join):
            bl.addWidget(b)
        bl.addStretch(1)
        self.btn_end = QPushButton("End Show", bot)
        self.btn_end.setMinimumHeight(44)
        self.btn_end.setAccessibleName("End Show")
        chrome.decorate(self.btn_end, "minimize", role="text", size=18)
        self.btn_end.setToolTip("Click twice within 3 s to end the presentation (Esc)")
        self.btn_end.clicked.connect(self._on_end_clicked)
        bl.addWidget(self.btn_end)
        root.addWidget(bot)
        self.pacing_level = PacingLevel.NONE

    def _big(self, text: str, icon: str, signal, *, primary: bool = False) -> QPushButton:
        b = QPushButton(text, self)
        b.setMinimumHeight(44)
        b.setAccessibleName(text)
        if primary:
            b.setObjectName("primaryButton")
        chrome.decorate(b, icon, role="on-accent" if primary else "text", size=18)
        b.clicked.connect(signal.emit)
        return b

    def _zoom_notes(self, delta: int) -> None:
        self._notes_px = max(11, min(28, self._notes_px + delta))
        nf = QFont(self.notes.font())
        nf.setPixelSize(self._notes_px)
        self.notes.setFont(nf)

    def _prompt_target_duration(self) -> None:
        mins, ok = QInputDialog.getInt(self, "Set target duration", "Target lecture length (minutes):", 50, 1, 240)
        if ok and mins > 0:
            self.target_duration_requested.emit(int(mins))

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        # Its own title bar: Minimise / Maximise were black on black with Windows' accent
        # title bars on, like the main window's (2.0.3 live check).
        from ui.studio_art import apply_windows_titlebar_theme, is_dark_colors

        apply_windows_titlebar_theme(self, is_dark_colors(chrome.current_colors()))

    def _on_end_clicked(self) -> None:
        if not self._end_armed:
            self._end_armed = True
            self.btn_end.setText("Confirm End Show")
            self.btn_end.setObjectName("dangerButton")
            self.btn_end.style().unpolish(self.btn_end)
            self.btn_end.style().polish(self.btn_end)
            self._end_arm_timer.start()
            return
        self._disarm_end()
        self.end_show_requested.emit()

    def _disarm_end(self) -> None:
        self._end_arm_timer.stop()
        if self._end_armed:
            self._end_armed = False
            self.btn_end.setText("End Show")
            self.btn_end.setObjectName("")
            self.btn_end.style().unpolish(self.btn_end)
            self.btn_end.style().polish(self.btn_end)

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
        self.lbl_wall_clock.setText(datetime.now().strftime("%H:%M"))
        self.btn_timer_pause.setText("Resume" if (not st.timer.running and p.elapsed_s > 0) else "Pause")
        if p.remaining_s is None:
            self.lbl_remaining.setText("No target length set")
            self.lbl_remaining.hide()
            self.pacing_bar.setValue(0)
            self.pacing_bar.hide()
            self.btn_set_target.show()
        else:
            over = p.remaining_s < 0
            self.lbl_remaining.setText(
                f"{'Over by' if over else 'Remaining'} {format_clock(abs(p.remaining_s))}"
            )
            self.pacing_bar.setValue(int(p.fraction * 1000))
            self.lbl_remaining.show()
            self.pacing_bar.show()
            self.btn_set_target.hide()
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


def fit_client_rect(target: QRect, frame: QRect, client: QRect) -> QRect:
    """Client geometry that puts the whole framed window (title bar and borders) inside
    ``target``. ``frame``/``client`` are the window's current frame and client rectangles;
    before the window has a frame they coincide and the target is used as it is."""
    left = max(0, client.x() - frame.x())
    top = max(0, client.y() - frame.y())
    right = max(0, frame.right() - client.right())
    bottom = max(0, frame.bottom() - client.bottom())
    return target.adjusted(left, top, -right, -bottom)


def qt_screens() -> list[ScreenInfo]:
    primary = QGuiApplication.primaryScreen()
    out = []
    for scr in QGuiApplication.screens():
        g = scr.availableGeometry()
        out.append(ScreenInfo(scr.name(), scr is primary, (g.x(), g.y(), g.width(), g.height())))
    return out


class PresenterControlBar(QWidget):
    """While the laptop controls the whole app or the code, this small bar stays on top of
    it: the way back to Presenter View, what the projector shows, and End Show. Without it
    "Code only" (full screen, no status bar) had no way out of the show (2.0.3)."""

    back_requested = Signal()
    end_show_requested = Signal()

    def __init__(self, owner: Optional[QWidget] = None) -> None:
        super().__init__(
            owner,
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setObjectName("presenterControlBar")
        self.setAccessibleName("Slide show controls")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        strip = QFrame(self)
        strip.setObjectName("toolbarStrip")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(strip)
        row = QHBoxLayout(strip)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(6)
        self.btn_back = QPushButton("Presenter View", strip)
        self.btn_back.setObjectName("primaryButton")
        self.btn_back.setAccessibleName("Back to the Presenter View")
        self.btn_back.setToolTip("Back to the Presenter View (Ctrl+Alt+V)")
        self.btn_back.clicked.connect(self.back_requested.emit)
        self.btn_source = QPushButton("Shows: Slides", strip)
        self.btn_source.setObjectName("outlineButton")
        self.btn_source.setAccessibleName("Projector shows")
        self.btn_end = QPushButton("End Show", strip)
        self.btn_end.setAccessibleName("End Show")
        self.btn_end.clicked.connect(self._on_end_clicked)
        for b in (self.btn_back, self.btn_source, self.btn_end):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # typing stays in the code
            row.addWidget(b)
        self._armed = False
        self._arm_timer = QTimer(self)
        self._arm_timer.setSingleShot(True)
        self._arm_timer.setInterval(4000)
        self._arm_timer.timeout.connect(self._disarm)
        self._drag_from = None  # grab point while the teacher drags the bar aside
        self.moved_by_hand = False
        strip.setCursor(Qt.CursorShape.SizeAllCursor)
        strip.setToolTip("Drag to move")

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_from = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._drag_from is not None:
            self.move(event.globalPosition().toPoint() - self._drag_from)
            self.moved_by_hand = True
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._drag_from = None
        super().mouseReleaseEvent(event)

    def _on_end_clicked(self) -> None:
        if not self._armed:  # two clicks, like Presenter View: a stray click never ends the show
            self._armed = True
            self.btn_end.setText("Confirm End Show")
            self._arm_timer.start()
            return
        self._disarm()
        self.end_show_requested.emit()

    def _disarm(self) -> None:
        self._arm_timer.stop()
        self._armed = False
        self.btn_end.setText("End Show")

    def place_on(self, area: QRect) -> None:
        """Top centre of the laptop's free area; where the teacher dragged it, once moved."""
        self.adjustSize()
        if self.moved_by_hand:
            return
        x = area.x() + (area.width() - self.width()) // 2
        self.move(x, area.y() + 6)


class PresenterCoordinator(QObject):
    """Opens/closes the presenter window around Stage Mode and keeps it in sync."""

    def __init__(
        self,
        window: "MainWindow",
        *,
        screens: Callable[[], Sequence[ScreenInfo]] = qt_screens,
        stage_screen: Optional[Callable[[], Optional[Union[str, ScreenInfo]]]] = None,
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
        self.view.annotate_requested.connect(self._toggle_annotation)
        self.view.end_show_requested.connect(
            getattr(window, "_end_show_from_presenter", window._exit_stage_mode)
        )
        self.view.control_mode_requested.connect(self.set_mode)
        self.view.join_slide_requested.connect(lambda: window.execute_command("share.join_slide"))
        self.view.timer_toggle_requested.connect(lambda: window.execute_command("present.timer_toggle"))
        self.view.timer_reset_requested.connect(window.controller.presentation.reset_timer)
        self.view.target_duration_requested.connect(self._set_target_duration)
        # One "Projector shows" menu, shared with the projector's pill.
        self.view.btn_source.setMenu(window.stage_mode_window.source_menu)
        self.control_bar = PresenterControlBar(window)
        self.control_bar.btn_source.setMenu(window.stage_mode_window.source_menu)
        self.control_bar.back_requested.connect(lambda: self.set_mode(SLIDES))
        self.control_bar.end_show_requested.connect(
            getattr(window, "_end_show_from_presenter", window._exit_stage_mode)
        )
        self._shown = False  # the projector is on another screen: controls are on the laptop
        self._present_single_screen = False
        self.mode = SLIDES
        self._target: Optional[QRect] = None  # the laptop's free area the view should fill
        window.stage_mode_window.installEventFilter(self)
        window.display_manager.screens_changed.connect(self.refresh_placement)
        window.controller.bus.subscribe(PresentationViewState, self._on_state)
        # The clock and pacing bar move even when no slide event is published (static decks).
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(lambda: self._on_state(self._w.controller.presentation.view_state()))

    def _set_target_duration(self, mins: int) -> None:
        self._w.controller.settings.set("presentation.timer_target_min", max(1, int(mins)))
        self._w._apply_all_settings_and_theme()

    def _toggle_blank(self) -> None:
        pres = self._w.controller.presentation
        current = pres.view_state().blank
        # set_blank toggles when given the active kind: unblank White with White, not Black.
        pres.set_blank(current if current is not BlankKind.NONE else BlankKind.BLACK)

    def _toggle_annotation(self) -> None:
        self._w._toggle_stage_mode_annotation()
        self._sync_pill_controls()

    def _sync_pill_controls(self) -> None:
        smw = self._w.stage_mode_window
        self.view.btn_annot.setChecked(smw.btn_annot.isChecked())
        self.view.btn_source.setText(smw.btn_source.text())
        self.control_bar.btn_source.setText(smw.btn_source.text())

    def _sync_control_bar(self) -> None:
        bar = self.control_bar
        if self._shown and self.mode != SLIDES:
            bar.btn_source.setText(self._w.stage_mode_window.btn_source.text())
            area = self._target
            if area is None:
                scr = self._w.screen() or QGuiApplication.primaryScreen()
                area = scr.availableGeometry() if scr is not None else QRect(0, 0, 1280, 720)
            bar.place_on(area)
            bar.show()
            bar.raise_()
        else:
            bar._disarm()
            bar.hide()

    @property
    def dual(self) -> bool:
        """The projector is on another screen, so the laptop holds every control."""
        return self._shown

    def set_mode(self, mode: str) -> None:
        """Choose what the laptop controls; the projector's picture does not change."""
        mode = mode if mode in CONTROL_LABELS else SLIDES
        self.mode = mode
        act = self.view.control_actions.get(mode)
        if act is not None and not act.isChecked():
            act.setChecked(True)
        w = self._w
        if mode == CODE:
            w.code_focus.enter()
        elif w.code_focus.active:
            w.code_focus.exit()  # back to Presenter View or the whole app leaves full-screen code
        self.refresh_placement()
        if mode != SLIDES and self._shown:
            w.raise_()
            w.activateWindow()
        elif mode == SLIDES and self.view.isVisible():
            self.view.raise_()
            self.view.activateWindow()

    def _set_shown(self, shown: bool) -> None:
        """Show or hide this window; while the projector is elsewhere it shows no pill."""
        show_view = shown and self.mode == SLIDES
        if show_view:
            if not self.view.isVisible():
                self.view.show()
                # Shown again after "Whole app": Windows keeps the title bar on screen by
                # pushing the window down, which clipped the bottom button row. Fit the
                # framed window (now that its frame is known) into the free area instead.
                self._place_view()
        else:
            self.view.hide()
            self.view._disarm_end()
            self._tick.stop()
        if shown != self._shown:
            self._shown = shown
            self._w.stage_mode_window.set_controls_elsewhere(shown)
        if not shown:
            if self.mode == CODE and self._w.code_focus.active:
                self._w.code_focus.exit()  # the show ended: no full-screen code left behind
            self.mode = SLIDES  # the next show opens on the Presenter View again
            self.view.control_actions[SLIDES].setChecked(True)
        self.view.btn_control.setText("Control: " + CONTROL_LABELS[self.mode].split(" (")[0])
        self._sync_control_bar()
        hook = getattr(self._w, "_on_presenter_control_changed", None)
        if callable(hook):
            hook(self._shown, self.mode)

    def _qt_stage_screen(self) -> Optional[ScreenInfo]:
        smw = self._w.stage_mode_window
        scr = smw.screen() if smw.isVisible() else None
        if scr is None:
            return None
        # Identify the screen by position, not name: a laptop panel and a projector often both
        # report "Generic PnP Monitor" (HP-002 / HPB-019).
        g = scr.availableGeometry()
        return ScreenInfo(scr.name(), scr is QGuiApplication.primaryScreen(),
                          (g.x(), g.y(), g.width(), g.height()))

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt naming
        if obj is self._w.stage_mode_window:
            if event.type() == QEvent.Type.Show:
                self.refresh_placement()
            elif event.type() in (QEvent.Type.Hide, QEvent.Type.Close):
                self._set_shown(False)
        return False

    def open_for_present(self) -> None:
        """Open Presenter View directly for a running show (even on a single display)."""
        self._present_single_screen = True
        self.mode = SLIDES
        act = self.view.control_actions.get(SLIDES)
        if act is not None and not act.isChecked():
            act.setChecked(True)
        self.refresh_placement()
        if self.view.isVisible():
            self.view.raise_()
            self.view.activateWindow()

    def refresh_placement(self) -> None:
        """Show on the laptop screen while Stage Mode is on another one, or on Present."""
        if not self._w.stage_mode_window.isVisible():
            st = self._w.controller.presentation.view_state()
            if self._present_single_screen and st.session_state is SessionState.RUNNING:
                screens = list(self._screens())
                primary = next((s for s in screens if s.is_primary), screens[0] if screens else None)
                if primary is not None:
                    x, y, w, h = primary.geometry
                    self._target = QRect(x, y, w, h)
                else:
                    scr = QGuiApplication.primaryScreen()
                    self._target = scr.availableGeometry() if scr is not None else QRect(0, 0, 1280, 720)
                self._place_view()
                if self.mode != SLIDES:
                    self._set_shown(True)
                    return
                self._on_state(st)
                if not self.view.isVisible():
                    self._set_shown(True)
                    self.view.current._shown = None
                    self.view.next._shown = None
                    self._on_state(st)
                self._tick.start()
                return
            self._present_single_screen = False
            self._set_shown(False)
            return
        self._present_single_screen = False
        target = choose_presenter_screen(list(self._screens()), self._stage_screen())
        if target is None:
            self._set_shown(False)  # single display or projector unplugged: pill on the projector
            return
        x, y, w, h = target.geometry
        self._target = QRect(x, y, w, h)
        self._place_view()
        if self.mode != SLIDES:
            self._set_shown(True)  # controls stay on the laptop; this view stays out of the way
            return
        self._on_state(self._w.controller.presentation.view_state())
        if not self.view.isVisible():
            self._set_shown(True)
            # Peeks are scaled to the label size, which is only known once the window is laid out.
            self.view.current._shown = None
            self.view.next._shown = None
            self._on_state(self._w.controller.presentation.view_state())
        self._tick.start()

    def _place_view(self) -> None:
        if self._target is None:
            return
        view = self.view
        rect = fit_client_rect(self._target, view.frameGeometry(), view.geometry()) if view.isVisible() else self._target
        if view.geometry() != rect:
            view.setGeometry(rect)

    def _on_state(self, st: PresentationViewState) -> None:
        if self._present_single_screen and st.session_state is not SessionState.RUNNING and not self._w.stage_mode_window.isVisible():
            self._present_single_screen = False
            self._set_shown(False)
            return
        if not self.view.isVisible() and not self._w.stage_mode_window.isVisible():
            return
        try:
            notes = self._w.workbench.notes_view.text()
        except Exception:
            notes = ""
        self.view.apply_state(st, notes, cue_available="cue.apply" in COMMAND_BY_ID)
        self._sync_pill_controls()
