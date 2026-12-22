"""Session replay UI (P3-22): status-bar recording indicator, read-only time-travel viewer
with diff-against-now and searchable chapters, and the export preview.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSlider,
    QSplitter,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from application.replay_export import default_file_name, plan_export
from application.replay_video import ReplayVideoOptions, ReplayVideoState
from application.session_recorder import RecorderState, RecordingViewState
from domain.session_timeline import Session, fmt_t, unified_diff
from ui import chrome
from ui.replay_frames import ReplayFrames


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
        m.addAction("Add Chapter…", self.chapter_requested.emit)
        m.addAction("Open Session Replay…", self.replay_requested.emit)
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


class ReplayDialog(QDialog):
    """Read-only view of a file at time T, a diff against now, and searchable chapters."""

    export_requested = Signal(object)  # Session
    video_requested = Signal(object)  # Session

    def __init__(self, sessions: Sequence[Session], current_text: Callable[[str], str],
                 parent: Optional[QWidget] = None, *, skipped_lines: int = 0) -> None:
        super().__init__(parent)
        self.setWindowTitle("Session Replay")
        self.resize(980, 640)
        self._sessions = [s for s in sessions if s.events]
        self._now = current_text
        self._times: list[float] = []
        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        self.session_combo = QComboBox(self)
        self.session_combo.setAccessibleName("Recorded session")
        for s in self._sessions:
            self.session_combo.addItem(f"{s.started or s.id} · {fmt_t(s.duration)}", s.id)
        self.file_combo = QComboBox(self)
        self.file_combo.setAccessibleName("File")
        top.addWidget(QLabel("Session:", self))
        top.addWidget(self.session_combo, 1)
        top.addWidget(QLabel("File:", self))
        top.addWidget(self.file_combo, 1)
        self.btn_export = QPushButton("Export HTML…", self)
        self.btn_export.setObjectName("primaryButton")
        self.btn_export.clicked.connect(lambda: self.session and self.export_requested.emit(self.session))
        top.addWidget(self.btn_export)
        self.btn_video = QPushButton("Export Video…", self)
        self.btn_video.clicked.connect(lambda: self.session and self.video_requested.emit(self.session))
        top.addWidget(self.btn_video)
        lay.addLayout(top)

        row = QHBoxLayout()
        self.slider = QSlider(Qt.Orientation.Horizontal, self)
        self.slider.setAccessibleName("Time")
        self.slider.valueChanged.connect(self._render)
        self.lbl_time = QLabel("", self)
        self.lbl_time.setMinimumWidth(130)
        row.addWidget(self.slider, 1)
        row.addWidget(self.lbl_time)
        lay.addLayout(row)

        split = QSplitter(self)
        left = QWidget(split)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit(left)
        self.search.setPlaceholderText("Search chapters…")
        self.search.setAccessibleName("Search chapters")
        self.search.textChanged.connect(self._fill_chapters)
        ll.addWidget(self.search)
        self.chapters = QListWidget(left)
        self.chapters.setAccessibleName("Chapters")
        self.chapters.itemActivated.connect(self._seek_item)
        self.chapters.itemClicked.connect(self._seek_item)
        ll.addWidget(self.chapters, 1)
        self.tabs = QTabWidget(split)
        self.view = QPlainTextEdit(self.tabs)
        self.view.setReadOnly(True)
        self.view.setFont(chrome.monospace_font())
        self.view.setAccessibleName("File at the chosen time (read-only)")
        self.diff = QPlainTextEdit(self.tabs)
        self.diff.setReadOnly(True)
        self.diff.setFont(chrome.monospace_font())
        self.diff.setAccessibleName("Changes from then to now")
        self.tabs.addTab(self.view, "Then")
        self.tabs.addTab(self.diff, "Diff to Now")
        split.addWidget(left)
        split.addWidget(self.tabs)
        split.setSizes([260, 720])
        lay.addWidget(split, 1)

        self.lbl_note = QLabel("", self)
        self.lbl_note.setObjectName("captionLabel")
        lay.addWidget(self.lbl_note)
        if skipped_lines:
            self.lbl_note.setText(f"{skipped_lines} damaged line(s) in the recording were skipped.")
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

        self.session_combo.currentIndexChanged.connect(self._load_session)
        self.file_combo.currentIndexChanged.connect(self._load_file)
        if self._sessions:
            self.session_combo.setCurrentIndex(len(self._sessions) - 1)
            self._load_session()
        else:
            self.view.setPlainText("No recorded sessions in this project yet. Start one with Slide Show → Record.")
            self.btn_export.setEnabled(False)
            self.btn_video.setEnabled(False)

    @property
    def session(self) -> Optional[Session]:
        i = self.session_combo.currentIndex()
        return self._sessions[i] if 0 <= i < len(self._sessions) else None

    def _load_session(self) -> None:
        s = self.session
        self.file_combo.blockSignals(True)
        self.file_combo.clear()
        for f in (s.files() if s else []):
            self.file_combo.addItem(f)
        self.file_combo.blockSignals(False)
        self._fill_chapters()
        self._load_file()

    def _load_file(self) -> None:
        s = self.session
        self._times = s.times(self.file_combo.currentText() or None) if s else []
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(0, len(self._times) - 1))
        self.slider.setValue(self.slider.maximum())
        self.slider.blockSignals(False)
        self._render()

    def _fill_chapters(self) -> None:
        self.chapters.clear()
        s = self.session
        for c in (s.search_chapters(self.search.text()) if s else []):
            it = QListWidgetItem(f"{fmt_t(c.t)}  {c.label}")
            it.setData(Qt.ItemDataRole.UserRole, c.t)
            it.setToolTip(c.kind)
            self.chapters.addItem(it)

    def _seek_item(self, item: QListWidgetItem) -> None:
        self.seek(float(item.data(Qt.ItemDataRole.UserRole)))

    def seek(self, t: float) -> None:
        idx = next((i for i, v in enumerate(self._times) if v >= t), len(self._times) - 1)
        self.slider.setValue(max(0, idx))
        self._render()

    def time(self) -> float:
        i = self.slider.value()
        return self._times[i] if 0 <= i < len(self._times) else 0.0

    def _render(self) -> None:
        s = self.session
        f = self.file_combo.currentText()
        if s is None or not f:
            return
        t = self.time()
        ch = s.chapter_before(t)
        self.lbl_time.setText(f"{fmt_t(t)} / {fmt_t(s.duration)}")
        self.lbl_time.setToolTip(ch.label if ch else "")
        then = s.text_at(f, t)
        self.view.setPlainText(then if then is not None else "(this file was not open yet)")
        now = self._now(f)
        self.diff.setPlainText(unified_diff(then or "", now, old_label=f"{f} @ {fmt_t(t)}", new_label=f"{f} now")
                               or "No differences: the file is the same now.")


class ExportPreviewDialog(QDialog):
    """Shows exactly what goes into the HTML before anything is written."""

    def __init__(self, session: Session, parent: Optional[QWidget] = None, *, title: str = "Lecture replay") -> None:
        super().__init__(parent)
        self.setWindowTitle("Export Session Replay")
        self.resize(560, 460)
        self._session = session
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Title:", self))
        self.title = QLineEdit(title, self)
        lay.addWidget(self.title)
        lay.addWidget(QLabel("Files to include:", self))
        self.file_checks: list[QCheckBox] = []
        for f in session.files():
            cb = QCheckBox(f, self)
            cb.setChecked(True)
            cb.toggled.connect(self.refresh)
            self.file_checks.append(cb)
            lay.addWidget(cb)
        self.preview = QPlainTextEdit(self)
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName("What will be exported")
        lay.addWidget(self.preview, 1)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        self.btn_ok = btns.button(QDialogButtonBox.StandardButton.Ok)
        self.btn_ok.setText("Export…")
        self.btn_ok.setObjectName("primaryButton")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        self.title.textChanged.connect(self.refresh)
        self.refresh()

    def plan(self):
        excluded = [cb.text() for cb in self.file_checks if not cb.isChecked()]
        return plan_export(self._session, title=self.title.text().strip() or "Lecture replay", exclude=excluded)

    def refresh(self) -> None:
        p = self.plan()
        self.preview.setPlainText("\n".join(p.summary()))
        self.btn_ok.setEnabled(bool(p.files))


class ReplayVideoDialog(QDialog):
    """Choose what goes into the video, then watch it being made."""

    def __init__(self, controller, session: Session, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.c = controller
        self.setWindowTitle("Export Replay Video")
        self.resize(520, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Title:", self))
        self.title = QLineEdit("Lecture replay", self)
        lay.addWidget(self.title)
        lay.addWidget(QLabel("Files to show:", self))
        self._files = QVBoxLayout()
        lay.addLayout(self._files)
        self.file_checks: list[QCheckBox] = []
        row = QHBoxLayout()
        self.size_combo = QComboBox(self)
        self.size_combo.setAccessibleName("Video size")
        self.size_combo.addItem("720p (smaller file)", (1280, 720))
        self.size_combo.addItem("1080p (sharper text)", (1920, 1080))
        row.addWidget(QLabel("Size:", self))
        row.addWidget(self.size_combo, 1)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.audio = QLineEdit(self)
        self.audio.setReadOnly(True)
        self.audio.setPlaceholderText("No sound (optional)")
        self.audio.setAccessibleName("Sound recording")
        self.btn_audio = QPushButton("Add sound…", self)
        self.btn_audio.setToolTip("A recording of your voice that starts when the session recording started.")
        self.btn_audio.clicked.connect(self._pick_audio)
        row.addWidget(self.audio, 1)
        row.addWidget(self.btn_audio)
        lay.addLayout(row)
        self.lbl_what = QLabel("The video shows the code, the slides and what was run. The session recording has no "
                               "sound, drawings or program output, so they are not in it.", self)
        self.lbl_what.setObjectName("captionLabel")
        self.lbl_what.setWordWrap(True)
        lay.addWidget(self.lbl_what)
        lay.addStretch(1)
        self.progress = QProgressBar(self)
        self.progress.setRange(0, 1000)
        self.progress.setVisible(False)
        lay.addWidget(self.progress)
        self.lbl_state = QLabel("", self)
        self.lbl_state.setWordWrap(True)
        self.lbl_state.setAccessibleName("Status")
        lay.addWidget(self.lbl_state)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_cancel = QPushButton("Cancel Export", self)
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_export = QPushButton("Export Video…", self)
        self.btn_export.setObjectName("primaryButton")
        self.btn_export.clicked.connect(self.export)
        self.btn_close = QPushButton("Close", self)
        self.btn_close.clicked.connect(self.reject)
        for b in (self.btn_cancel, self.btn_export, self.btn_close):
            row.addWidget(b)
        lay.addLayout(row)
        self.pick_path: Callable[[], str] = self._pick_path
        self._running = False
        self._sub = self.c.bus.subscribe(ReplayVideoState, self.apply)
        self.set_session(session)

    def set_session(self, session: Session) -> None:
        self._session = session
        for cb in self.file_checks:
            self._files.removeWidget(cb)
            cb.deleteLater()
        self.file_checks = []
        for f in session.files():
            cb = QCheckBox(f, self)
            cb.setChecked(True)
            cb.toggled.connect(self.refresh)
            self.file_checks.append(cb)
            self._files.addWidget(cb)
        self.refresh()

    def _chosen(self) -> list[str]:
        return [cb.text() for cb in self.file_checks if cb.isChecked()]

    def refresh(self) -> None:
        ready = bool(self.c.replay_video.ffmpeg_path())
        self.btn_export.setEnabled(ready and bool(self._chosen()) and not self._running)
        if not ready:
            self.lbl_state.setText("Making a video needs ffmpeg, a free program that is not part of ReplSlide. "
                                   "Install it, or choose where it is in Settings → Clip Studio.")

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
        self.lbl_state.setText("Stopping…")
        self.c.replay_video.cancel()

    def apply(self, st: ReplayVideoState) -> None:
        self._running = st.running
        self.progress.setVisible(st.running)
        self.progress.setValue(int(st.progress * 1000))
        self.btn_cancel.setVisible(st.running)
        self.refresh()
        if st.running:
            self.lbl_state.setText(f"Making the video… {int(st.progress * 100)}%")
        elif st.error:
            self.lbl_state.setText("Cancelled. Nothing was saved." if st.error == "Cancelled." else st.error)
        elif st.video:
            self.lbl_state.setText(f"Saved {Path(st.video).name} in {Path(st.video).parent}.")

    def _pick_audio(self) -> None:
        chosen, _f = QFileDialog.getOpenFileName(self, "Add Sound", "", "Sound (*.wav *.mp3 *.m4a *.aac *.ogg *.flac)")
        self.audio.setText(chosen)

    def _pick_path(self) -> str:
        name = str(Path(default_file_name(self._session)).with_suffix(".mp4"))
        path, _f = QFileDialog.getSaveFileName(self, "Export Replay Video", name, "Video (*.mp4)")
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
            self.w.toast.show_toast("Session recording stopped. Open Session Replay to review it.")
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
            self.w.toast.show_toast("Start session recording to add chapters.")
            return False
        label = self.ask_text("Add Chapter", "Chapter name:")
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

        path, _ = QFileDialog.getSaveFileName(self.w, "Export Session Replay", name, "Web page (*.html)")
        return path or None
