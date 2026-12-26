"""Presenter View: the lecturer's own screen while the projector shows the class (v2.1).

While Stage Mode (F11) is on the projector, the laptop shows this window (Build File 3.1):

* the show bar (``ui.widgets.show_bar``): My screen, Students see with the scenes under More,
  Live, and End show, which asks first in the bar itself. The main window has the same bar at
  the same place while the laptop shows the whole app or the code;
* a banner when the projector drops ("Projector disconnected. Your screen is still working.");
* a live copy of the real projector window and, past a remembered splitter, the time, the
  private notes and what comes next;
* the lesson's slides and cues in one strip, then the teaching tools.

On a single display it never opens unless Present asks for it.
"""
from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Callable, Optional, Sequence, Union

from PySide6.QtCore import QByteArray, QEvent, QObject, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextFormat
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from application.classroom_share import ShareViewState
from application.cue_service import CueRow
from application.presenter_view import (
    PacingLevel,
    ScreenInfo,
    ShowSnapshot,
    badge_for,
    choose_presenter_screen,
    next_peek,
    pacing,
    parse_slide_jump,
    private_notes,
    slide_picture_peek,
    timer_readout,
)
from application.projector_layout import MIRROR_CODE, MIRROR_CODE_OUTPUT, normalize_source
from application.projector_names import output_name
from application.teaching_scenes import Scene, active_scene, load_scenes
from contracts.enums import BlankKind, RunState, SessionState, WorkbenchMode
from contracts.view_states import PresentationViewState, RunViewState, SlideSummary
from ui import chrome, motion
from ui.foreground import come_forward
from ui.labels import presenter as L
from ui.presenter_preview import StudentsSeePreview
from ui.widgets.glow import PRESENTER, SlideLight, install_backdrop, install_panel
from ui.widgets.mini_filmstrip import MiniFilmstrip
from ui.widgets.next_card import NextCard
from ui.widgets.notes_view import MathPreview
from ui.widgets.show_bar import BLANK, ShowBar

if TYPE_CHECKING:  # pragma: no cover
    from ui.main_window import MainWindow

SLIDES = "slides"  # this Presenter View: notes, timer and the slide controls
APP = "app"  # the whole app on the laptop: code, Run, Benchmark, Polls, with the slide preview
CODE = "code"  # full-screen code on the laptop (Code Focus): no terminal or preview

CONTROL_LABELS = dict(L.MY_SCREEN_CHOICES)
_SHORT_BELOW_H = 640  # 1366x768 at 150 %: smaller time, cards and margins leave the slide its room
_LEAD_LINE_MAX = 140  # a longer first paragraph of the notes is text, not the line to say


class _ToolBar(QFrame):
    """Buttons in a row; the words of the last ones go first when the row is too narrow."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("showTools")
        self.setFixedHeight(60)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(12, 12, 24, 12)
        self.row.setSpacing(6)
        self.foldable: list[QPushButton] = []

    def refit(self) -> None:
        self.row.setSpacing(6)
        for b in self.foldable:
            b.setText(b.property("fullText"))
            b.setProperty("iconOnly", False)
        for b in reversed(self.foldable):
            self.row.invalidate()
            if self.row.minimumSize().width() <= self.width():
                break
            b.setText("")
        else:
            self.row.invalidate()
            if self.row.minimumSize().width() > self.width():
                self.row.setSpacing(3)  # the smallest laptop screens

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self.refit()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(0, 60)


class PresenterWindow(QWidget):
    prev_requested = Signal()
    next_requested = Signal()
    spotlight_requested = Signal()
    apply_cue_requested = Signal()
    cue_requested = Signal(str)  # one cue, clicked in the strip
    annotate_requested = Signal()
    undo_ink_requested = Signal()
    clear_ink_requested = Signal()
    end_show_requested = Signal()
    back_to_slides_requested = Signal()
    show_on_laptop_requested = Signal()
    activity_requested = Signal(str)  # "poll" / "predict"
    jump_requested = Signal(int)
    command_requested = Signal(str)  # share.start, share.quiz, share.submissions, projector.code_*
    join_slide_requested = Signal()  # Classroom Share: show / hide the QR join slide
    timer_toggle_requested = Signal()
    timer_reset_requested = Signal()
    target_duration_requested = Signal(int)
    notes_font_changed = Signal(int)
    splitter_moved = Signal(str)  # base64 QSplitter state

    def __init__(self, owner: Optional[QWidget] = None, *, scenes: Sequence[Scene] = (),
                 light: Optional[SlideLight] = None) -> None:
        super().__init__(owner, Qt.WindowType.Window)
        self.setObjectName("presenterWindow")
        self.set_lesson("")
        self.setAccessibleName("Presenter view")
        self._notes_px = 16
        self._jump = ""
        self.short = False

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 4, 16, 16)
        root.setSpacing(16)
        self.show_bar = ShowBar(self, scenes=scenes)
        self.show_bar.command_requested.connect(self.command_requested.emit)
        self.show_bar.end_show_requested.connect(self.end_show_requested.emit)
        root.addWidget(self.show_bar)
        root.addWidget(self._build_banner())

        # -- what students see || the time, the notes and what comes next (remembered split)
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setObjectName("presenterSplit")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(24)
        self.preview = StudentsSeePreview(self.splitter)
        self.splitter.addWidget(self.preview)
        right = QWidget(self.splitter)
        rl = QVBoxLayout(right)
        rl.setContentsMargins(24, 0, 24, 0)
        rl.setSpacing(16)
        self._right = rl
        rl.addLayout(self._build_time(right))
        rl.addWidget(self._build_notes(right), 3)
        # Pause & Predict and the poll take the place of Next; the notes above stay visible.
        self.predict_host = QWidget(right)
        self.predict_host.setAccessibleName(L.ACTIVITIES["predict"])
        QVBoxLayout(self.predict_host).setContentsMargins(0, 0, 0, 0)
        self.predict_host.hide()
        rl.addWidget(self.predict_host, 4)
        self.next = NextCard(right)
        self.next.clicked.connect(self._on_next_card)
        rl.addWidget(self.next)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 60)
        self.splitter.setStretchFactor(1, 40)
        self.splitter.setSizes([782, 528])
        self.splitter.splitterMoved.connect(
            lambda *_a: self.splitter_moved.emit(bytes(self.splitter.saveState().toBase64()).decode("ascii"))
        )
        root.addWidget(self.splitter, 1)

        # -- the lesson's slides and cues, in the order they come
        self.strip_panel = QFrame(self)
        self.strip_panel.setObjectName("showStrip")
        spl = QVBoxLayout(self.strip_panel)
        spl.setContentsMargins(8, 10, 8, 10)
        self.strip = MiniFilmstrip(self.strip_panel, large=True)
        self.strip.slide_clicked.connect(self.jump_requested.emit)
        self.strip.cue_clicked.connect(self.cue_requested.emit)
        spl.addWidget(self.strip)
        root.addWidget(self.strip_panel)

        root.addWidget(self._build_tools())
        self.pacing_level = PacingLevel.NONE
        if light is not None:
            install_backdrop(self, light, lights=PRESENTER)
            for panel, radius in ((self.show_bar, 24), (self.strip_panel, 28), (self.tools_bar, 30)):
                install_panel(panel, light, radius=radius)

    # -- parts
    def _build_banner(self) -> QFrame:
        self.banner = QFrame(self)
        self.banner.setObjectName("bannerWarning")
        self.banner.setAccessibleName("Projector disconnected")
        bnl = QHBoxLayout(self.banner)
        bnl.setContentsMargins(18, 6, 8, 6)
        self.lbl_banner = QLabel(L.PROJECTOR_DISCONNECTED, self.banner)
        self.lbl_banner.setWordWrap(True)
        bnl.addWidget(self.lbl_banner, 1)
        self.btn_show_on_laptop = QPushButton(L.SHOW_ON_LAPTOP, self.banner)
        self.btn_show_on_laptop.setToolTip("Show what the projector showed full screen on this laptop")
        self.btn_show_on_laptop.clicked.connect(self.show_on_laptop_requested.emit)
        bnl.addWidget(self.btn_show_on_laptop)
        self.btn_banner_back_slides = QPushButton(L.BACK_TO_SLIDES, self.banner)
        self.btn_banner_back_slides.setToolTip("Slides go back on the projector as soon as it returns")
        self.btn_banner_back_slides.clicked.connect(self.back_to_slides_requested.emit)
        bnl.addWidget(self.btn_banner_back_slides)
        self.banner.hide()
        return self.banner

    def _build_time(self, parent: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)
        self.lbl_elapsed = QLabel("0:00", parent)
        self.lbl_elapsed.setObjectName("bigTime")
        self.lbl_elapsed.setAccessibleName("Elapsed time")
        motion.apply_tabular_digits(self.lbl_elapsed)
        row.addWidget(self.lbl_elapsed)
        beside = QVBoxLayout()
        beside.setSpacing(0)
        beside.addStretch(1)
        self.btn_set_target = QPushButton(L.SET_TARGET, parent)
        self.btn_set_target.setObjectName("timeTarget")
        self.btn_set_target.setAccessibleName("Target length")
        self.btn_set_target.setToolTip("Set how long the lecture lasts, to see the time that is left")
        self.btn_set_target.clicked.connect(self._prompt_target_duration)
        motion.apply_tabular_digits(self.btn_set_target)
        beside.addWidget(self.btn_set_target)
        small = QHBoxLayout()
        small.setSpacing(12)
        self.lbl_remaining = QLabel("", parent)
        self.lbl_remaining.setAccessibleName("Remaining time")
        self.lbl_wall_clock = QLabel("", parent)
        self.lbl_wall_clock.setAccessibleName("Wall clock")
        for lab in (self.lbl_remaining, self.lbl_wall_clock):
            lab.setObjectName("timeLine")
            motion.apply_tabular_digits(lab)
            small.addWidget(lab)
        small.addStretch(1)
        self.lbl_remaining.hide()
        beside.addLayout(small)
        beside.addStretch(1)
        row.addLayout(beside, 1)
        self.btn_notes_smaller = self._small("A−", "", "Smaller notes text", lambda: self._zoom_notes(-2))
        self.btn_notes_larger = self._small("A+", "", "Larger notes text", lambda: self._zoom_notes(2))
        self.btn_timer_pause = self._small("", "pause", "Pause or resume timer", self.timer_toggle_requested.emit)
        self.btn_timer_reset = self._small("", "rotate-ccw", "Reset presenter timer", self.timer_reset_requested.emit)
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        for b in (self.btn_notes_smaller, self.btn_notes_larger, self.btn_timer_pause, self.btn_timer_reset):
            buttons.addWidget(b)
        row.addLayout(buttons)
        return row

    def _small(self, text: str, icon: str, name: str, run: Callable[[], object]) -> QPushButton:
        b = QPushButton(text, self)
        b.setObjectName("roundButton")
        b.setAccessibleName(name)
        b.setToolTip(name)
        if icon:
            chrome.bind_icon(b, icon, size=16)
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        b.clicked.connect(lambda _c=False: run())
        return b

    def _build_notes(self, parent: QWidget) -> MathPreview:
        self.notes = MathPreview(parent)
        self.notes.setObjectName("presenterNotes")
        self._math: Callable[[], object] = lambda: None
        self.notes.setAccessibleName("Private notes for this slide")
        self.notes.setOpenLinks(False)
        self.notes.setFrameShape(QFrame.Shape.NoFrame)
        self.notes.viewport().setAutoFillBackground(False)
        self.notes.document().setDocumentMargin(0)
        self.notes.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.notes.setMinimumHeight(48)
        nf = QFont(self.notes.font())
        nf.setPixelSize(self._notes_px)
        self.notes.setFont(nf)
        return self.notes

    def _build_tools(self) -> _ToolBar:
        bot = _ToolBar(self)
        self.tools_bar = bot
        bl = bot.row
        self.btn_prev = self._tool(L.PREV, "chevron-left", self.prev_requested.emit, name="showBack", tip="Previous slide or build")
        self.btn_next = self._tool(L.NEXT, "chevron-right", self.next_requested.emit, name="primaryButton", tip="Next slide or build")
        bl.addWidget(self.btn_prev)
        bl.addWidget(self.btn_next)
        self.lbl_position = QLabel("", bot)
        self.lbl_position.setObjectName("mutedLabel")
        bl.addSpacing(6)
        bl.addWidget(self.lbl_position)
        self.lbl_jump = QLabel("", bot)
        self.lbl_jump.setObjectName("chipAccent")
        self.lbl_jump.setAccessibleName("Go to slide")
        self.lbl_jump.setToolTip(L.GO_TO_SLIDE_HINT)
        self.lbl_jump.hide()
        bl.addWidget(self.lbl_jump)
        self.btn_spot = self._tool(L.SPOTLIGHT, "sun", self.spotlight_requested.emit, checkable=True,
                                   tip="Light one part of the slide")
        self.btn_annot = self._tool(L.ANNOTATE, "highlighter", self.annotate_requested.emit, checkable=True,
                                    tip="Draw on what students see")
        self.btn_undo_ink = self._tool("", "undo", self.undo_ink_requested.emit, tip=L.UNDO_INK)
        self.btn_clear_ink = self._tool("", "eraser", self.clear_ink_requested.emit, tip=L.CLEAR_INK)
        self.activity_buttons: dict[str, QPushButton] = {}
        for key, icon, tip in (("poll", "bar-chart", "Ask the class a question; they answer on their phones"),
                               ("predict", "eye", "Students predict the output before you run the code")):
            b = self._tool(L.ACTIVITIES[key], icon, lambda k=key: self._ask_activity(k), checkable=True, tip=tip)
            self.activity_buttons[key] = b
        self.btn_poll, self.btn_predict = self.activity_buttons["poll"], self.activity_buttons["predict"]
        commands = (
            ("btn_quiz", L.QUIZ, "list-checks", "share.quiz", "Class quiz: several questions, answered on phones"),
            ("btn_student_code", L.STUDENT_CODE, "code", "share.submissions", "Code the students sent in from their phones"),
            ("btn_phone_remote", L.PHONE_REMOTE, "smartphone", "share.remote", "Change slides from your own phone"),
        )
        for attr, text, icon, command, tip in commands:
            setattr(self, attr, self._tool(text, icon, lambda c=command: self.command_requested.emit(c), tip=tip))
        tools = (self.btn_spot, self.btn_annot, self.btn_undo_ink, self.btn_clear_ink, self.btn_poll, self.btn_predict,
                 self.btn_quiz, self.btn_student_code, self.btn_phone_remote)
        bl.addSpacing(6)
        for b in tools:
            bl.addWidget(b)
        bl.addStretch(1)
        self.btn_join = self._tool("", "link", self.join_slide_requested.emit, checkable=True,
                                   tip="Join slide: show or hide the QR code on the projector (Ctrl+Alt+J)")
        self.btn_join.setAccessibleName("Show or hide the class join slide")
        self.btn_join.hide()  # only while Classroom Share is on
        bl.addWidget(self.btn_join)
        self.btn_share = self._tool(L.START_SHARING, "", lambda: self.command_requested.emit("share.start"),
                                    tip="Share with the class: students join on their phones with the QR code or the PIN")
        bl.addWidget(self.btn_share)
        bot.foldable = [b for b in (self.btn_prev, *tools) if b.text()]
        return bot

    def _tool(self, text: str, icon: str, run: Callable[[], object], *, checkable: bool = False, name: str = "showTool",
              tip: str = "") -> QPushButton:
        b = QPushButton(text.replace("&", "&&"), self)
        b.setObjectName(name)
        b.setAccessibleName(text or tip)
        b.setToolTip(tip or text)
        b.setCheckable(checkable)
        b.setProperty("fullText", b.text())
        if icon:
            chrome.bind_icon(b, icon, role="on-accent" if name == "primaryButton" else "text", size=16)
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        # Pressed state follows the real screens, not the click.
        b.clicked.connect(lambda _c=False: (checkable and b.setChecked(not b.isChecked()), run()))
        return b

    def _ask_activity(self, key: str) -> None:
        self.activity_requested.emit(key)

    def _on_next_card(self) -> None:
        (self.apply_cue_requested if self.next.cue else self.next_requested).emit()

    def set_lesson(self, name: str) -> None:
        self.setWindowTitle(f"Presenter View: {name}" if name else "Presenter View")

    # -- small screens
    def fit_into(self, rect: QRect) -> None:
        """Place the window in ``rect`` (the laptop's free area). The short layout is chosen
        from the target first: a window cannot be resized below its minimum size, so it would
        never get small enough to switch by itself."""
        self._set_short(rect.height() < _SHORT_BELOW_H)
        self.setGeometry(rect)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._set_short(self.height() < _SHORT_BELOW_H)

    def _set_short(self, on: bool) -> None:
        if on == self.short:
            return
        self.short = on
        gap = 8 if on else 16
        self.layout().setSpacing(gap)
        self.layout().setContentsMargins(gap, 4, gap, gap)
        self._right.setSpacing(gap)
        self.strip.set_large(not on)
        self.next.set_small(on)
        self.lbl_elapsed.setProperty("short", on)
        chrome.repolish((self.lbl_elapsed,))

    # -- notes and split
    def set_math_renderer(self, renderer: Callable[[], object]) -> None:
        """The formula renderer of the Notes pane (None when maths typesetting is off)."""
        self._math = renderer

    def _show_notes(self, text: str) -> None:
        renderer = self._math()
        colors = chrome.current_colors()
        color = colors.get("text", "")
        shown = (text, self._notes_px, color, renderer is not None)
        if shown == getattr(self, "_notes_shown", None):  # keep the lecturer's scroll position
            return
        self._notes_shown = shown
        if self.notes.show_markdown(text, renderer, color) is None:
            self.notes.show_plain(text)
        self._lift_first_line(QColor(colors.get("text", "white")), QColor(colors.get("text-muted", "gray")))

    def _lift_first_line(self, strong: QColor, quiet: QColor) -> None:
        """The line to say is large and bright; the rest is there for a glance."""
        cur = QTextCursor(self.notes.document())
        cur.select(QTextCursor.SelectionType.Document)
        plain = QTextCharFormat()
        plain.setForeground(quiet)
        cur.mergeCharFormat(plain)
        room = QTextBlockFormat()
        room.setBottomMargin(12)
        room.setLineHeight(130.0, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        cur.mergeBlockFormat(room)
        first = self.notes.document().firstBlock()
        if 0 < len(first.text()) <= _LEAD_LINE_MAX:
            cur = QTextCursor(first)
            cur.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            lead = QTextCharFormat()
            lead.setProperty(QTextFormat.Property.FontPixelSize, round(self._notes_px * 1.375))
            lead.setFontWeight(QFont.Weight.Medium)
            lead.setForeground(strong)
            cur.mergeCharFormat(lead)
            room.setLineHeight(112.0, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            cur.mergeBlockFormat(room)

    def _zoom_notes(self, delta: int) -> None:
        self.set_notes_px(self._notes_px + delta)
        self.notes_font_changed.emit(self._notes_px)

    def set_notes_px(self, px: int) -> None:
        self._notes_px = max(11, min(28, int(px)))
        nf = QFont(self.notes.font())
        nf.setPixelSize(self._notes_px)
        self.notes.setFont(nf)
        shown = getattr(self, "_notes_shown", None)
        if shown is not None:
            self._show_notes(shown[0])  # formulas are pictures: draw them at the new size

    def restore_splitter(self, state_b64: str) -> bool:
        if not state_b64:
            return False
        return self.splitter.restoreState(QByteArray.fromBase64(state_b64.encode("ascii")))

    def _prompt_target_duration(self) -> None:
        mins, ok = QInputDialog.getInt(self, "Set target length", "Target lecture length (minutes):", 50, 1, 240)
        if ok and mins > 0:
            self.target_duration_requested.emit(int(mins))

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        # Its own title bar: Minimise / Maximise were black on black with Windows' accent
        # title bars on, like the main window's (2.0.3 live check).
        from ui.studio_art import apply_windows_titlebar_theme, is_dark_colors

        apply_windows_titlebar_theme(self, is_dark_colors(chrome.current_colors()))

    # -- End show: asked in the bar at the top; nothing expires
    @property
    def asking_end(self) -> bool:
        return self.show_bar.asking_end

    def ask_end(self) -> None:
        self.show_bar.ask_end()

    def keep_presenting(self) -> None:
        self.show_bar.keep_presenting()

    # -- keys: Esc asks before ending; digits + Enter jump to a slide
    def set_key_router(self, router: Callable) -> None:
        self._key_router = router

    def set_ink_armed(self, armed: Callable[[], bool]) -> None:
        self._ink_armed = armed

    def set_pen_down(self, put_down: Callable[[], bool]) -> None:
        """``put_down`` puts the pen or Spotlight away; True when there was one."""
        self._put_pen_down = put_down

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        key = event.key()
        if self.asking_end:
            if key == Qt.Key.Key_Escape:
                self.keep_presenting()
                event.accept()
                return
            super().keyPressEvent(event)  # Enter / Space press the focused Keep presenting
            return
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        ink = getattr(self, "_ink_armed", lambda: False)()
        text = event.text()
        if not mods and text.isdigit() and len(text) == 1 and not ink:
            self.set_jump(self._jump + text)
            event.accept()
            return
        if self._jump:
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                typed, self._jump = self._jump, ""
                self.set_jump("")
                self.jump_requested.emit(int(typed))
                event.accept()
                return
            if key == Qt.Key.Key_Backspace:
                self.set_jump(self._jump[:-1])
                event.accept()
                return
            if key == Qt.Key.Key_Escape:
                self.set_jump("")
                event.accept()
                return
        if key == Qt.Key.Key_Escape and not mods:
            if getattr(self, "_put_pen_down", lambda: False)():
                event.accept()
                return
            self.ask_end()  # PowerPoint ends on Esc; here Esc only asks
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not mods:
            event.accept()  # Enter never fires a cue or anything else
            return
        router = getattr(self, "_key_router", None)
        if router is not None and router(event):
            event.accept()
            return
        super().keyPressEvent(event)

    def set_jump(self, typed: str) -> None:
        self._jump = typed[-4:]
        self.lbl_jump.setText(f"Go to slide {self._jump}" if self._jump else "")
        self.lbl_jump.setVisible(bool(self._jump))
        self.lbl_position.setVisible(not self._jump and bool(self.lbl_position.text()))
        self.tools_bar.refit()

    # -- state
    def apply_state(self, st: PresentationViewState, notes_markdown: str, *, cue_text: Optional[str] = None,
                    cues: Sequence[CueRow] = ()) -> None:
        self.next.show_peek(next_peek(st))
        self.next.set_cue(cue_text)
        self.strip.set_slides(st.slides or tuple(SlideSummary(i, "") for i in range(1, st.slide_count + 1)), st.slide_index)
        self.strip.set_cues(cues)
        position = L.slide_position_short(st.slide_index, st.slide_count) if st.slide_count else ""
        if position != self.lbl_position.text():
            full = L.slide_position(st.slide_index, st.slide_count) if position else ""
            self.lbl_position.setText(position)
            self.lbl_position.setAccessibleName(full)
            self.lbl_position.setToolTip(full)
            self.lbl_position.setVisible(bool(position) and not self._jump)
            self.tools_bar.refit()
        text = private_notes(notes_markdown, st) or "_No notes for this slide._"
        self._show_notes(text)
        r = timer_readout(st.timer)
        self.lbl_elapsed.setText(r.elapsed)
        self.lbl_wall_clock.setText(f"{L.NOW} {datetime.now():%H:%M}")
        p = pacing(st.timer)
        paused = not st.timer.running and p.elapsed_s > 0
        if paused is not getattr(self, "_paused", None):
            self._paused = paused
            chrome.set_icon_name(self.btn_timer_pause, "play" if paused else "pause")
            self.btn_timer_pause.setToolTip("Start the timer again" if paused else "Pause the timer")
        left = r.remaining is not None
        self.btn_set_target.setText(f"of {r.target}" if left else L.SET_TARGET)
        self.lbl_remaining.setText((f"{L.OVER_BY} {r.remaining}" if r.over else f"{r.remaining} left") if left else "")
        self.lbl_remaining.setVisible(left)
        self._set_pacing_level(p.level)

    @staticmethod
    def _set_checked(button: QPushButton, on: bool) -> None:
        if button.isChecked() != on:
            button.blockSignals(True)
            button.setChecked(on)
            button.blockSignals(False)

    def set_tool_states(self, *, spotlight: bool, annotate: bool) -> None:
        self._set_checked(self.btn_spot, spotlight)
        self._set_checked(self.btn_annot, annotate)

    def set_activity(self, key: Optional[str]) -> None:
        for k, b in self.activity_buttons.items():
            self._set_checked(b, k == key)

    def release_activity(self, panel: QWidget) -> None:
        """Put Next up back, if it is this panel that took its place."""
        if panel.parent() is self.predict_host and not panel.isHidden():
            self.host_activity(None)

    def host_activity(self, panel: Optional[QWidget]) -> None:
        """Show the poll's or Pause & Predict's panel in place of Next up (None puts Next up back)."""
        lay = self.predict_host.layout()
        while lay.count():
            w = lay.takeAt(0).widget()
            if w is not None and w is not panel:
                w.hide()
        if panel is not None:
            panel.setParent(self.predict_host)
            lay.addWidget(panel)
            panel.show()
        self.predict_host.setVisible(panel is not None)
        self.next.setVisible(panel is None)

    def set_disconnected(self, on: bool) -> None:
        self.banner.setVisible(on)

    def set_sharing(self, phones: Optional[int]) -> None:
        self.btn_share.setText(L.START_SHARING if phones is None else L.sharing(phones))
        self.tools_bar.refit()

    def _set_pacing_level(self, level: PacingLevel) -> None:
        self.pacing_level = level
        if self.lbl_remaining.property("pacing") != level.value:
            self.lbl_remaining.setProperty("pacing", level.value)
            chrome.repolish((self.lbl_remaining,))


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


def _qt_output_names() -> dict[str, str]:
    from ui.display_outputs import screen_output_names

    return screen_output_names()


class PresenterCoordinator(QObject):
    """Opens/closes the Presenter View around Stage Mode and keeps it in sync."""

    def __init__(
        self,
        window: "MainWindow",
        *,
        screens: Callable[[], Sequence[ScreenInfo]] = qt_screens,
        stage_screen: Optional[Callable[[], Optional[Union[str, ScreenInfo]]]] = None,
        output_names: Callable[[], dict[str, str]] = _qt_output_names,
    ) -> None:
        super().__init__(window)
        self._w = window
        self._screens = screens
        self._stage_screen = stage_screen or self._qt_stage_screen
        self._output_names_fn = output_names
        self._output_names: dict[str, str] = {}
        self.scenes = load_scenes()
        settings = window.controller.settings
        self.view = PresenterWindow(window, scenes=self.scenes, light=getattr(window, "slide_light", None))
        self.view.set_key_router(window._handle_routed_keypress)
        self.view.set_ink_armed(lambda: bool(getattr(self._w._stage_mode_overlay(), "armed", False)))
        self.view.set_pen_down(self._put_pen_down)
        self.view.set_math_renderer(lambda: window.workbench.notes_view.math_renderer)
        self.view.command_requested.connect(lambda cid: window.execute_command(cid))
        self.view.set_notes_px(int(settings.get("presenter.notes_font_px") or 16))
        self.view.restore_splitter(str(settings.get("presenter.splitter_state") or ""))
        self.view.notes_font_changed.connect(lambda px: settings.set("presenter.notes_font_px", int(px)))
        self.view.splitter_moved.connect(lambda s: settings.set("presenter.splitter_state", s))
        self.view.prev_requested.connect(lambda: window.execute_command("present.prev"))
        self.view.next_requested.connect(lambda: window.execute_command("present.next"))
        self.view.spotlight_requested.connect(self._toggle_spotlight)
        self.view.apply_cue_requested.connect(lambda: window.execute_command("cue.apply"))
        self.view.cue_requested.connect(lambda cue_id: window.cue_ui.apply_from_strip(cue_id))
        self.view.annotate_requested.connect(self._toggle_annotation)
        self.view.undo_ink_requested.connect(lambda: self._w._stage_mode_overlay().undo_last_mark())
        self.view.clear_ink_requested.connect(lambda: self._w._stage_mode_overlay().clear_all())
        self.view.end_show_requested.connect(
            getattr(window, "_end_show_from_presenter", window._exit_stage_mode)
        )
        self.view.back_to_slides_requested.connect(self.back_to_slides)
        self.view.show_on_laptop_requested.connect(self.show_on_laptop)
        self.view.show_bar.my_screen_chosen.connect(self.set_mode)
        self.view.show_bar.view_chosen.connect(self.choose_view)
        self.view.show_bar.scene_requested.connect(self.apply_scene)
        self.view.activity_requested.connect(self._on_activity)
        self.view.jump_requested.connect(self.jump_to)
        self.view.join_slide_requested.connect(lambda: window.execute_command("share.join_slide"))
        self.view.timer_toggle_requested.connect(lambda: window.execute_command("present.timer_toggle"))
        self.view.timer_reset_requested.connect(window.controller.presentation.reset_timer)
        self.view.target_duration_requested.connect(self._set_target_duration)
        smw = window.stage_mode_window
        self.view.preview.set_sources(
            smw,
            getattr(smw, "_ink_window", None),
            live=lambda: smw.projector_layout.slides and smw._live_show_running(),
            blanked=lambda: smw.canvas._state.blank is not BlankKind.NONE,
            slide_picture=self._slide_picture,
        )
        self.view.preview.set_covers(
            lambda: (
                getattr(getattr(window, "predict_ui", None), "card", None),
                getattr(getattr(window, "polls_ui", None), "card", None),
                getattr(getattr(window, "share_ui", None), "join", None),
            )
        )
        smw.source_chosen.connect(lambda _k: QTimer.singleShot(0, self, self.sync_header))
        self._covers = [
            (label, getattr(getattr(window, owner, None), attr, None))
            for label, owner, attr in ((L.JOIN_SLIDE_SHOWN, "share_ui", "join"), (L.ACTIVITIES["predict"], "predict_ui", "card"),
                                       (L.ACTIVITIES["poll"], "polls_ui", "card"))
        ]
        for _label, cover in self._covers:
            if cover is not None:
                cover.installEventFilter(self)
        self._running = False
        self._before_blank = ""  # the view that "Blank" replaced
        self._shown = False  # the projector is on another screen: controls are on the laptop
        self._present_single_screen = False
        self.mode = SLIDES
        self._target: Optional[QRect] = None  # the laptop's free area the view should fill
        self.disconnected = False  # the projector dropped mid-show; the view stays up
        self.snapshot: Optional[ShowSnapshot] = None
        self._activity: Callable[[], Optional[str]] = lambda: None
        smw.installEventFilter(self)
        window.display_manager.screens_changed.connect(self._on_screens_changed)
        window.controller.bus.subscribe(PresentationViewState, self._on_state)
        window.controller.bus.subscribe(RunViewState, self._on_run)
        window.controller.bus.subscribe(ShareViewState, self._on_share)
        self._on_share(window.controller.share.view_state())
        # The clock and pacing bar move even when no slide event is published (static decks).
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(lambda: self._on_state(self._w.controller.presentation.view_state()))

    # -- names
    def _refresh_output_names(self) -> None:
        try:
            self._output_names = dict(self._output_names_fn())
        except Exception:  # noqa: BLE001 - names are a nicety; never break the show
            self._output_names = {}

    def projector_output(self) -> str:
        """The projector's name by its connector ("HDMI-1"); never "Primary"."""
        stage = self._stage_screen()
        if stage is None:
            return ""
        device = stage.name if isinstance(stage, ScreenInfo) else str(stage)
        if not self._output_names:
            self._refresh_output_names()
        return output_name(self._output_names, device)

    def _slide_picture(self) -> str:
        peek = slide_picture_peek(self._w.controller.presentation.view_state())
        return peek.thumbnail_path if peek is not None else ""

    def _set_target_duration(self, mins: int) -> None:
        self._w.controller.settings.set("presentation.timer_target_min", max(1, int(mins)))
        self._w._apply_all_settings_and_theme()

    # -- teaching tools
    def _toggle_blank(self) -> None:
        pres = self._w.controller.presentation
        current = pres.view_state().blank
        # set_blank toggles when given the active kind: unblank White with White, not Black.
        pres.set_blank(current if current is not BlankKind.NONE else BlankKind.BLACK)
        self.sync_header()

    def _toggle_spotlight(self) -> None:
        self._w.execute_command("annot.spotlight_toggle")
        self.sync_header()

    def _toggle_annotation(self) -> None:
        self._w._toggle_stage_mode_annotation()
        self._sync_pill_controls()

    def _put_pen_down(self) -> bool:
        ov = self._w._stage_mode_overlay()
        spotlight = ov.spotlight_view_state().active
        if not ov.armed and not spotlight:
            return False
        if ov.armed:
            self._toggle_annotation()
        if spotlight:
            ov.set_spotlight_active(False)
        self.sync_header()
        return True

    def _on_run(self, st: RunViewState) -> None:
        running = st.state in (RunState.COMPILING, RunState.RUNNING, RunState.STOPPING)
        if running != self._running:
            self._running = running
            self.sync_header()

    def _on_share(self, st: ShareViewState) -> None:
        self.view.set_sharing(st.devices if st.active else None)

    def _students_see(self) -> str:
        return self._seen()[0]

    def _seen(self) -> tuple[str, str]:
        """What the room really sees, in words and as a view of the bar ("" when something else
        covers it): a join slide, card or blank screen hides the chosen view."""
        smw = self._w.stage_mode_window
        lay = smw.projector_layout
        chosen = L.STUDENTS_SEE_CHOICES.get(lay.source, lay.source)
        if self.disconnected:
            return chosen, lay.source  # what they get as soon as it is back
        if not smw.isVisible():
            return L.NO_PROJECTOR, ""
        for label, cover in self._covers:
            if cover is not None and cover.isVisible():
                return label, ""
        if lay.slides and lay.mirror is None and smw.canvas._state.blank is not BlankKind.NONE:
            return L.BLANK_SHOWN, BLANK
        return chosen, lay.source

    def _sync_pill_controls(self) -> None:
        self.sync_header()

    def _cue_text(self) -> Optional[str]:
        cues = getattr(self._w.controller, "cues", None)
        offer = cues.pending if cues is not None else None  # a property
        if offer is None or not offer.cues:
            return None
        return offer.cues[0].describe()

    def set_activity_source(self, current: Callable[[], Optional[str]]) -> None:
        """Polls / Pause & Predict report which activity runs, for the pressed state."""
        self._activity = current

    def _on_activity(self, key: str) -> None:
        hook = getattr(self._w, "_presenter_activity", None)
        if callable(hook):
            hook(key)
        self.sync_header()

    def sync_header(self) -> None:
        """Everything in the header that says what each screen shows, in words."""
        w, view = self._w, self.view
        smw = w.stage_mode_window
        chosen = normalize_source(w.controller.settings.get("display.projector_source"))
        lay = smw.projector_layout
        seen, key = self._seen()
        badge = badge_for(chosen)
        live = smw.isVisible() and not self.disconnected
        told = dict(
            mode=self.mode, seen=seen, view=key, scene=active_scene(self.scenes, chosen, self.mode), live=live,
            output=self.projector_output() if live else "", running=self._running, following=badge == "following",
            code=smw.isVisible() and lay.mirror in (MIRROR_CODE, MIRROR_CODE_OUTPUT),
        )
        for bar in (view.show_bar, getattr(w, "show_bar", None)):
            if bar is not None:
                bar.apply(**told)
        view.preview.set_badge(badge)
        output = self.projector_output() if (self._shown and smw.isVisible()) or self.disconnected else ""
        stage = getattr(w, "stage", None)  # A12: the Stage header says Preview or LIVE on Projector
        if stage is not None and hasattr(stage, "set_projection"):
            stage.set_projection((self.projector_output() or "") if smw.isVisible() and not self.disconnected else None)
        view.preview.set_heading(output)
        view.set_disconnected(self.disconnected)
        view.set_activity(self._activity())
        ov = w._stage_mode_overlay()
        view.set_tool_states(
            spotlight=bool(getattr(getattr(ov, "spotlight_machine", None), "active", False)),
            annotate=bool(getattr(ov, "armed", False)),
        )

    def _sync_control_bar(self) -> None:
        """The main window shows the same bar while the laptop shows the app or the code."""
        host = getattr(self._w, "show_bar_row", None)
        if host is None:
            return
        on = self._shown and self.mode != SLIDES
        if not on:
            self._w.show_bar.keep_presenting()
        self._w.show_bar.set_run_visible(self.mode == CODE)
        host.setVisible(on)
        self._w.btn_present.setVisible(not on)  # the bar has End show
        self._w.stage.set_live_said_above(on)

    @property
    def dual(self) -> bool:
        """The projector is on another screen, so the laptop holds every control."""
        return self._shown

    # -- actions
    def back_to_slides(self) -> None:
        """Slides on the projector now, whatever it showed (Ctrl+Alt+S)."""
        self.choose_view("slides")

    def choose_view(self, key: str) -> None:
        """Put this view on the projector; my own screen stays as it is. While the projector is
        lost, it is what the room gets as soon as it comes back."""
        w = self._w
        blank = w.controller.presentation.view_state().blank is not BlankKind.NONE
        now = normalize_source(w.controller.settings.get("display.projector_source"))
        if self.disconnected:
            if key != BLANK:
                w.controller.settings.set("display.projector_source", key)
                if self.snapshot is not None:
                    self.snapshot = ShowSnapshot(key, self.snapshot.mode, self.snapshot.slide, self.snapshot.step)
        elif key != BLANK:
            if blank:
                self._toggle_blank()
            self._before_blank = ""
            w._set_projector_source(key)
        elif blank and self._seen()[1] == BLANK:  # pressed again: back to what was there
            self._toggle_blank()
            if self._before_blank:
                w._set_projector_source(self._before_blank)
            self._before_blank = ""
        else:
            if now != "slides":  # only the slides can go blank, so they come first
                self._before_blank = now
                w._set_projector_source("slides")
            if not blank:
                self._toggle_blank()
        self.sync_header()

    def jump_to(self, slide: int) -> None:
        st = self._w.controller.presentation.view_state()
        target = parse_slide_jump(str(slide), st.slide_count)
        if target is not None:
            self._w.controller.presentation.goto_slide(target)

    def apply_scene(self, scene_id: str) -> None:
        scene = next((s for s in self.scenes if s.id == scene_id), None)
        if scene is None:
            return
        if scene.projector == "whiteboard":
            self._w.workbench.set_mode(WorkbenchMode.BOARD)  # the lecturer draws here
        self._w._set_projector_source(scene.projector)
        self.set_mode(scene.laptop)
        self.sync_header()

    def set_mode(self, mode: str) -> None:
        """Choose what the laptop shows; the projector's picture does not change."""
        mode = mode if mode in CONTROL_LABELS else SLIDES
        self._w.hold_projector_view()
        self.mode = mode
        w = self._w
        if mode == CODE:
            w.code_focus.enter(for_show=True)
        elif w.code_focus.active:
            w.code_focus.exit()  # back to Presenter View or the whole app leaves full-screen code
        self.refresh_placement()
        if mode != SLIDES and self._shown:
            w.raise_()
            come_forward(w)
        elif mode == SLIDES and self.view.isVisible():
            self.view.raise_()
            come_forward(self.view)
        self.sync_header()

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
            self.view.keep_presenting()  # the show ended elsewhere: no question left open
            if shown:
                self._tick.start()  # the clock of the bar beside the app
            else:
                self._tick.stop()
        if shown != self._shown:
            self._shown = shown
            self._w.stage_mode_window.set_controls_elsewhere(shown)
        if not shown:
            if self.mode == CODE and self._w.code_focus.active:
                self._w.code_focus.exit()  # the show ended: no full-screen code left behind
            self.mode = SLIDES  # the next show opens on the Presenter View again
            self._before_blank = ""
        self._sync_control_bar()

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
            elif event.type() in (QEvent.Type.Hide, QEvent.Type.Close) and not self.disconnected:
                self._set_shown(False)
                QTimer.singleShot(0, self, self.sync_header)  # A12: the Stage is a preview again
        elif event.type() in (QEvent.Type.Show, QEvent.Type.Hide) and any(obj is c for _l, c in self._covers):
            QTimer.singleShot(0, self, self.sync_header)
        return False

    def open_for_present(self) -> None:
        """Open Presenter View directly for a running show (even on a single display)."""
        self._present_single_screen = True
        self.mode = SLIDES
        self.refresh_placement()
        if self.view.isVisible():
            self.view.raise_()
            come_forward(self.view)

    # -- projector lost and found (Build File 3.1.4)
    def _on_screens_changed(self) -> None:
        self._refresh_output_names()
        self.refresh_placement()

    def _laptop_rect(self) -> QRect:
        screens = list(self._screens())
        primary = next((s for s in screens if s.is_primary), screens[0] if screens else None)
        if primary is not None:
            x, y, w, h = primary.geometry
            return QRect(x, y, w, h)
        scr = QGuiApplication.primaryScreen()
        return scr.availableGeometry() if scr is not None else QRect(0, 0, 1280, 720)

    def _on_projector_lost(self) -> None:
        """Keep the show, the slide, the cue and what the room saw; tell the lecturer; keep
        their own screen working (the projector window must not land full screen on it)."""
        w = self._w
        st = w.controller.presentation.view_state()
        chosen = normalize_source(w.controller.settings.get("display.projector_source"))
        self.snapshot = ShowSnapshot(chosen, self.mode, st.slide_index, st.step_index or 0)
        self.disconnected = True
        if self.mode == CODE and w.code_focus.active:
            w.code_focus.exit()
        self.mode = SLIDES  # the banner and the way back are in the Presenter View
        w._exit_stage_mode()
        w.stage_mode_window.set_controls_elsewhere(False)
        self._shown = False
        self._target = self._laptop_rect()
        # The message is no use in a minimised window, and Windows hides this view with a
        # minimised main window, which owns it.
        for window in (w, self.view):
            if window.isMinimized():
                window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
        if not self.view.isVisible():
            self.view.show()
        self._place_view()
        self._sync_control_bar()
        self._tick.start()
        self._on_state(st)
        self.sync_header()

    def _on_projector_back(self) -> None:
        w = self._w
        snap = self.snapshot
        self.disconnected = False
        self.snapshot = None
        if snap is not None:
            w.controller.settings.set("display.projector_source", snap.source)
        if not w.stage_mode_window.isVisible():
            w._toggle_stage_mode()  # back on the external screen; its Show places this view
        if snap is not None and snap.mode != SLIDES:
            self.set_mode(snap.mode)
        self.sync_header()

    def show_on_laptop(self) -> None:
        """The projector stays lost: show the room's picture full screen on this laptop
        (for a mirrored projector), with the pill as before."""
        self.disconnected = False
        self.snapshot = None
        self.view.set_disconnected(False)
        self._set_shown(False)
        if not self._w.stage_mode_window.isVisible():
            self._w._toggle_stage_mode()

    def refresh_placement(self) -> None:
        """Show on the laptop screen while Stage Mode is on another one, or on Present."""
        if self.disconnected:
            if len(list(self._screens())) >= 2:
                self._on_projector_back()
            else:
                self.sync_header()
            return
        if not self._w.stage_mode_window.isVisible():
            st = self._w.controller.presentation.view_state()
            if self._present_single_screen and st.session_state is SessionState.RUNNING:
                self._target = self._laptop_rect()
                self._place_view()
                if self.mode != SLIDES:
                    self._set_shown(True)
                    return
                self._on_state(st)
                if not self.view.isVisible():
                    self._set_shown(True)
                    self._on_state(st)
                self._tick.start()
                return
            self._present_single_screen = False
            self._set_shown(False)
            return
        self._present_single_screen = False
        screens = list(self._screens())
        target = choose_presenter_screen(screens, self._stage_screen())
        if target is None:
            if self._shown and len(screens) < 2:
                self._on_projector_lost()  # unplugged mid-show
                return
            self._set_shown(False)  # single display: the pill on the projector
            return
        x, y, w, h = target.geometry
        self._target = QRect(x, y, w, h)
        self._place_view()
        if self.mode != SLIDES:
            self._set_shown(True)  # controls stay on the laptop; this view stays out of the way
            self.sync_header()
            return
        self._on_state(self._w.controller.presentation.view_state())
        if not self.view.isVisible() or not self._shown:  # not shown, or kept up while the projector was lost
            self._set_shown(True)
            self._on_state(self._w.controller.presentation.view_state())
        self._tick.start()

    def _place_view(self) -> None:
        if self._target is None:
            return
        view = self.view
        rect = fit_client_rect(self._target, view.frameGeometry(), view.geometry()) if view.isVisible() else self._target
        if view.geometry() != rect:
            view.fit_into(rect)

    def _on_state(self, st: PresentationViewState) -> None:
        if (self._present_single_screen and not self.disconnected and st.session_state is not SessionState.RUNNING
                and not self._w.stage_mode_window.isVisible()):
            self._present_single_screen = False
            self._set_shown(False)
            return
        if not self.view.isVisible() and not self._w.stage_mode_window.isVisible():
            return
        if self.view.isVisible():
            try:
                notes = self._w.workbench.notes_view.text()
            except Exception:
                notes = ""
            cues = getattr(self._w.controller, "cues", None)
            self.view.set_lesson(self._lesson_name())
            self.view.apply_state(st, notes, cue_text=self._cue_text(), cues=cues.rows() if cues is not None else ())
        bar = getattr(self._w, "show_bar", None)
        if bar is not None:
            bar.set_time(timer_readout(st.timer).elapsed)
        self.sync_header()

    def _lesson_name(self) -> str:
        root = self._w.controller.projects.root
        return root.name.replace("_", " ") if root is not None else ""
