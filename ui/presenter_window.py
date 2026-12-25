"""Presenter View: the lecturer's own screen while the projector shows the class (v2.1).

While Stage Mode (F11) is on the projector, the laptop shows this window (Build File 3.1):

* header: Elapsed / Remaining / Target (shown once, here), the projector chip
  ("Projector: HDMI-1, connected"), "Students see: …" with a Following you / Fixed badge,
  Back to slides (Ctrl+Alt+S), and "My screen: …";
* Teaching Scenes (Explain · Show code · Run it · Board) and, in their own row, the
  Activities (Poll · Pause & Predict);
* a banner when the projector drops ("Projector disconnected. Your screen is still working.");
* body: the slide strip (a narrow drawer), "Students see now" (a live copy of the real
  projector window) and, past a remembered splitter, what comes next and the private notes;
* bottom bar in groups: Navigate | Teaching tools | End show, which asks first in an
  inline bar (Keep presenting / End show; nothing expires).

On a single display it never opens unless Present asks for it.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional, Sequence, Union

from PySide6.QtCore import QByteArray, QEvent, QObject, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QFont, QGuiApplication, QPalette, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from application.classroom_share import ShareViewState
from application.presenter_view import (
    PacingLevel,
    ScreenInfo,
    ShowSnapshot,
    SlidePeek,
    badge_for,
    choose_presenter_screen,
    next_peek,
    pacing,
    parse_slide_jump,
    private_notes,
    slide_picture_peek,
    timer_readout,
)
from application.projector_layout import FOLLOW, MIRROR_CODE, MIRROR_CODE_OUTPUT, normalize_source
from application.projector_names import output_name
from application.teaching_scenes import Scene, active_scene, load_scenes
from contracts.enums import BlankKind, RunState, SessionState, WorkbenchMode
from contracts.view_states import PresentationViewState, RunViewState
from ui import chrome
from ui.foreground import come_forward
from ui.labels import presenter as L
from ui.presenter_drawer import SlideDrawer
from ui.presenter_preview import StudentsSeePreview
from ui.widgets.notes_view import MathPreview

if TYPE_CHECKING:  # pragma: no cover
    from ui.main_window import MainWindow

_PACING_COLOR_KEY = {
    PacingLevel.NONE: "accent",
    PacingLevel.OK: "accent",
    PacingLevel.AMBER: "warning",
    PacingLevel.RED: "error",
}

COMPACT_BELOW_W = 1400  # 911x512 (1366x768 at 150 %) up to 1280x720: icon-only tools


class _Peek(QFrame):
    """What Next will show: still image when there is one, otherwise the title."""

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
        self.image.setMinimumSize(120, 36)
        self.image.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.image.setWordWrap(True)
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

CONTROL_LABELS = dict(L.MY_SCREEN_CHOICES)


# The app's own icon for what a scene puts on the projector.
_SCENE_ICONS = {
    "slides": "presentation", "slides_code": "columns", "slides_whiteboard": "columns", "code": "code",
    "code_output": "play", "output": "terminal", "whiteboard": "pen-tool", "image": "image",
}


def code_size_buttons(parent: QWidget, run: Callable[[str], None]) -> tuple[QPushButton, QPushButton]:
    """A- and A+ for the code on the projector; shown only while code is there."""
    out = []
    for text, tip, command in (("A−", L.CODE_SMALLER, "projector.code_smaller"),
                               ("A+", L.CODE_LARGER, "projector.code_larger")):
        b = QPushButton(text, parent)
        b.setObjectName("outlineButton")
        b.setToolTip(tip)
        b.setAccessibleName(tip)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(lambda _c=False, cid=command: run(cid))
        b.hide()
        out.append(b)
    return out[0], out[1]


class PresenterWindow(QWidget):
    prev_requested = Signal()
    next_requested = Signal()
    blank_requested = Signal()
    spotlight_requested = Signal()
    apply_cue_requested = Signal()
    annotate_requested = Signal()
    undo_ink_requested = Signal()
    clear_ink_requested = Signal()
    end_show_requested = Signal()
    back_to_slides_requested = Signal()
    show_on_laptop_requested = Signal()
    control_mode_requested = Signal(str)  # SLIDES / APP / CODE: what the laptop shows
    scene_requested = Signal(str)
    activity_requested = Signal(str)  # "poll" / "predict"
    jump_requested = Signal(int)
    command_requested = Signal(str)  # share.start, share.quiz, share.submissions, projector.code_*
    join_slide_requested = Signal()  # Classroom Share: show / hide the QR join slide
    timer_toggle_requested = Signal()
    timer_reset_requested = Signal()
    target_duration_requested = Signal(int)
    notes_font_changed = Signal(int)
    splitter_moved = Signal(str)  # base64 QSplitter state

    def __init__(self, owner: Optional[QWidget] = None, *, scenes: Sequence[Scene] = ()) -> None:
        super().__init__(owner, Qt.WindowType.Window)
        self.setObjectName("presenterWindow")
        self.setWindowTitle("Presenter View — ReplSlide")
        self.setAccessibleName("Presenter view")
        self._notes_px = 15
        self._jump = ""
        self.compact = False

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 8)
        root.setSpacing(6)

        # -- header row 1: the timer (once, here) and the projector chip
        top_bar = QFrame(self)
        top_bar.setObjectName("toolbarStrip")
        self.top_bar = top_bar
        tl = QHBoxLayout(top_bar)
        tl.setContentsMargins(8, 4, 8, 4)
        tl.setSpacing(8)
        from ui import motion

        self.lbl_elapsed = QLabel(f"{L.ELAPSED} 00:00", top_bar)
        self.lbl_elapsed.setObjectName("positionLabel")
        self.lbl_elapsed.setAccessibleName("Elapsed time")
        motion.apply_tabular_digits(self.lbl_elapsed)
        tl.addWidget(self.lbl_elapsed)
        self.lbl_remaining = QLabel("", top_bar)
        self.lbl_remaining.setObjectName("positionLabel")
        self.lbl_remaining.setAccessibleName("Remaining time")
        motion.apply_tabular_digits(self.lbl_remaining)
        self.lbl_target = QLabel("", top_bar)
        self.lbl_target.setObjectName("mutedLabel")
        self.lbl_target.setAccessibleName("Target length")
        motion.apply_tabular_digits(self.lbl_target)
        self.pacing_bar = QProgressBar(top_bar)
        self.pacing_bar.setRange(0, 1000)
        self.pacing_bar.setTextVisible(False)
        self.pacing_bar.setFixedWidth(90)
        self.pacing_bar.setAccessibleName("Pacing")
        self.btn_set_target = QPushButton(L.SET_TARGET, top_bar)
        self.btn_set_target.setObjectName("ghostButton")
        self.btn_set_target.setToolTip("Set the lecture's target length for Remaining time")
        self.btn_set_target.clicked.connect(self._prompt_target_duration)
        for w in (self.lbl_remaining, self.lbl_target, self.pacing_bar):
            w.hide()
            tl.addWidget(w)
        tl.addWidget(self.btn_set_target)
        self.btn_timer_pause = QPushButton(L.PAUSE, top_bar)
        self.btn_timer_pause.setObjectName("ghostButton")
        self.btn_timer_pause.setAccessibleName("Pause or resume timer")
        self.btn_timer_pause.clicked.connect(self.timer_toggle_requested.emit)
        tl.addWidget(self.btn_timer_pause)
        self.btn_timer_reset = QPushButton(L.RESET, top_bar)
        self.btn_timer_reset.setObjectName("ghostButton")
        self.btn_timer_reset.setAccessibleName("Reset presenter timer")
        self.btn_timer_reset.clicked.connect(self.timer_reset_requested.emit)
        tl.addWidget(self.btn_timer_reset)
        self.lbl_wall_clock = QLabel(datetime.now().strftime("%H:%M"), top_bar)
        self.lbl_wall_clock.setObjectName("mutedLabel")
        self.lbl_wall_clock.setAccessibleName("Wall clock")
        motion.apply_tabular_digits(self.lbl_wall_clock)
        tl.addWidget(self.lbl_wall_clock)
        tl.addStretch(1)
        self.chip_projector = QLabel("", top_bar)
        self.chip_projector.setObjectName("chipSuccess")
        self.chip_projector.setAccessibleName("Projector status")
        self.chip_projector.hide()
        tl.addWidget(self.chip_projector)
        root.addWidget(top_bar)

        # -- header row 2: what each screen shows
        screens = QFrame(self)
        screens.setObjectName("toolbarStrip")
        self.screens_bar = screens
        sl = QHBoxLayout(screens)
        sl.setContentsMargins(8, 4, 8, 4)
        sl.setSpacing(8)
        self.btn_source = QPushButton(L.students_see(L.STUDENTS_SEE_CHOICES["slides"]), screens)
        self.btn_source.setObjectName("outlineButton")
        self.btn_source.setAccessibleName("Students see")
        self.btn_source.setToolTip("Students see: what is on the projector (Ctrl+Alt+P for the next view)")
        sl.addWidget(self.btn_source)
        self.btn_back_slides = QPushButton(L.BACK_TO_SLIDES, screens)
        self.btn_back_slides.setObjectName("ghostButton")
        self.btn_back_slides.setAccessibleName(L.BACK_TO_SLIDES)
        self.btn_back_slides.setToolTip(L.BACK_TO_SLIDES_TIP)
        self.btn_back_slides.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_back_slides.clicked.connect(self.back_to_slides_requested.emit)
        sl.addWidget(self.btn_back_slides)
        self.btn_code_smaller, self.btn_code_larger = code_size_buttons(screens, self.command_requested.emit)
        sl.addWidget(self.btn_code_smaller)
        sl.addWidget(self.btn_code_larger)
        sl.addStretch(1)
        self.btn_share = QPushButton(L.START_SHARING, screens)
        self.btn_share.setObjectName("outlineButton")
        self.btn_share.setToolTip("Classroom Share: students join on their phones with the QR code or the PIN")
        self.btn_share.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_share.clicked.connect(lambda: self.command_requested.emit("share.start"))
        sl.addWidget(self.btn_share)
        self.btn_control = QPushButton(L.my_screen(CONTROL_LABELS[SLIDES]), screens)
        self.btn_control.setObjectName("outlineButton")
        self.btn_control.setAccessibleName(L.MY_SCREEN)
        self.btn_control.setToolTip(
            "What your own screen shows; students keep seeing the projector.\n"
            "Back to this view from the app: Ctrl+Alt+V or the Presenter View button."
        )
        self.control_menu = QMenu(self.btn_control)
        group = QActionGroup(self.control_menu)
        group.setExclusive(True)
        self.control_actions: dict[str, QAction] = {}
        for key, label in CONTROL_LABELS.items():
            act = self.control_menu.addAction(label)
            act.setToolTip(L.MY_SCREEN_HINTS[key])
            act.setCheckable(True)
            group.addAction(act)
            act.triggered.connect(lambda _c=False, k=key: self.control_mode_requested.emit(k))
            self.control_actions[key] = act
        self.control_actions[SLIDES].setChecked(True)
        self.btn_control.setMenu(self.control_menu)
        sl.addWidget(self.btn_control)
        root.addWidget(screens)

        # -- Teaching Scenes and, apart from them, Activities
        modes = QFrame(self)
        modes.setObjectName("toolbarStrip")
        self.modes_bar = modes
        ml = QHBoxLayout(modes)
        ml.setContentsMargins(8, 4, 8, 4)
        ml.setSpacing(6)
        self.scenes_group = QFrame(modes)
        self.scenes_group.setAccessibleName(L.SCENES_CAPTION)
        sg = QHBoxLayout(self.scenes_group)
        sg.setContentsMargins(0, 0, 0, 0)
        sg.setSpacing(4)
        cap = QLabel(L.SCENES_CAPTION, self.scenes_group)
        cap.setObjectName("ribbonGroupCaption")
        sg.addWidget(cap)
        self.scene_buttons: dict[str, QPushButton] = {}
        for scene in scenes:
            b = QPushButton(L.SCENES.get(scene.id, scene.id), self.scenes_group)
            b.setCheckable(True)
            b.setMinimumHeight(32)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            chrome.bind_icon(b, _SCENE_ICONS.get(scene.projector, "presentation"))
            b.setAccessibleName(f"Scene: {b.text()}")
            b.setToolTip(
                f"{L.students_see(L.STUDENTS_SEE_CHOICES[scene.projector])}\n"
                f"{L.my_screen(CONTROL_LABELS[scene.laptop])}"
            )
            # Pressed state follows the real screens, not the click.
            b.clicked.connect(lambda _c=False, s=scene.id, btn=b: (btn.setChecked(not btn.isChecked()),
                                                                     self.scene_requested.emit(s)))
            from ui.widgets.shared_chrome import install_press_feedback

            install_press_feedback(b)
            sg.addWidget(b)
            self.scene_buttons[scene.id] = b
        ml.addWidget(self.scenes_group)
        sep = QFrame(modes)
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setObjectName("ribbonSeparator")
        ml.addWidget(sep)
        self.activities_group = QFrame(modes)
        self.activities_group.setAccessibleName(L.ACTIVITIES_CAPTION)
        ag = QHBoxLayout(self.activities_group)
        ag.setContentsMargins(0, 0, 0, 0)
        ag.setSpacing(4)
        acap = QLabel(L.ACTIVITIES_CAPTION, self.activities_group)
        acap.setObjectName("ribbonGroupCaption")
        ag.addWidget(acap)
        self.activity_buttons: dict[str, QPushButton] = {}
        for key, text in L.ACTIVITIES.items():
            b = QPushButton(text.replace("&", "&&"), self.activities_group)  # a lone & is a shortcut mark
            b.setCheckable(True)
            b.setMinimumHeight(32)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setAccessibleName(text)
            b.clicked.connect(lambda _c=False, k=key, btn=b: (btn.setChecked(not btn.isChecked()),
                                                                self.activity_requested.emit(k)))
            ag.addWidget(b)
            self.activity_buttons[key] = b
        self.btn_poll = self.activity_buttons["poll"]
        self.btn_predict = self.activity_buttons["predict"]
        self.btn_poll.setToolTip("Ask the class a question; they answer on their phones")
        self.btn_predict.setToolTip("Students predict the output before you run the code")
        self.btn_quiz = QPushButton(L.QUIZ, self.activities_group)
        self.btn_quiz.setToolTip("Class quiz: several questions, answered on phones")
        self.btn_student_code = QPushButton(L.STUDENT_CODE, self.activities_group)
        self.btn_student_code.setToolTip("Code the students sent in from their phones")
        for b, command in ((self.btn_quiz, "share.quiz"), (self.btn_student_code, "share.submissions")):
            b.setMinimumHeight(32)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _c=False, cid=command: self.command_requested.emit(cid))
            ag.addWidget(b)
        ml.addWidget(self.activities_group)
        ml.addStretch(1)
        root.addWidget(modes)

        # -- projector lost
        self.banner = QFrame(self)
        self.banner.setObjectName("bannerWarning")
        self.banner.setAccessibleName("Projector disconnected")
        bnl = QHBoxLayout(self.banner)
        bnl.setContentsMargins(10, 6, 10, 6)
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
        root.addWidget(self.banner)

        # -- body: slide strip | Students see now || next + notes (remembered split)
        body = QHBoxLayout()
        body.setSpacing(8)
        self.drawer = SlideDrawer(self)
        self.drawer.slide_chosen.connect(self.jump_requested.emit)
        body.addWidget(self.drawer)
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setChildrenCollapsible(False)
        self.preview = StudentsSeePreview(self.splitter)
        self.splitter.addWidget(self.preview)
        right = QWidget(self.splitter)
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)
        self.next = _Peek(L.NEXT_UP.upper(), right)
        # The short heading "NEXT" would make a screen reader say only "Next preview".
        self.next.image.setAccessibleName("Next slide preview")
        rl.addWidget(self.next, 2)
        # Pause & Predict takes Next up's place; the notes below stay visible (3.1.13 step 7).
        self.predict_host = QWidget(right)
        self.predict_host.setAccessibleName(L.ACTIVITIES["predict"])
        QVBoxLayout(self.predict_host).setContentsMargins(0, 0, 0, 0)
        self.predict_host.hide()
        rl.addWidget(self.predict_host, 4)
        self.side_tabs = QTabWidget(right)
        self.side_tabs.setObjectName("panelTabs")
        self.side_tabs.setDocumentMode(True)
        notes_card = QWidget(self.side_tabs)
        ncl = QVBoxLayout(notes_card)
        ncl.setContentsMargins(6, 4, 6, 4)
        ncl.setSpacing(4)
        nh = QHBoxLayout()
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
        self.notes = MathPreview(notes_card)
        self._math: Callable[[], object] = lambda: None
        self.notes.setAccessibleName("Private notes for this slide")
        self.notes.setOpenLinks(False)
        self.notes.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.notes.setMinimumHeight(48)
        nf = QFont(self.notes.font())
        nf.setPixelSize(self._notes_px)
        self.notes.setFont(nf)
        ncl.addWidget(self.notes, 1)
        self.side_tabs.addTab(notes_card, L.NOTES)
        rl.addWidget(self.side_tabs, 3)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 62)
        self.splitter.setStretchFactor(1, 38)
        self.splitter.splitterMoved.connect(
            lambda *_a: self.splitter_moved.emit(bytes(self.splitter.saveState().toBase64()).decode("ascii"))
        )
        body.addWidget(self.splitter, 1)
        root.addLayout(body, 1)

        # -- bottom: grouped controls, or the End show question in their place
        self.bottom = QStackedWidget(self)
        bot = QFrame(self.bottom)
        bot.setObjectName("toolbarStrip")
        self.tools_bar = bot
        bl = QHBoxLayout(bot)
        bl.setContentsMargins(8, 6, 8, 6)
        bl.setSpacing(6)
        self._tools_layout = bl
        self.group_captions: list[QLabel] = []

        def caption(text: str) -> None:
            lab = QLabel(text, bot)
            lab.setObjectName("ribbonGroupCaption")
            self.group_captions.append(lab)
            bl.addWidget(lab)

        caption(L.GROUP_NAVIGATE)
        self.btn_prev = self._big(L.PREV, "chevron-left", self.prev_requested)
        self.btn_next = self._big(L.NEXT, "chevron-right", self.next_requested, primary=True)
        bl.addWidget(self.btn_prev)
        bl.addWidget(self.btn_next)
        self.lbl_position = QLabel("", bot)
        self.lbl_position.setObjectName("positionLabel")
        bl.addWidget(self.lbl_position)
        self.lbl_jump = QLabel("", bot)
        self.lbl_jump.setObjectName("chipAccent")
        self.lbl_jump.setAccessibleName("Go to slide")
        self.lbl_jump.setToolTip(L.GO_TO_SLIDE_HINT)
        self.lbl_jump.hide()
        bl.addWidget(self.lbl_jump)
        sep = QFrame(bot)
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setObjectName("ribbonSeparator")
        bl.addWidget(sep)
        caption(L.GROUP_TEACHING_TOOLS)
        self.btn_blank = self._big(L.BLANK, "square-filled", self.blank_requested, checkable=True)
        self.btn_spot = self._big(L.SPOTLIGHT, "spotlight", self.spotlight_requested, checkable=True)
        self.btn_annot = self._big(L.ANNOTATE, "highlighter", self.annotate_requested, checkable=True)
        self.btn_undo_ink = self._big(L.UNDO_INK, "undo", self.undo_ink_requested, icon_only=True)
        self.btn_clear_ink = self._big(L.CLEAR_INK, "eraser", self.clear_ink_requested, icon_only=True)
        self.btn_cue = self._big(L.RUN_CUE, "play", self.apply_cue_requested)
        self.btn_cue.setMaximumWidth(260)
        self.btn_cue.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Space / Enter never run a cue
        self.btn_join = QPushButton(L.SHOW_JOIN_SLIDE, bot)
        self.btn_join.setMinimumHeight(40)
        self.btn_join.setProperty("fullText", L.SHOW_JOIN_SLIDE)
        chrome.decorate(self.btn_join, "link", role="text", size=18)
        self.btn_join.setCheckable(True)
        self.btn_join.setAccessibleName("Show or hide the class join slide")
        self.btn_join.setToolTip("Classroom Share: show or hide the QR join slide on the projector (Ctrl+Alt+J)")
        self.btn_join.clicked.connect(self.join_slide_requested.emit)
        self.btn_join.hide()  # only while Classroom Share is on
        for b in (self.btn_blank, self.btn_spot, self.btn_annot, self.btn_undo_ink, self.btn_clear_ink,
                  self.btn_cue, self.btn_join):
            bl.addWidget(b)
        bl.addStretch(1)
        self.btn_end = QPushButton(L.END_SHOW, bot)
        self.btn_end.setMinimumHeight(40)
        self.btn_end.setAccessibleName(L.END_SHOW)
        self.btn_end.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        chrome.decorate(self.btn_end, "minimize", role="text", size=18)
        self.btn_end.setToolTip("End the slide show (asks first; Esc asks too)")
        self.btn_end.clicked.connect(self.ask_end)
        bl.addWidget(self.btn_end)
        self.bottom.addWidget(bot)

        confirm = QFrame(self.bottom)
        confirm.setObjectName("bannerWarning")
        self.end_bar = confirm
        cl = QHBoxLayout(confirm)
        cl.setContentsMargins(10, 6, 10, 6)
        cl.setSpacing(8)
        q = QLabel(L.END_SHOW_QUESTION, confirm)
        q.setWordWrap(True)
        cl.addWidget(q, 1)
        self.btn_keep = QPushButton(L.KEEP_PRESENTING, confirm)
        self.btn_keep.setObjectName("primaryButton")
        self.btn_keep.setMinimumHeight(40)
        self.btn_keep.setAutoDefault(True)
        self.btn_keep.clicked.connect(self.keep_presenting)
        cl.addWidget(self.btn_keep)
        self.btn_end_confirm = QPushButton(L.END_SHOW, confirm)
        self.btn_end_confirm.setObjectName("dangerButton")
        self.btn_end_confirm.setMinimumHeight(40)
        self.btn_end_confirm.clicked.connect(self._confirm_end)
        cl.addWidget(self.btn_end_confirm)
        self.bottom.addWidget(confirm)
        root.addWidget(self.bottom)
        self.pacing_level = PacingLevel.NONE

    def _big(self, text: str, icon: str, signal, *, primary: bool = False, checkable: bool = False,
             icon_only: bool = False) -> QPushButton:
        b = QPushButton("" if icon_only else text, self)
        b.setMinimumHeight(40)
        if icon_only:
            b.setMinimumWidth(40)
        b.setAccessibleName(text)
        b.setToolTip(text)
        b.setCheckable(checkable)
        b.setProperty("fullText", text)
        if primary:
            b.setObjectName("primaryButton")
        chrome.decorate(b, icon, role="on-accent" if primary else "text", size=18)  # Tab-focusable
        b.clicked.connect(signal.emit)
        return b

    # -- compact layout (911x512 and similar)
    def fit_into(self, rect: QRect) -> None:
        """Place the window in ``rect`` (the laptop's free area). The compact layout is chosen
        from the target first: a window cannot be resized below its minimum size, so it would
        never get small enough to switch by itself."""
        self.set_compact(rect.width() < COMPACT_BELOW_W)
        self.setGeometry(rect)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        if self.width() >= COMPACT_BELOW_W:
            self.set_compact(False)

    def set_compact(self, on: bool) -> None:
        if on == self.compact:
            return
        self.compact = on
        for b in (self.btn_prev, self.btn_blank, self.btn_spot, self.btn_annot, self.btn_join):
            b.setText("" if on else b.property("fullText"))
            b.setMinimumWidth(40 if on else 0)
        for lab in self.group_captions:
            lab.setVisible(not on)
        self._tools_layout.setSpacing(4 if on else 6)
        self.set_cue(getattr(self, "_cue_what", None))
        self.set_jump(self._jump)

    # -- notes and split
    def set_math_renderer(self, renderer: Callable[[], object]) -> None:
        """The formula renderer of the Notes pane (None when maths typesetting is off)."""
        self._math = renderer

    def _show_notes(self, text: str) -> None:
        renderer = self._math()
        color = chrome.current_colors().get("text", "")
        shown = (text, self._notes_px, color, renderer is not None)
        if shown == getattr(self, "_notes_shown", None):  # keep the lecturer's scroll position
            return
        self._notes_shown = shown
        if self.notes.show_markdown(text, renderer, color) is None:
            self.notes.setMarkdown(text)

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

    # -- End show: ask in place; nothing expires
    @property
    def asking_end(self) -> bool:
        return self.bottom.currentWidget() is self.end_bar

    def ask_end(self) -> None:
        from ui import motion

        motion.animate_stack_slide(self.bottom, self.bottom.indexOf(self.end_bar), direction=1)
        self.btn_keep.setDefault(True)
        self.btn_keep.setFocus(Qt.FocusReason.OtherFocusReason)

    def keep_presenting(self) -> None:
        from ui import motion

        motion.animate_stack_slide(self.bottom, self.bottom.indexOf(self.tools_bar), direction=-1)

    def _confirm_end(self) -> None:
        self.keep_presenting()
        self.end_show_requested.emit()

    def _disarm_end(self) -> None:  # the show ended elsewhere: no question left open
        self.keep_presenting()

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
        word = "Slide" if self.compact else "Go to slide"
        self.lbl_jump.setText(f"{word} {self._jump}" if self._jump else "")
        self.lbl_jump.setVisible(bool(self._jump))
        self.lbl_position.setVisible(not self._jump and bool(self.lbl_position.text()))

    # -- state
    def apply_state(self, st: PresentationViewState, notes_markdown: str, *, cue_text: Optional[str] = None) -> None:
        self.next.show_peek(next_peek(st))
        self.drawer.set_slides(st.slides, st.slide_count, st.slide_index)
        if st.slide_count:
            self.lbl_position.setText(L.slide_position_short(st.slide_index, st.slide_count))
            full = L.slide_position(st.slide_index, st.slide_count)
            self.lbl_position.setAccessibleName(full)
            self.lbl_position.setToolTip(full)
        else:
            self.lbl_position.setText("")
        self.lbl_position.setVisible(bool(st.slide_count) and not self._jump)
        text = private_notes(notes_markdown, st) or "_No notes for this slide._"
        self._show_notes(text)
        r = timer_readout(st.timer)
        self.lbl_elapsed.setText(f"{L.ELAPSED} {r.elapsed}")
        self.lbl_wall_clock.setText(datetime.now().strftime("%H:%M"))
        p = pacing(st.timer)
        self.btn_timer_pause.setText(L.RESUME if (not st.timer.running and p.elapsed_s > 0) else L.PAUSE)
        has_target = r.remaining is not None
        if has_target:
            self.lbl_remaining.setText(f"{L.OVER_BY if r.over else L.REMAINING} {r.remaining}")
            self.lbl_target.setText(f"{L.TARGET} {r.target}")
            self.pacing_bar.setValue(int(p.fraction * 1000))
        else:
            self.lbl_remaining.setText("")
            self.lbl_target.setText("")
            self.pacing_bar.setValue(0)
        for w in (self.lbl_remaining, self.lbl_target, self.pacing_bar):
            w.setVisible(has_target)
        self.btn_set_target.setVisible(not has_target)
        self._set_pacing_level(p.level)
        self._set_checked(self.btn_blank, st.blank is not BlankKind.NONE)
        self.set_cue(cue_text)

    def set_cue(self, what: Optional[str]) -> None:
        self._cue_what = what
        self.btn_cue.setEnabled(bool(what))
        full = L.run_cue(what) if what else L.run_cue("…")
        self.btn_cue.setToolTip(full + " (Alt+Enter)" if what else L.NO_CUE)
        metrics = self.btn_cue.fontMetrics()
        room = 150 if self.compact else 200
        shown = metrics.elidedText(full, Qt.TextElideMode.ElideRight, room) if what else L.RUN_CUE
        if self.btn_cue.text() != shown:
            self.btn_cue.setText(shown)
        self.btn_cue.setAccessibleName(full if what else L.NO_CUE)

    @staticmethod
    def _set_checked(button: QPushButton, on: bool) -> None:
        if button.isChecked() != on:
            button.blockSignals(True)
            button.setChecked(on)
            button.blockSignals(False)

    def set_tool_states(self, *, spotlight: bool, annotate: bool) -> None:
        self._set_checked(self.btn_spot, spotlight)
        self._set_checked(self.btn_annot, annotate)

    def set_scene(self, scene_id: Optional[str]) -> None:
        for sid, b in self.scene_buttons.items():
            self._set_checked(b, sid == scene_id)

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

    def set_projector_status(self, output: Optional[str], *, connected: bool) -> None:
        """Chip: "Projector: HDMI-1, connected"; "No projector" while it is lost; hidden when
        the show has no projector window (one screen)."""
        if output is None and connected:
            self.chip_projector.hide()
            return
        found = connected and bool(output)  # one screen: there is no projector to be connected to
        text = L.projector_chip(output or "") if found else L.NO_PROJECTOR
        name = "chipSuccess" if found else "chip" if connected else "chipError"
        self.chip_projector.setText(text)
        if self.chip_projector.objectName() != name:
            self.chip_projector.setObjectName(name)
            self.chip_projector.style().unpolish(self.chip_projector)
            self.chip_projector.style().polish(self.chip_projector)
        self.chip_projector.show()

    def set_disconnected(self, on: bool) -> None:
        self.banner.setVisible(on)

    def set_sharing(self, phones: Optional[int]) -> None:
        self.btn_share.setText(L.START_SHARING if phones is None else L.sharing(phones))

    def set_code_size_visible(self, on: bool) -> None:
        self.btn_code_smaller.setVisible(on)
        self.btn_code_larger.setVisible(on)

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


def _qt_output_names() -> dict[str, str]:
    from ui.display_outputs import screen_output_names

    return screen_output_names()


class PresenterControlBar(QWidget):
    """While the laptop shows the whole app or the code, this small bar stays on top of
    it: the way back to Presenter View, what students see, and End show (which asks first,
    in the bar itself; nothing expires). Without it "Code only" (full screen, no status bar)
    had no way out of the show (2.0.3)."""

    back_requested = Signal()
    end_show_requested = Signal()
    scene_requested = Signal(str)
    follow_requested = Signal(bool)  # True: follow me; False: fix what is there now
    command_requested = Signal(str)
    moved = Signal()  # dragged aside

    def __init__(self, owner: Optional[QWidget] = None, *, scenes: Sequence[Scene] = ()) -> None:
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
        self.btn_back = QPushButton(CONTROL_LABELS[SLIDES], strip)
        self.btn_back.setObjectName("primaryButton")
        self.btn_back.setAccessibleName("Back to the Presenter View")
        self.btn_back.setToolTip("Back to the Presenter View (Ctrl+Alt+V)")
        self.btn_back.clicked.connect(self.back_requested.emit)
        self.scene_buttons: dict[str, QPushButton] = {}
        for scene in scenes:
            b = QPushButton(L.SCENES.get(scene.id, scene.id), strip)
            b.setCheckable(True)
            b.setAccessibleName(f"Scene: {b.text()}")
            b.setToolTip(f"{L.students_see(L.STUDENTS_SEE_CHOICES[scene.projector])}\n"
                         f"{L.my_screen(CONTROL_LABELS[scene.laptop])}")
            # Pressed state follows the real screens, not the click.
            b.clicked.connect(lambda _c=False, s=scene.id, btn=b: (btn.setChecked(not btn.isChecked()),
                                                                     self.scene_requested.emit(s)))
            self.scene_buttons[scene.id] = b
        self.btn_source = QPushButton(L.students_see(L.STUDENTS_SEE_CHOICES["slides"]), strip)
        self.btn_source.setObjectName("outlineButton")
        self.btn_source.setAccessibleName(L.STUDENTS_SEE)
        self.btn_follow = QPushButton(L.FIXED, strip)
        self.btn_follow.setObjectName("outlineButton")
        self.btn_follow.clicked.connect(lambda: self.follow_requested.emit(self.btn_follow.text() == L.FIXED))
        self.btn_code_smaller, self.btn_code_larger = code_size_buttons(strip, self.command_requested.emit)
        self.btn_run = QPushButton(L.RUN, strip)
        self.btn_run.setToolTip("Run the program (Ctrl+F5)")
        self.btn_run.clicked.connect(
            lambda: self.command_requested.emit("run.stop" if self.btn_run.text() == L.STOP else "run.run"))
        self._code_on_projector = False
        self.btn_end = QPushButton(L.END_SHOW, strip)
        self.btn_end.setAccessibleName(L.END_SHOW)
        self.btn_end.clicked.connect(self._ask)
        self.lbl_ask = QLabel("End the show?", strip)
        self.btn_keep = QPushButton(L.KEEP_PRESENTING, strip)
        self.btn_keep.setObjectName("primaryButton")
        self.btn_keep.clicked.connect(self._disarm)
        self.btn_end_confirm = QPushButton(L.END_SHOW, strip)
        self.btn_end_confirm.setObjectName("dangerButton")
        self.btn_end_confirm.clicked.connect(self._confirm)
        self._controls = (self.btn_back, *self.scene_buttons.values(), self.btn_source, self.btn_follow,
                          self.btn_code_smaller, self.btn_code_larger, self.btn_run, self.btn_end)
        for b in (*self._controls, self.lbl_ask, self.btn_keep, self.btn_end_confirm):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # typing stays in the code
            row.addWidget(b)
        self._armed = False
        self._show_question(False)
        self._drag_from = None  # grab point while the teacher drags the bar aside
        self.moved_by_hand = False
        strip.setCursor(Qt.CursorShape.SizeAllCursor)
        strip.setToolTip("Drag to move")

    def _show_question(self, on: bool) -> None:
        for w in self._controls:
            code_only = w in (self.btn_code_smaller, self.btn_code_larger)
            w.setVisible(not on and (self._code_on_projector or not code_only))
        for w in (self.lbl_ask, self.btn_keep, self.btn_end_confirm):
            w.setVisible(on)
        self.adjustSize()

    def apply(self, *, source: str, following: bool, scene: Optional[str], running: bool, code: bool) -> None:
        """What both screens show now, in words."""
        before = (self.btn_source.text(), self.btn_follow.text(), self.btn_run.text(), self._code_on_projector)
        self.btn_source.setText(source)
        self.btn_follow.setText(L.FOLLOWING_YOU if following else L.FIXED)
        self.btn_follow.setToolTip((L.FOLLOWING_YOU_TIP if following else L.FIXED_TIP) + "\nClick to change")
        self.btn_run.setText(L.STOP if running else L.RUN)
        for sid, b in self.scene_buttons.items():
            b.setChecked(sid == scene)
        self._code_on_projector = code
        now = (self.btn_source.text(), self.btn_follow.text(), self.btn_run.text(), code)
        if now != before:  # keep its middle where it is while the words change
            middle = self.geometry().center().x()
            self._show_question(self._armed)
            if self.isVisible() and not self.moved_by_hand:
                self.move(middle - self.width() // 2, self.y())

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_from = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._drag_from is not None:
            self.move(event.globalPosition().toPoint() - self._drag_from)
            if not self.moved_by_hand:
                self.moved_by_hand = True
                self.moved.emit()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._drag_from = None
        super().mouseReleaseEvent(event)

    def _ask(self) -> None:
        self._armed = True
        self._show_question(True)

    def _confirm(self) -> None:
        self._disarm()
        self.end_show_requested.emit()

    def _disarm(self) -> None:
        self._armed = False
        self._show_question(False)

    def place_on(self, area: QRect) -> None:
        """Top centre of the laptop's free area; where the teacher dragged it, once moved."""
        self.adjustSize()
        if self.moved_by_hand:
            return
        x = area.x() + (area.width() - self.width()) // 2
        self.move(x, area.y() + 6)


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
        self._row: Optional[QWidget] = None  # the row lent to the small bar
        self._w = window
        self._screens = screens
        self._stage_screen = stage_screen or self._qt_stage_screen
        self._output_names_fn = output_names
        self._output_names: dict[str, str] = {}
        self.scenes = load_scenes()
        settings = window.controller.settings
        self.view = PresenterWindow(window, scenes=self.scenes)
        self.view.set_key_router(window._handle_routed_keypress)
        self.view.set_ink_armed(lambda: bool(getattr(self._w._stage_mode_overlay(), "armed", False)))
        self.view.set_pen_down(self._put_pen_down)
        self.view.set_math_renderer(lambda: window.workbench.notes_view.math_renderer)
        self.view.command_requested.connect(lambda cid: window.execute_command(cid))
        self.view.set_notes_px(int(settings.get("presenter.notes_font_px") or 15))
        self.view.restore_splitter(str(settings.get("presenter.splitter_state") or ""))
        self.view.notes_font_changed.connect(lambda px: settings.set("presenter.notes_font_px", int(px)))
        self.view.splitter_moved.connect(lambda s: settings.set("presenter.splitter_state", s))
        self.view.prev_requested.connect(lambda: window.execute_command("present.prev"))
        self.view.next_requested.connect(lambda: window.execute_command("present.next"))
        self.view.blank_requested.connect(self._toggle_blank)
        self.view.spotlight_requested.connect(self._toggle_spotlight)
        self.view.apply_cue_requested.connect(lambda: window.execute_command("cue.apply"))
        self.view.annotate_requested.connect(self._toggle_annotation)
        self.view.undo_ink_requested.connect(lambda: self._w._stage_mode_overlay().undo_last_mark())
        self.view.clear_ink_requested.connect(lambda: self._w._stage_mode_overlay().clear_all())
        self.view.end_show_requested.connect(
            getattr(window, "_end_show_from_presenter", window._exit_stage_mode)
        )
        self.view.back_to_slides_requested.connect(self.back_to_slides)
        self.view.show_on_laptop_requested.connect(self.show_on_laptop)
        self.view.control_mode_requested.connect(self.set_mode)
        self.view.scene_requested.connect(self.apply_scene)
        self.view.activity_requested.connect(self._on_activity)
        self.view.jump_requested.connect(self.jump_to)
        self.view.join_slide_requested.connect(lambda: window.execute_command("share.join_slide"))
        self.view.timer_toggle_requested.connect(lambda: window.execute_command("present.timer_toggle"))
        self.view.timer_reset_requested.connect(window.controller.presentation.reset_timer)
        self.view.target_duration_requested.connect(self._set_target_duration)
        smw = window.stage_mode_window
        # One "Students see" menu, shared with the projector's pill.
        self.view.btn_source.setMenu(smw.source_menu)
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
        self.control_bar = PresenterControlBar(window, scenes=self.scenes)
        self.control_bar.moved.connect(lambda: self._lend_row(0))
        self.control_bar.scene_requested.connect(self.apply_scene)
        self.control_bar.command_requested.connect(lambda cid: window.execute_command(cid))
        self.control_bar.follow_requested.connect(self._set_following)
        self.control_bar.btn_source.setMenu(smw.source_menu)
        self.control_bar.back_requested.connect(lambda: self.set_mode(SLIDES))
        self.control_bar.end_show_requested.connect(
            getattr(window, "_end_show_from_presenter", window._exit_stage_mode)
        )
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

    def _set_following(self, on: bool) -> None:
        source = FOLLOW if on else self._w.stage_mode_window.projector_layout.source
        self._w._set_projector_source(source)
        self.sync_header()

    def _students_see(self) -> str:
        """What the room really sees: a join slide, card or blank screen hides the chosen view."""
        smw = self._w.stage_mode_window
        lay = smw.projector_layout
        chosen = L.STUDENTS_SEE_CHOICES.get(lay.source, lay.source)
        if self.disconnected:
            return chosen  # what they get as soon as it is back
        if not smw.isVisible():
            return L.NO_PROJECTOR
        for label, cover in self._covers:
            if cover is not None and cover.isVisible():
                return label
        if lay.slides and lay.mirror is None and smw.canvas._state.blank is not BlankKind.NONE:
            return L.BLANK_SHOWN
        return chosen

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
        text = L.students_see(self._students_see().replace("&", "&&"))  # a lone & is a shortcut mark
        view.btn_source.setText(text)
        badge = badge_for(chosen)
        scene = active_scene(self.scenes, chosen, self.mode)
        code = smw.isVisible() and lay.mirror in (MIRROR_CODE, MIRROR_CODE_OUTPUT)
        view.set_code_size_visible(code)
        self.control_bar.apply(source=text, following=badge == "following", scene=scene, running=self._running, code=code)
        view.preview.set_badge(badge)
        view.btn_source.setToolTip(
            f"{text} · {L.FOLLOWING_YOU if badge == 'following' else L.FIXED}\n"
            "Students see: what is on the projector (Ctrl+Alt+P for the next view)"
        )
        view.btn_control.setText(L.my_screen(CONTROL_LABELS[self.mode]))
        output = self.projector_output() if (self._shown and smw.isVisible()) or self.disconnected else ""
        stage = getattr(w, "stage", None)  # A12: the Stage header says Preview or LIVE on Projector
        if stage is not None and hasattr(stage, "set_projection"):
            stage.set_projection((self.projector_output() or "") if smw.isVisible() and not self.disconnected else None)
        view.preview.set_heading(output)
        if self.disconnected:
            view.set_projector_status(None, connected=False)
        elif self._shown:
            view.set_projector_status(output, connected=True)
        else:
            view.set_projector_status(None, connected=True)  # one screen: no chip
        view.set_disconnected(self.disconnected)
        view.set_scene(scene)
        view.set_activity(self._activity())
        ov = w._stage_mode_overlay()
        view.set_tool_states(
            spotlight=bool(getattr(getattr(ov, "spotlight_machine", None), "active", False)),
            annotate=bool(getattr(ov, "armed", False)),
        )
        view._set_checked(view.btn_blank, w.controller.presentation.view_state().blank is not BlankKind.NONE)

    def _sync_control_bar(self) -> None:
        bar = self.control_bar
        if self._shown and self.mode != SLIDES:
            area = self._target
            if area is None:
                scr = self._w.screen() or QGuiApplication.primaryScreen()
                area = scr.availableGeometry() if scr is not None else QRect(0, 0, 1280, 720)
            bar.place_on(area)
            bar.show()
            bar.raise_()
            self._lend_row(bar.height() + 8 if self.mode == APP and not bar.moved_by_hand else 0)
        else:
            self._lend_row(0)
            bar._disarm()
            bar.hide()

    def _lend_row(self, height: int) -> None:
        """Beside the whole app the bar sits on a row of its own instead of over the toolbar."""
        chrome_ = getattr(self._w, "ribbon_chrome", None)
        if chrome_ is None:
            return
        row = chrome_.lend_utility_row(height)
        if height:
            if self._row is None:
                self._row = row
                row.installEventFilter(self)  # the layout may settle after the bar was placed
            QTimer.singleShot(0, self, lambda: self._sit_on(row))

    def _sit_on(self, row: QWidget) -> None:
        bar = self.control_bar
        if not bar.isVisible() or bar.moved_by_hand or self.mode != APP or not row.isVisible():
            return
        at = QRect(row.mapToGlobal(QPoint(0, 0)), row.size())
        if self._target is None or self._target.intersects(at):
            bar.move(at.center() - QPoint(bar.width() // 2 - 1, bar.height() // 2 - 1))

    @property
    def dual(self) -> bool:
        """The projector is on another screen, so the laptop holds every control."""
        return self._shown

    # -- actions
    def back_to_slides(self) -> None:
        """Slides on the projector now, whatever it showed (Ctrl+Alt+S). While the projector
        is lost, it is what the room gets as soon as it comes back."""
        if self.disconnected:
            self._w.controller.settings.set("display.projector_source", "slides")
            if self.snapshot is not None:
                self.snapshot = ShowSnapshot("slides", self.snapshot.mode, self.snapshot.slide, self.snapshot.step)
            self.sync_header()
            return
        self._w._set_projector_source("slides")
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
        self.view.btn_control.setText(L.my_screen(CONTROL_LABELS[self.mode]))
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
        if obj is self._row and event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            QTimer.singleShot(0, self, lambda: self._sit_on(self._row))
            return False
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
        act = self.view.control_actions.get(SLIDES)
        if act is not None and not act.isChecked():
            act.setChecked(True)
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
        self.view.control_actions[SLIDES].setChecked(True)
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
        hook = getattr(w, "_on_presenter_control_changed", None)
        if callable(hook):
            hook(False, SLIDES)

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
                    self.view.next._shown = None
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
            # Peeks are scaled to the label size, which is only known once the window is laid out.
            self.view.next._shown = None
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
        try:
            notes = self._w.workbench.notes_view.text()
        except Exception:
            notes = ""
        self.view.apply_state(st, notes, cue_text=self._cue_text())
        self.sync_header()
