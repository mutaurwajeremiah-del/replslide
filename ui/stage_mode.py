from __future__ import annotations

import logging
from typing import Optional

from PySide6.QtCore import QEvent, QPoint, QPropertyAnimation, QRect, QTimer, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QGuiApplication, QRegion, QScreen
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from application.presenter_timer import format_clock, timer_display_seconds
from application.projector_layout import (
    MIRROR_CODE,
    MIRROR_CODE_OUTPUT,
    MIRROR_OUTPUT,
    PROJECTOR_SOURCES,
    SOURCE_LABELS,
    ProjectorLayout,
)
from contracts.enums import BackendMode, SessionState, WindowMode
from contracts.ports import Clock, Scheduler
from contracts.view_states import PresentationViewState
from ui import chrome, motion
from ui.labels import presenter as L
from ui.overlays.stage_overlay_window import StageOverlayWindow, raise_topmost, set_window_owner
from ui.panes.stage_pane import _StageCanvas
from ui.projector_code import LINES_FULL, LINES_WITH_OUTPUT
from ui.projector_mirror import ProjectorMirror
from ui.projector_output import ProjectorOutputView


_log = logging.getLogger(__name__)


def _screen_for(rect: QRect) -> Optional[QScreen]:
    """The screen showing ``rect``: by its centre, else by the largest overlap. Right after
    a display is connected screenAt() can miss it while the screen list already has it."""
    found = QGuiApplication.screenAt(rect.center())
    if found is not None:
        return found
    best, area = None, 0
    for scr in QGuiApplication.screens():
        inter = scr.geometry().intersected(rect)
        if inter.width() * inter.height() > area:
            best, area = scr, inter.width() * inter.height()
    return best


class StageModeWindow(QWidget):
    """The projector, ReplSlide Stage (F11): full screen on the extended display.

    It shows slides, a live mirror of code / output / whiteboard / image, or slides and a
    mirror side by side ("Projector shows"). With live PowerPoint the windowed slide show
    is placed over the slides region, so PowerPoint keeps rendering animations while the
    app drives it. Auto-hiding presenter pill and 2.5 s cursor hide (D4.3).
    """

    exit_requested = Signal()
    next_requested = Signal()
    prev_requested = Signal()
    spotlight_toggled = Signal()
    annotate_toggled = Signal()
    alignment_changed = Signal(object, float)
    slides_region_hidden = Signal()  # the layout has no slide region: park live PowerPoint
    goto_requested = Signal()
    timer_requested = Signal()
    source_chosen = Signal(str)  # a "Projector shows" choice made from the pill
    closing = Signal()  # still up: last chance to take PowerPoint's show out of this window

    def __init__(
        self,
        clock: Clock,
        scheduler: Scheduler,
        owner: Optional[QWidget] = None,
    ) -> None:
        super().__init__(owner, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("stageModeWindow")
        self.setAccessibleName("ReplSlide Stage projector")
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Which code file the room is looking at, in that file's colour (code and output
        # views only: with slides on screen it would push the live show out of place).
        self.caption = QLabel(self)
        self.caption.setObjectName("projectorCaption")
        self.caption.setTextFormat(Qt.TextFormat.RichText)
        self.caption.setAccessibleName("Code file shown")
        # Wrap instead of widening: a long caption ("a vs b vs c ... runtime against input
        # size") used to set the window's minimum width and push it past the projector screen.
        self.caption.setWordWrap(True)
        self.caption.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.caption.setMinimumWidth(0)
        self.caption.hide()
        root.addWidget(self.caption)
        self._caption_html = ""

        self.body = QWidget(self)
        self.body.setObjectName("projectorBody")
        # Slides on the left; on the right the copied surface above the program output.
        body = QGridLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self._body_grid = body
        root.addWidget(self.body, 1)

        self.canvas = _StageCanvas(self.body)
        self.canvas.on_projector = True
        self.canvas.set_reduced_motion(True)
        self.canvas.setMouseTracking(True)
        self.canvas.geometry_changed.connect(self._emit_alignment)
        body.addWidget(self.canvas, 0, 0, 2, 1)

        self.mirror = ProjectorMirror(self.body)
        self.mirror.setMouseTracking(True)
        self.mirror.hide()
        body.addWidget(self.mirror, 0, 1)

        # "Output": program output and the @viz animation, drawn at projector size. Under
        # the code for "Code + Output", so the room reads the output itself, not a copy of
        # the laptop's terminal with its input box and buttons.
        self.output_view = ProjectorOutputView(self.body)
        self.output_view.setMouseTracking(True)
        self.output_view.hide()
        body.addWidget(self.output_view, 1, 1)
        body.setColumnStretch(0, 1)
        body.setColumnStretch(1, 0)  # slides only at first; an empty column with stretch still takes half
        self._layout = ProjectorLayout(source="slides", slides=True, mirror=None)

        # Ink and Spotlight live in a top-level tool window that tracks the slide canvas. A
        # translucent native child (the old design) is drawn 480 px left of its place on a
        # projector whose screen origin isn't 0: Qt's layered-window flush maps the child's
        # parent-relative rect as if it were global, and it covered most of the live slide.
        self._ink_window = StageOverlayWindow(clock, scheduler, {}, self)
        self._ink_window.setObjectName("stageModeInkWindow")
        self._ink_window.setAccessibleName("Projector annotation overlay")
        self._ink_window.raised_topmost.connect(self.lift_above_slideshow)
        self.overlay = self._ink_window.overlay
        self.overlay.set_content_rect_provider(self._stage_content_rect)
        self.canvas.geometry_changed.connect(self.overlay.update)
        self.canvas.geometry_changed.connect(self._place_overlay)

        # Auto-hiding bottom Presenter Pill
        self.pill = QFrame(self)
        self.pill.setObjectName("stagePill")
        self.pill.setFixedHeight(48)
        pl = QHBoxLayout(self.pill)
        pl.setContentsMargins(10, 8, 10, 8)
        pl.setSpacing(4)

        self.btn_prev = self._pill_button("chevron-left", "Previous step", "Previous (Left / PageUp)")
        self.btn_prev.clicked.connect(self.prev_requested.emit)
        self.lbl_slide = QLabel("0 of 0", self.pill)
        self.lbl_slide.setObjectName("rowTitle")
        self.lbl_slide.setAccessibleName("Slide")
        pl.addWidget(self.lbl_slide)
        self.btn_next = self._pill_button("chevron-right", "Next step", "Next (Right / PageDown / Space)")
        self.btn_next.clicked.connect(self.next_requested.emit)
        self._pill_rule()

        # "Projector shows": slides, a live surface, or both side by side.
        self.btn_source = self._pill_button("monitor", L.STUDENTS_SEE, "")
        self.btn_source.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_source.setProperty("noArrow", "true")
        self.source_menu = QMenu(self.btn_source)
        self._source_group = QActionGroup(self.source_menu)
        self._source_group.setExclusive(True)
        self._source_actions: dict[str, QAction] = {}
        for key in PROJECTOR_SOURCES:
            act = self.source_menu.addAction(SOURCE_LABELS[key])
            act.setCheckable(True)
            act.setData(key)
            self._source_group.addAction(act)
            self._source_actions[key] = act
            act.triggered.connect(lambda _checked=False, k=key: self.source_chosen.emit(k))
        self.btn_source.setMenu(self.source_menu)
        self._say_source(L.students_see(L.STUDENTS_SEE_CHOICES["slides"]))

        # P1-6 (S-02): ink straight from the F11 pill.
        self.btn_annot = self._pill_button("highlighter", "Toggle annotation", "Draw (Ctrl+Shift+M): 1 red, 2 green, 3 highlight")
        self.btn_annot.setCheckable(True)
        self.btn_annot.clicked.connect(self.annotate_toggled.emit)
        self.btn_spot = self._pill_button("spotlight", "Toggle Spotlight", "Spotlight (Ctrl+Shift+L)")
        self.btn_spot.clicked.connect(self.spotlight_toggled.emit)
        self.btn_goto = self._pill_button("layout-grid", "Go to slide", "Go to slide (Alt+G)")
        self.btn_goto.clicked.connect(self.goto_requested.emit)
        self._pill_rule()

        self.btn_timer = self._pill_button("timer", "Start or pause the timer", "Start or pause the timer")
        self.btn_timer.clicked.connect(self.timer_requested.emit)
        self.lbl_timer = QLabel("00:00", self.pill)
        self.lbl_timer.setObjectName("rowTitle")
        self.lbl_timer.setAccessibleName("Presenter timer")
        motion.apply_tabular_digits(self.lbl_timer)
        pl.addWidget(self.lbl_timer)
        self._pill_rule()

        self.btn_exit = self._pill_button("x", "Close the projector", "Close the projector (Esc)")
        self.btn_exit.clicked.connect(self.exit_requested.emit)

        self.pill.adjustSize()
        self.pill.raise_()

        # P1-6 (S-05): fade the pill in and out with the motion tokens.
        self.fade_ms = 180  # MainWindow sets motion_ms("panel"), or 0 for reduced motion
        self._pill_opacity = QGraphicsOpacityEffect(self.pill)
        self._pill_opacity.setOpacity(1.0)
        self.pill.setGraphicsEffect(self._pill_opacity)
        self._pill_anim = QPropertyAnimation(self._pill_opacity, b"opacity", self)
        self._pill_anim.setEasingCurve(motion.ease_out())
        self._pill_anim.finished.connect(self._on_fade_finished)
        self._fading_out = False

        # P1-6 (S-03): in live PowerPoint mode the slideshow HWND covers this window, so the
        # pill moves into its own frameless, topmost, non-activating tool window.
        self._live = False
        # While the Presenter View is open on the lecturer's own screen it carries these
        # controls, so the audience never sees the pill.
        self._controls_elsewhere = False
        self._pill_host = QWidget(
            self,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self._pill_host.setObjectName("stageModePillHost")
        self._pill_host.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._pill_host.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._pill_host.hide()

        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.setInterval(2500)
        self._idle_timer.timeout.connect(self._on_idle_timeout)

        self.installEventFilter(self)
        self.canvas.installEventFilter(self)
        self.mirror.installEventFilter(self)
        self.output_view.installEventFilter(self)
        self.output_view.text.installEventFilter(self)
        self.output_view.viz.installEventFilter(self)

    def _pill_button(self, icon: str, name: str, tip: str) -> QToolButton:
        b = QToolButton(self.pill)
        b.setObjectName("floatingBarButton")
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        b.setAccessibleName(name)
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        chrome.bind_icon(b, icon, role="text", size=16)
        self.pill.layout().addWidget(b)
        return b

    def _pill_rule(self) -> None:
        line = chrome.divider(self.pill)
        line.setFixedHeight(20)
        self.pill.layout().addWidget(line)

    def _say_source(self, text: str) -> None:
        """The button shows only a picture; what students see now is its text and its tooltip."""
        self.btn_source.setText(text)
        self.btn_source.setToolTip(f"{text} (Ctrl+Alt+P for the next view)")

    # -- projector layout ---------------------------------------------------

    @property
    def projector_layout(self) -> ProjectorLayout:
        return self._layout

    def set_projector_layout(self, layout: ProjectorLayout, chosen: str) -> None:
        """Show slides, a mirrored surface, or both; ``chosen`` is the menu entry (may be Follow)."""
        act = self._source_actions.get(chosen)
        if act is not None:
            act.setChecked(True)
        label = L.students_see(SOURCE_LABELS.get(layout.source, layout.source))
        # v2.1: say "following you" in words, not only by a different prefix.
        self._say_source(label + (f" · {L.FOLLOWING_YOU.lower()}" if chosen == "follow" else ""))
        self._reposition_pill()
        if layout == self._layout:
            return
        self._layout = layout
        self.canvas.setVisible(layout.slides)
        with_output = layout.mirror in (MIRROR_OUTPUT, MIRROR_CODE_OUTPUT)
        copied = {MIRROR_CODE_OUTPUT: MIRROR_CODE, MIRROR_OUTPUT: None}.get(layout.mirror, layout.mirror)
        self.output_view.setVisible(with_output)
        self.output_view.set_under_code(with_output and copied is not None)
        self.mirror.setVisible(copied is not None)
        self.mirror.set_surface(copied)
        both = with_output and copied is not None
        self.mirror.code.set_lines_on_screen(
            LINES_WITH_OUTPUT if both else LINES_FULL, self.body.height if both else None)
        grid = self._body_grid
        rows = (70, 30) if copied is not None and with_output else (0, 1) if with_output else (1, 0)
        grid.setRowStretch(0, rows[0])
        grid.setRowStretch(1, rows[1])
        grid.setColumnStretch(0, 1 if layout.slides else 0)
        grid.setColumnStretch(1, 1 if (copied is not None or with_output) else 0)
        self._sync_caption()
        self._place_overlay()
        self._emit_alignment()

    def set_caption(self, html: str) -> None:
        """Rich-text caption over code and output views ('' hides it)."""
        self._caption_html = html or ""
        self._sync_caption()

    def _sync_caption(self) -> None:
        show = bool(self._caption_html) and not self._layout.slides and self._layout.mirror is not None
        if show:
            self.caption.setText(self._caption_html)
        if show != (not self.caption.isHidden()):
            self.caption.setVisible(show)

    def enter_on_geometry(self, screen_rect: QRect, screen: Optional[QScreen] = None) -> None:
        # The native window can exist before the first show (the live-show host takes its
        # winId early), and Qt then keeps it on the screen it was created on: setGeometry
        # alone would full-screen it on the laptop. Move the QWindow to the target screen first.
        target = screen if screen is not None else _screen_for(screen_rect)
        self._wanted_screen = target
        self._place_on(target, screen_rect)
        self.setFocus()  # not a button: Space on the projector means Next
        self._reposition_pill()
        self._wake_controls()
        self._emit_alignment()
        # Re-place the pill, ink window and embedded show once the move has settled.
        QTimer.singleShot(0, self, self._resync_native_children)
        QTimer.singleShot(250, self, self._check_landed_screen)

    def _place_on(self, target: Optional[QScreen], screen_rect: QRect) -> None:
        handle = self.windowHandle()
        if handle is not None:
            if self.isFullScreen():
                self.showNormal()
            if target is not None and handle.screen() is not target:
                handle.setScreen(target)
            handle.setGeometry(screen_rect)
        self.setGeometry(screen_rect)
        self.showFullScreen()
        self._choose_owner(screen_rect)

    def _choose_owner(self, screen_rect: QRect) -> None:
        """On its own screen the projector belongs to nobody: minimising the main window took the
        slides away from the room (v2.9.0 live round). On the main window's screen it stays
        owned, so the main window can't cover it. Needed after every show (see set_window_owner)."""
        main = self.parentWidget()
        if main is None or main.screen() is None:
            return
        shares_screen = main.screen().geometry().intersects(screen_rect)
        set_window_owner(int(self.winId()), int(main.winId()) if shares_screen else 0)

    def _check_landed_screen(self) -> None:
        """A projector plugged in after ReplSlide started got the slides full screen on the
        laptop (2.0.3 live check): put the window where it was sent if it went elsewhere."""
        target = getattr(self, "_wanted_screen", None)
        if target is None or not self.isVisible():
            return
        landed = self.screen()
        if landed is target:
            _log.info("Projector on %s.", target.name())
            return
        _log.warning(
            "Projector opened on %s instead of %s; moving it.",
            landed.name() if landed is not None else "?", target.name(),
        )
        self._wanted_screen = None  # one correction, no loop
        self._place_on(target, target.geometry())
        QTimer.singleShot(0, self, self._resync_native_children)

    def _resync_native_children(self) -> None:
        if not self.isVisible():
            return
        self._place_overlay()
        self._reposition_pill()
        self._emit_alignment()

    def apply_theme(self, colors: dict[str, str], annot_colors: dict[str, str], spot_tokens: dict[str, object]) -> None:
        self.canvas.set_colors(colors)
        self.mirror.set_colors(colors.get("stage-letterbox", "black"), colors.get("border", "darkgray"),
                               paper=colors.get("ed-bg") or colors.get("surface", "white"))
        self.mirror.code.set_colors(colors)
        self.output_view.set_colors(colors)
        self._caption_colors = (colors.get("surface", "black"), colors.get("text", "white"))
        self._style_caption()
        self.overlay.set_colors(annot_colors)
        self.overlay.set_spotlight_tokens(spot_tokens)

    def apply_state(self, state: PresentationViewState) -> None:
        self.canvas.apply_state(state)
        self.lbl_slide.setText(f"{state.slide_index} of {state.slide_count}")
        self.lbl_timer.setText(format_clock(timer_display_seconds(state.timer)))
        self._reposition_pill()
        self._emit_alignment()

    def _live_show_running(self) -> bool:
        st = self.canvas._state
        return (
            st.backend_mode is BackendMode.COM_LIVE
            and st.session_state is SessionState.RUNNING
            and st.window_mode is WindowMode.ALIGNED
        )

    def _emit_alignment(self) -> None:
        if not self.isVisible():
            self.canvas.set_live_embedded(False)
            return
        if self._layout.slides:
            live = self._live_show_running()
            self.canvas.set_live_embedded(live)
            if live:
                # Live PowerPoint moves into the projector's slide region, filling it.
                self.alignment_changed.emit(self.canvas.embed_target(), float(self.devicePixelRatioF()))
        else:
            self.canvas.set_live_embedded(False)
            self.slides_region_hidden.emit()

    def _place_overlay(self) -> None:
        """Ink and Spotlight here cover the slide region; mirrored surfaces carry their own."""
        if self._layout.slides and self.isVisible():
            self._update_ink_mask()
            self._ink_window.attach_widget(self.canvas)
            self.lift_above_slideshow()
        else:
            self._ink_window.detach()

    def _update_ink_mask(self) -> None:
        """Outside live mode the pill is our child, under the ink window: keep its area clickable."""
        if self._live or self._controls_elsewhere:
            self._ink_window.clearMask()
            return
        canvas_tl = self.canvas.mapTo(self, QPoint(0, 0))
        hole = QRect(self.pill.mapTo(self, QPoint(0, 0)) - canvas_tl, self.pill.size())
        full = QRegion(0, 0, max(1, self.canvas.width()), max(1, self.canvas.height()))
        self._ink_window.setMask(full.subtracted(QRegion(hole)))

    def _reposition_pill(self) -> None:
        self.pill.adjustSize()
        x = max(8, (self.width() - self.pill.width()) // 2)
        y = max(8, self.height() - self.pill.height() - 30)
        if self._live:
            top_left = self.mapToGlobal(self.rect().topLeft())
            self._pill_host.setGeometry(top_left.x() + x, top_left.y() + y, self.pill.width(), self.pill.height())
            self.pill.move(0, 0)
        else:
            self.pill.move(x, y)
        self._update_ink_mask()

    # -- live PowerPoint (S-03) ------------------------------------------------

    @property
    def live_mode(self) -> bool:
        return self._live

    @property
    def controls_elsewhere(self) -> bool:
        return self._controls_elsewhere

    def set_controls_elsewhere(self, on: bool) -> None:
        """Hide the pill from the projector while the Presenter View carries its controls."""
        on = bool(on)
        if on == self._controls_elsewhere:
            return
        self._controls_elsewhere = on
        if on:
            self._pill_anim.stop()
            self._fading_out = False
            self.pill.hide()
            self._pill_host.hide()
            self._update_ink_mask()
        elif self.isVisible():
            self._wake_controls()
            self._update_ink_mask()

    def set_live_mode(self, live: bool) -> None:
        """Host the pill in a topmost tool window while PowerPoint's slideshow covers us."""
        live = bool(live)
        if live and self._fading_out:
            # A fade-out in flight would hide the pill for good: in live mode it never re-wakes.
            self._pill_anim.stop()
            self._fading_out = False
            self._pill_opacity.setOpacity(1.0)
        if live == self._live:
            if live:
                self.lift_above_slideshow()
            return
        self._live = live
        visible = self.pill.isVisible()
        self.pill.setParent(self._pill_host if live else self)
        if live and self.isVisible() and not self._controls_elsewhere:
            self._pill_host.show()
        elif not live:
            self._pill_host.hide()
        self._reposition_pill()
        if (visible or self.isVisible()) and not self._controls_elsewhere:
            self.pill.show()
            self.pill.raise_()
        self.lift_above_slideshow()

    def lift_above_slideshow(self) -> None:
        if self._live and self._pill_host.isVisible():
            raise_topmost(int(self._pill_host.winId()))

    def set_annotation_checked(self, on: bool) -> None:
        self.btn_annot.blockSignals(True)
        self.btn_annot.setChecked(bool(on))
        self.btn_annot.blockSignals(False)

    # -- pill visibility + fade (S-05) ---------------------------------------

    def _fade(self, target: float) -> None:
        self._pill_anim.stop()
        dur = 0 if self.fade_ms <= 0 else min(
            int(self.fade_ms),
            motion.duration_for(
                "panel",
                exiting=target < 0.5,
                allow_reduced_opacity=True,
            ),
        )
        if dur <= 0:
            self._pill_opacity.setOpacity(target)
            self._on_fade_finished()
            return
        self._pill_anim.setEasingCurve(motion.ease_out())
        self._pill_anim.setDuration(dur)
        self._pill_anim.setStartValue(self._pill_opacity.opacity())
        self._pill_anim.setEndValue(target)
        self._pill_anim.start()

    def _on_fade_finished(self) -> None:
        if self._fading_out:
            self._fading_out = False
            self.pill.hide()
            if self._live:
                self._pill_host.hide()

    def _wake_controls(self) -> None:
        self.unsetCursor()
        if self._controls_elsewhere:
            self._idle_timer.start()  # still hide the cursor again after a while
            return
        self._fading_out = False
        if not self.pill.isVisible():
            self._pill_opacity.setOpacity(0.0)
        if self._live and self.isVisible():
            self._pill_host.show()
        self.pill.show()
        self.pill.raise_()
        self.lift_above_slideshow()
        self._fade(1.0)
        self._idle_timer.start()

    def _on_idle_timeout(self) -> None:
        if self._controls_elsewhere:
            if not self.overlay.spotlight_machine.active and not self.overlay.armed:
                self.setCursor(Qt.CursorShape.BlankCursor)
            return
        if self._live:
            # PowerPoint's window swallows mouse moves, so a hidden pill could never be
            # woken again: in live mode it stays up (it is small and bottom-centred).
            return
        if not self.pill.underMouse():
            self._fading_out = True
            self._fade(0.0)
            if not self.overlay.spotlight_machine.active and not self.overlay.armed:
                self.setCursor(Qt.CursorShape.BlankCursor)

    def _stage_content_rect(self) -> tuple[float, float, float, float]:
        r = self.canvas.slide_viewport_rect()
        offset = self.overlay.mapFromGlobal(self.canvas.mapToGlobal(QPoint(0, 0)))
        return (
            float(r.x() + offset.x()),
            float(r.y() + offset.y()),
            float(max(1, r.width())),
            float(max(1, r.height())),
        )

    def _style_caption(self) -> None:
        bg, fg = getattr(self, "_caption_colors", ("black", "white"))
        px = max(16, self.height() // 30)
        self.caption.setStyleSheet(
            f"QLabel#projectorCaption {{ background: {bg}; color: {fg}; font-size: {px}px;"
            f" padding: {px // 3}px {px}px; }}"
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._style_caption()
        self.body.layout().activate()
        self._place_overlay()
        self._reposition_pill()

    def set_key_router(self, router) -> None:
        """Send keys through the app's central keyboard router (B/W, Spotlight, G, T ...)."""
        self._key_router = router

    def keyPressEvent(self, event) -> None:
        router = getattr(self, "_key_router", None)
        if router is not None and router(event):
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_F11):
            self.exit_requested.emit()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Right, Qt.Key.Key_PageDown, Qt.Key.Key_Space):
            self.next_requested.emit()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_PageUp, Qt.Key.Key_Backspace):
            self.prev_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.MouseMove:
            self._wake_controls()
        return super().eventFilter(watched, event)

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        if self._live:
            self._reposition_pill()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self, self._place_overlay)

    def hideEvent(self, event) -> None:
        self._ink_window.detach()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:
        self.closing.emit()
        self._ink_window.detach()
        self.canvas.set_live_embedded(False)
        self._idle_timer.stop()
        self._pill_anim.stop()
        if self._live:
            self.set_live_mode(False)
        self.unsetCursor()
        super().closeEvent(event)
