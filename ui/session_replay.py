"""Session replay UI (P3-22): status-bar recording indicator, read-only time-travel viewer
with diff-against-now and searchable chapters, and the export preview.
"""
from __future__ import annotations

from datetime import datetime
from os.path import commonprefix
from pathlib import Path
from typing import Callable, Optional, Sequence

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from application.replay_export import default_file_name, plan_export
from application.replay_video import ReplayVideoOptions, ReplayVideoState
from application.session_recorder import RecorderState, RecordingViewState
from domain.session_timeline import Delta, Session, fmt_t, unified_diff
from ui import chrome
from ui.dialogs.help_dialogs import field
from ui.replay_frames import ReplayFrames
from ui.widgets.card_list import CardList
from ui.widgets.card_rows import CardRow, TickRow
from ui.widgets.controls import SearchField
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.info_line import InfoLine
from ui.widgets.player_bar import PlayerBar
from ui.widgets.scroll_card import ScrollCard


class RecordingIndicator(QWidget):
    """Always visible while recording or paused: ● REC mm:ss, Pause/Resume and a menu."""

    pause_requested = Signal()
    resume_requested = Signal()
    stop_requested = Signal()
    chapter_requested = Signal()
    delete_requested = Signal()
    replay_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.chip = chrome.chip(self, "REC", "chipLive")
        self.chip.setAccessibleName("Session recording")
        lay.addWidget(self.chip)
        self.btn_pause = QToolButton(self)
        self.btn_pause.setAutoRaise(True)
        self.btn_pause.clicked.connect(self._toggle_pause)
        lay.addWidget(self.btn_pause)
        self.btn_menu = QToolButton(self)
        self.btn_menu.setAutoRaise(True)
        self.btn_menu.setText("…")
        self.btn_menu.setAccessibleName("Recording options")
        self.btn_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        m = QMenu(self.btn_menu)
        m.addAction("Mark this moment…", self.chapter_requested.emit)
        m.addAction("Open Session replay…", self.replay_requested.emit)
        m.addSeparator()
        m.addAction("Stop Recording", self.stop_requested.emit)
        m.addAction("Delete This Session's Recording…", self.delete_requested.emit)
        self.btn_menu.setMenu(m)
        lay.addWidget(self.btn_menu)
        self._state = RecorderState.OFF
        self.apply(RecordingViewState())

    def _toggle_pause(self) -> None:
        (self.resume_requested if self._state is RecorderState.PAUSED else self.pause_requested).emit()

    def apply(self, st: RecordingViewState) -> None:
        self._state = st.state
        self.setVisible(st.state is not RecorderState.OFF)
        if st.state is RecorderState.OFF:
            return
        paused = st.state is RecorderState.PAUSED
        self.chip.setText(("PAUSED " if paused else "● REC ") + fmt_t(st.elapsed_s))
        chrome.set_chip_kind(self.chip, "chipWarning" if paused else ("chipError" if st.write_error else "chipLive"))
        self.chip.setToolTip("Session recording is paused" if paused else (
            f"Recording code changes and lecture events to .pw/session_timeline.jsonl"
            + (f"\nWrite problem: {st.write_error}" if st.write_error else "")))
        self.btn_pause.setText("Resume" if paused else "Pause")
        self.btn_pause.setAccessibleName("Resume recording" if paused else "Pause recording")
        chrome.decorate(self.btn_pause, "play" if paused else "timer", size=14)


_MOMENT_ICONS = {"slide": "presentation", "run": "play", "build": "hammer", "checkpoint": "flag", "chapter": "bookmark"}
_MANY = 8  # moments: more than this and a search helps


def _session_name(s: Session) -> str:
    """"24 December, 09:00 (48 min)\"."""
    minutes = max(1, round(s.duration / 60))
    try:
        when = datetime.fromisoformat(s.started)
    except ValueError:
        return f"{s.started or s.id} ({minutes} min)"
    year = "" if when.year == datetime.now().year else f" {when.year}"
    return f"{when.day} {when:%B}{year}, {when:%H:%M} ({minutes} min)"


def _count(n: int, one: str) -> str:
    return f"No {one}s" if not n else f"1 {one}" if n == 1 else f"{n:,} {one}s"


def _show_change(view: QPlainTextEdit, text: str) -> None:
    """Show this text and keep the place, moving only as far as the first changed line."""
    old = view.toPlainText()
    if text == old:
        return
    at, bar = len(commonprefix((old, text))), view.verticalScrollBar()
    place = bar.value()
    view.setPlainText(text)
    bar.setValue(place)
    cursor = view.textCursor()
    cursor.setPosition(min(at, view.document().characterCount() - 1))
    view.setTextCursor(cursor)
    view.ensureCursorVisible()


def _code_view(name: str, parent: QWidget) -> QPlainTextEdit:
    view = QPlainTextEdit(parent)
    view.setObjectName("reportText")
    view.setReadOnly(True)
    view.setFont(chrome.monospace_font())
    view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    view.setAccessibleName(name)
    return view


class ReplayDialog(DialogShell):
    """A file as it was at any time in a recorded lesson, what changed since, and the moments to jump to."""

    export_requested = Signal(object)  # Session
    video_requested = Signal(object)  # Session

    def __init__(self, sessions: Sequence[Session], current_text: Callable[[str], str],
                 parent: Optional[QWidget] = None, *, skipped_lines: int = 0) -> None:
        super().__init__("Session replay", parent=parent)
        self.resize(860, 484)
        self._sessions = [s for s in sessions if s.events]
        self._now = current_text
        self._times: list[float] = []
        self._seeking = False

        top = QHBoxLayout()
        top.setSpacing(12)
        self.session_combo = QComboBox(self)
        self.session_combo.setAccessibleName("Recorded session")
        for s in self._sessions:
            self.session_combo.addItem(_session_name(s), s.id)
        self.file_combo = QComboBox(self)
        self.file_combo.setAccessibleName("File")
        top.addLayout(field("Session", self.session_combo, self), 1)
        top.addLayout(field("File", self.file_combo, self), 1)
        self.body.addLayout(top)

        self.player = PlayerBar(self)
        self.btn_play, self.slider = self.player.btn_play, self.player.slider
        self.lbl_time, self.lbl_total = self.player.lbl_time, self.player.lbl_total
        self.slider.valueChanged.connect(self._render)
        self.body.addWidget(self.player)

        middle = QHBoxLayout()
        middle.setSpacing(12)
        left = QVBoxLayout()
        left.setSpacing(8)
        self.search = SearchField(self)
        self.search.setPlaceholderText("Find a moment")
        self.search.setAccessibleName("Find a moment")
        self.search.textChanged.connect(self._fill_chapters)
        left.addWidget(self.search)
        self.chapters = CardList("Moments in this session", self)
        self.chapters.setMinimumHeight(160)
        self.chapters.currentRowChanged.connect(self._go_to_moment)
        left.addWidget(self.chapters, 1)
        middle.addLayout(left, 3)
        right = QVBoxLayout()
        right.setSpacing(8)
        pills = QHBoxLayout()
        pills.setSpacing(4)
        self.btn_then = QPushButton("As it was", self)
        self.btn_since = QPushButton("Changes since", self)
        self.btn_since.setToolTip("What is different in the file now")
        group = QButtonGroup(self)
        for i, b in enumerate((self.btn_then, self.btn_since)):
            b.setObjectName("ghostButton")
            b.setCheckable(True)
            b.setAutoDefault(False)
            group.addButton(b)
            b.clicked.connect(lambda _c=False, page=i: self.views.setCurrentIndex(page))
            pills.addWidget(b)
        self.btn_then.setChecked(True)
        pills.addStretch(1)
        right.addLayout(pills)
        self.views = QStackedWidget(self)
        self.view = _code_view("The file at the chosen time", self.views)
        self.diff = _code_view("Changes from then to now", self.views)
        self.views.addWidget(self.view)
        self.views.addWidget(self.diff)
        self._then: Optional[str] = None  # the file at the chosen time
        self.views.currentChanged.connect(self._render_changes)
        right.addWidget(self.views, 1)
        middle.addLayout(right, 8)
        self.body.addLayout(middle, 1)

        self.lbl_note = InfoLine("", "warning", parent=self)
        self.lbl_note.setVisible(bool(skipped_lines))
        if skipped_lines:
            self.lbl_note.setText(f"{_count(skipped_lines, 'damaged line')} in the recording "
                                  f"{'was' if skipped_lines == 1 else 'were'} skipped.")
        self.body.addWidget(self.lbl_note)

        self.btn_export = self.add_button("Export web page", "ghostButton")
        self.btn_export.clicked.connect(lambda: self.session and self.export_requested.emit(self.session))
        self.btn_video = self.add_button("Export video", "ghostButton")
        self.btn_video.clicked.connect(lambda: self.session and self.video_requested.emit(self.session))
        self.buttons.addStretch(1)
        self.add_button("Close").clicked.connect(self.reject)

        self.session_combo.currentIndexChanged.connect(self._load_session)
        self.file_combo.currentIndexChanged.connect(self._load_file)
        if self._sessions:
            self.session_combo.setCurrentIndex(len(self._sessions) - 1)
            self._load_session()
        else:
            self.search.hide()
            self.lbl_note.say("Nothing has been recorded in this lesson yet. Press Record under Slide Show to start.")
            self.lbl_note.show()
            for w in (self.btn_export, self.btn_video, self.btn_play, self.slider, self.session_combo, self.file_combo,
                      self.btn_then, self.btn_since):
                w.setEnabled(False)

    @property
    def playing(self) -> bool:
        return self.player.playing

    @property
    def step_ms(self) -> int:
        return self.player.step_ms

    @step_ms.setter
    def step_ms(self, ms: int) -> None:
        self.player.step_ms = ms

    @property
    def session(self) -> Optional[Session]:
        i = self.session_combo.currentIndex()
        return self._sessions[i] if 0 <= i < len(self._sessions) else None

    def _load_session(self) -> None:
        s = self.session
        self.file_combo.blockSignals(True)
        self.file_combo.clear()
        files = s.files() if s else []
        names = [Path(f).name for f in files]
        for f, name in zip(files, names):
            self.file_combo.addItem(name if names.count(name) == 1 else f, f)
        self.file_combo.blockSignals(False)
        self.search.setVisible(s is not None and len(s.chapters()) > _MANY)
        self._fill_chapters()
        self._load_file()

    def _load_file(self) -> None:
        s = self.session
        self.player.set_playing(False)
        self._times = s.times(self.file_combo.currentData()) if s else []
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(0, len(self._times) - 1))
        self.slider.setValue(self.slider.maximum())
        self.slider.blockSignals(False)
        self._render()

    def _fill_chapters(self) -> None:
        s = self.session
        self._moments = s.search_chapters(self.search.text()) if s else []
        self.chapters.blockSignals(True)
        self.chapters.clear()
        for i, c in enumerate(self._moments):
            self.chapters.add(str(i), CardRow(_MOMENT_ICONS.get(c.kind, "bookmark"), c.label, fmt_t(c.t), self.chapters))
        self.chapters.blockSignals(False)
        self._mark_moment()

    def _go_to_moment(self, row: int) -> None:
        if 0 <= row < len(self._moments):
            self._seeking = True  # the next change may lie after the next moment: the chosen row stays
            try:
                self.seek(self._moments[row].t)
            finally:
                self._seeking = False

    def _mark_moment(self) -> None:
        """The last moment before the time now."""
        if self._seeking:
            return
        before = [i for i, c in enumerate(self._moments) if c.t <= self.time()]
        self.chapters.blockSignals(True)
        self.chapters.setCurrentRow(before[-1] if before else -1)
        self.chapters.blockSignals(False)

    def seek(self, t: float) -> None:
        idx = next((i for i, v in enumerate(self._times) if v >= t), len(self._times) - 1)
        self.slider.setValue(max(0, idx))
        self._render()

    def time(self) -> float:
        i = self.slider.value()
        return self._times[i] if 0 <= i < len(self._times) else 0.0

    def _render(self) -> None:
        s = self.session
        f = self.file_combo.currentData()
        if s is None or not f:
            return
        t = self.time()
        self.lbl_time.setText(fmt_t(t))
        self.lbl_total.setText(fmt_t(s.duration))
        self._mark_moment()
        self._then = s.text_at(f, t)
        _show_change(self.view, self._then if self._then is not None else "This file was not open yet.")
        self._render_changes()

    def _render_changes(self, *_args) -> None:
        """Only while its page is open: comparing a long file takes time, and playing asks twice a second."""
        f = self.file_combo.currentData()
        if f and self.views.currentWidget() is self.diff:
            _show_change(self.diff, unified_diff(self._then or "", self._now(f), old_label=f"{f} @ {fmt_t(self.time())}",
                                                 new_label=f"{f} now") or "Nothing has changed since then.")


def _file_rows(session: Session, card: ScrollCard, changed: Callable[[], None]) -> dict[str, TickRow]:
    """Every recorded file with its tick and how often it changed."""
    rows: dict[str, TickRow] = {}
    names = [Path(f).name for f in session.files()]
    for f, name in zip(session.files(), names):
        edits = sum(1 for e in session.events if isinstance(e, Delta) and e.file == f)
        row = TickRow(name if names.count(name) == 1 else f, _count(edits, "change"), card.card, on=True)
        row.lbl_title.setToolTip(f)
        row.box.toggled.connect(lambda _on: changed())
        card.add_row(row)
        rows[f] = row
    card.fit(3 * 56 + 12)
    return rows


class ExportPreviewDialog(DialogShell):
    """Exactly what goes into the web page, before anything is written."""

    def __init__(self, session: Session, parent: Optional[QWidget] = None, *, title: str = "Lecture replay") -> None:
        super().__init__("Export replay page", "A web page students can open offline.", parent=parent)
        self.resize(480, 412)
        self._session = session
        self.title = QLineEdit(title, self)
        self.body.addLayout(field("Title", self.title, self))
        self.files_card = ScrollCard("Files to include", self)
        self.rows = _file_rows(session, self.files_card, self.refresh)
        self.body.addWidget(self.files_card)
        self.lbl_promise = InfoLine("Private and speaker notes are never recorded.", "", "lock", self)
        self.body.addWidget(self.lbl_promise)
        self.body.addStretch(1)
        self.buttons.addStretch(1)
        self.add_button("Cancel", "ghostButton").clicked.connect(self.reject)
        self.btn_ok = self.add_button("Export", "primaryButton")
        self.btn_ok.clicked.connect(self.accept)
        self.refresh()

    def plan(self):
        excluded = [f for f, row in self.rows.items() if not row.box.isChecked()]
        return plan_export(self._session, title=self.title.text().strip() or "Lecture replay", exclude=excluded)

    def refresh(self) -> None:
        self.btn_ok.setEnabled(bool(self.plan().files))
        self.btn_ok.setToolTip("" if self.btn_ok.isEnabled() else "Tick at least one file first")


class ReplayVideoDialog(DialogShell):
    """Choose what goes into the video, then watch it being made."""

    def __init__(self, controller, session: Session, parent: Optional[QWidget] = None) -> None:
        super().__init__("Export replay video", "Shows the code, slides and runs. Drawings aren't included.", parent=parent)
        self.c = controller
        self.resize(480, 500)
        self.title = QLineEdit("Lecture replay", self)
        self.body.addLayout(field("Title", self.title, self))
        self.files_card = ScrollCard("Files to show", self)
        self.body.addLayout(field("Files to show", self.files_card, self))
        self.file_checks: list[QCheckBox] = []
        self.size_combo = QComboBox(self)
        self.size_combo.setAccessibleName("Video size")
        self.size_combo.addItem("720p, smaller file", (1280, 720))
        self.size_combo.addItem("1080p, sharper text", (1920, 1080))
        self.body.addLayout(field("Size", self.size_combo, self))
        sound = QWidget(self)
        row = QHBoxLayout(sound)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.audio = QLineEdit(sound)
        self.audio.setReadOnly(True)
        self.audio.setPlaceholderText("No sound")
        self.audio.setAccessibleName("Sound recording")
        self.btn_audio = QPushButton("Choose", sound)
        self.btn_audio.setAutoDefault(False)
        self.btn_audio.setAccessibleName("Choose a sound recording")
        self.btn_audio.setToolTip("A recording of your voice that starts when the session recording started")
        self.btn_audio.clicked.connect(self._pick_audio)
        row.addWidget(self.audio, 1)
        row.addWidget(self.btn_audio)
        self.body.addLayout(field("Sound (optional)", sound, self))
        self.progress = QProgressBar(self)
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.setVisible(False)
        self.body.addWidget(self.progress)
        self.lbl_state = InfoLine("", parent=self)
        self.lbl_state.setAccessibleName("Status")
        self.lbl_state.hide()
        self.body.addWidget(self.lbl_state)
        self.body.addStretch(1)
        self.buttons.addStretch(1)
        self.btn_close = self.add_button("Cancel", "ghostButton")
        self.btn_close.clicked.connect(self.reject)
        self.btn_cancel = self.add_button("Stop")
        self.btn_cancel.setToolTip("Stop making the video. Nothing is saved.")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_export = self.add_button("Export video", "primaryButton")
        self.btn_export.clicked.connect(self.export)
        self.pick_path: Callable[[], str] = self._pick_path
        self._running = False
        self._sub = self.c.bus.subscribe(ReplayVideoState, self.apply)
        self.set_session(session)

    def _say(self, text: str, tone: str = "") -> None:
        self.lbl_state.say(text, tone)
        self.lbl_state.setVisible(bool(text))

    def set_session(self, session: Session) -> None:
        self._session = session
        self.files_card.clear()
        self._rows = _file_rows(session, self.files_card, self.refresh)
        self.file_checks = [row.box for row in self._rows.values()]
        self.refresh()

    def _chosen(self) -> list[str]:
        return [f for f, row in self._rows.items() if row.box.isChecked()]

    def refresh(self) -> None:
        ready = bool(self.c.replay_video.ffmpeg_path())
        self.btn_export.setEnabled(ready and bool(self._chosen()) and not self._running)
        if not ready:
            self._say("Making a video needs ffmpeg, a free program that is not part of ReplSlide. "
                      "Install it, or choose where it is in Settings > Clip Studio.", "warning")

    def export(self) -> None:
        path = self.pick_path()
        if not path:
            return
        if not path.lower().endswith(".mp4"):
            path += ".mp4"
        w, h = self.size_combo.currentData()
        frames = ReplayFrames(self._session, self._chosen(), title=self.title.text().strip() or "Lecture replay",
                              slide_picture=self.c.slide_picture_for)
        self.c.replay_video.start(self._session, Path(path), frames,
                                  ReplayVideoOptions(width=w, height=h, audio_path=self.audio.text()))

    def _cancel(self) -> None:
        self._say("Stopping…")
        self.c.replay_video.cancel()

    def apply(self, st: ReplayVideoState) -> None:
        self._running = st.running
        self.progress.setVisible(st.running)
        self.progress.setValue(int(st.progress * 1000))
        self.btn_cancel.setVisible(st.running)
        self.btn_close.setVisible(not st.running)
        self.refresh()
        if st.running:
            self._say(f"Making the video… {int(st.progress * 100)}%")
        elif st.error:
            stopped = st.error == "Cancelled."
            self._say("Cancelled. Nothing was saved." if stopped else st.error, "" if stopped else "error")
        elif st.video:
            self._say(f"Saved {Path(st.video).name} in {Path(st.video).parent}.", "success")
            self.btn_close.setText("Close")

    def _pick_audio(self) -> None:
        chosen, _f = QFileDialog.getOpenFileName(self, "Choose a sound recording", "", "Sound (*.wav *.mp3 *.m4a *.aac *.ogg *.flac)")
        self.audio.setText(chosen)

    def _pick_path(self) -> str:
        name = str(Path(default_file_name(self._session)).with_suffix(".mp4"))
        path, _f = QFileDialog.getSaveFileName(self, "Export replay video", name, "Video (*.mp4)")
        return path

    def done(self, r: int) -> None:  # noqa: D401 - QDialog API
        if self.c.replay_video.busy:
            self.c.replay_video.cancel()
            self.c.replay_video.join(10.0)
        self._sub.unsubscribe()
        super().done(r)


class MainWindowReplay:
    """Thin glue so main_window.py only needs a few lines (P3-22)."""

    def __init__(self, window) -> None:
        self.w = window
        self.c = window.controller
        self.indicator = RecordingIndicator(window.statusBar())
        window.statusBar().addPermanentWidget(self.indicator)
        self.indicator.pause_requested.connect(lambda: self._rec() and self._rec().pause())
        self.indicator.resume_requested.connect(lambda: self._rec() and self._rec().resume())
        self.indicator.stop_requested.connect(self.c.stop_session_recording)
        self.indicator.chapter_requested.connect(self.add_chapter)
        self.indicator.delete_requested.connect(self.delete_current)
        self.indicator.replay_requested.connect(self.open_replay)
        self.c.bus.subscribe(RecordingViewState, self.indicator.apply)
        # ask / pick hooks are injectable for tests
        self.ask_text: Callable[[str, str], Optional[str]] = self._ask_text
        self.confirm: Callable[[str, str], bool] = self._confirm
        self.pick_save_path: Callable[[str], Optional[str]] = self._pick_save_path
        self.exec_dialogs = True

    def _rec(self):
        return self.c.recorder

    # -- commands
    def toggle_recording(self) -> None:
        rec = self._rec()
        if rec is not None and rec.state is not RecorderState.OFF:
            self.c.stop_session_recording()
            self.w.toast.show_toast("Recording stopped. Open Session replay to look at it again.")
            return
        try:
            self.c.start_session_recording()
        except Exception as exc:  # no project / read-only
            self.w.toast.show_toast(str(getattr(exc, "user_message", exc)))
            return
        self.w.toast.show_toast("Recording this session (code and lecture events only). Pause or delete it from the status bar.")

    def add_chapter(self) -> bool:
        rec = self._rec()
        if rec is None or rec.state is not RecorderState.RECORDING:
            self.w.toast.show_toast("Start recording first, then mark moments.")
            return False
        label = self.ask_text("Mark this moment", "What should it be called?")
        return bool(label) and rec.mark("chapter", label.strip())

    def delete_current(self) -> bool:
        rec = self._rec()
        if rec is None or not rec.session_id:
            return False
        if not self.confirm("Delete Recording",
                            "Delete this session's recording? This removes it from the project and cannot be undone."):
            return False
        rec.delete_session()
        self.w.toast.show_toast("This session's recording was deleted.")
        return True

    def open_replay(self) -> Optional[ReplayDialog]:
        store = self.c.timeline_store()
        if store is None:
            return None
        rec = self._rec()
        if rec is not None:
            rec.flush()
        from domain.session_timeline import parse_text

        sessions, bad = parse_text(store.read_text())
        dlg = ReplayDialog(sessions, self.c.buffer_text, self.w, skipped_lines=bad)
        dlg.export_requested.connect(self.export)
        dlg.video_requested.connect(self.export_video)
        if self.exec_dialogs:
            dlg.exec()
        return dlg

    def export(self, session: Session) -> Optional[str]:
        from application.replay_export import default_file_name, render_html

        dlg = ExportPreviewDialog(session, self.w)
        if self.exec_dialogs and dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        path = self.pick_save_path(default_file_name(session))
        if not path:
            return None
        self.c.write_text_file(path, render_html(session, dlg.plan()))
        self.w.toast.show_toast("Replay exported. It opens in any browser, offline.")
        return path

    def export_video(self, session: Session) -> ReplayVideoDialog:
        dlg = ReplayVideoDialog(self.c, session, self.w)
        if self.exec_dialogs:
            dlg.exec()
            dlg.deleteLater()
        return dlg

    # -- default (interactive) hooks
    def _ask_text(self, title: str, label: str) -> Optional[str]:
        from PySide6.QtWidgets import QInputDialog

        text, ok = QInputDialog.getText(self.w, title, label)
        return text if ok and text.strip() else None

    def _confirm(self, title: str, text: str) -> bool:
        from PySide6.QtWidgets import QMessageBox

        return QMessageBox.question(self.w, title, text) == QMessageBox.StandardButton.Yes

    def _pick_save_path(self, name: str) -> Optional[str]:
        from PySide6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getSaveFileName(self.w, "Export replay page", name, "Web page (*.html)")
        return path or None
