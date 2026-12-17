from __future__ import annotations

import os
import re
import tempfile
import time
from collections import deque
from pathlib import Path
from typing import Mapping, Optional

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QMouseEvent, QPalette, QTextCharFormat, QTextCursor, QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from contracts.enums import RunState, StreamTag
from contracts.view_states import RunViewState


class ConsoleView(QWidget):
    """Bounded program output viewer with a run-scoped input row."""

    from PySide6.QtCore import Signal

    _FLUSH_INTERVAL_MS = 40
    _MAX_VISIBLE_LINES = 50_000

    input_submitted = Signal(str)
    eof_requested = Signal()
    file_location_clicked = Signal(str, int, int)  # (path, line, col)
    full_log_requested = Signal(Path)

    _FILE_LOC_RE = re.compile(
        r"(?P<path>(?:[A-Za-z]:[\\/])?[A-Za-z0-9_./\\-]+\.(?:py|pyw|c|cpp|cc|cxx|h|hpp|md|txt)):(?P<line>\d+)(?::(?P<col>\d+))?"
    )

    def __init__(self, parent=None) -> None:
        """Create a read-only output pane and one-line stdin control."""
        super().__init__(parent)
        self._last_seq = 0
        self._colors: dict[str, str] = {}
        self._queued_lines: deque[tuple[str, StreamTag]] = deque(maxlen=self._MAX_VISIBLE_LINES)
        self._pending_text = ""
        self._pending_start: Optional[int] = None
        self._scroll_pending = False
        self._total_lines = 0
        self._log_dir: Optional[Path] = None
        self._log_path: Optional[Path] = None
        self._log_seq = 0
        # True once a finished line is on screen: the next one starts a new block. (Checking
        # "is the last block empty?" instead lost every blank line a program printed.)
        self._has_lines = False

        self.setObjectName("consoleView")
        self.truncation_bar = QFrame(self)
        self.truncation_bar.setObjectName("bannerWarning")
        tl = QHBoxLayout(self.truncation_bar)
        tl.setContentsMargins(10, 4, 10, 4)
        tl.setSpacing(8)
        self.lbl_truncation = QLabel(
            f"Showing the latest {self._MAX_VISIBLE_LINES:,} lines.",
            self.truncation_bar,
        )
        self.btn_open_full_log = QPushButton("Output truncated: open full log", self.truncation_bar)
        self.btn_open_full_log.setObjectName("linkButton")
        self.btn_open_full_log.setAccessibleName("Output truncated: open full log")
        self.btn_open_full_log.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_full_log.clicked.connect(self.open_full_log)
        tl.addWidget(self.lbl_truncation)
        tl.addWidget(self.btn_open_full_log)
        tl.addStretch(1)
        self.truncation_bar.hide()

        self.output = QPlainTextEdit(self)
        self.output.setObjectName("programOutput")
        self.output.setAccessibleName("Program output")
        self.output.setReadOnly(True)
        self.output.setMaximumBlockCount(self._MAX_VISIBLE_LINES)
        self.output.setUndoRedoEnabled(False)  # output is never edited; don't keep a copy of it
        from ui.chrome import monospace_font

        self.output.setFont(monospace_font())

        self.waiting_label = QLabel(self)
        self.waiting_label.setObjectName("consoleWaitingHint")
        self.waiting_label.setWordWrap(True)
        self.input = QLineEdit(self)
        self.input.setObjectName("programInput")
        self.input.setAccessibleName("Program input")
        self.input.setPlaceholderText("Program input — type here while your program is running, then press Enter")
        self.input.setFont(self.output.font())
        self.send_button = QPushButton("Send", self)
        self.send_button.setObjectName("sendProgramInput")
        self.send_button.setAccessibleName("Send program input")
        self.input.setEnabled(False)
        self.send_button.setEnabled(False)

        input_row = QHBoxLayout()
        input_row.setContentsMargins(8, 4, 8, 6)
        input_row.setSpacing(6)
        input_row.addWidget(self.input, 1)
        input_row.addWidget(self.send_button)
        self._input_row = input_row
        self.waiting_label.setContentsMargins(10, 2, 10, 0)
        self.waiting_label.hide()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.truncation_bar)
        layout.addWidget(self.output, 1)
        layout.addWidget(self.waiting_label)
        layout.addLayout(input_row)

        self._flush_timer = QTimer(self)
        self._flush_timer.setSingleShot(True)
        self._flush_timer.setInterval(self._FLUSH_INTERVAL_MS)
        self._flush_timer.timeout.connect(self._on_flush_tick)
        self.input.returnPressed.connect(self._submit_input)
        self.send_button.clicked.connect(self._submit_input)
        self.input.installEventFilter(self)
        self.output.viewport().installEventFilter(self)
        # Keep following the tail when the view itself gets shorter: the "finished" line
        # appearing under the output (or a smaller Compact layout) grows the scroll range,
        # and the program's last printed line used to slip out of sight below the fold.
        self._at_tail = True
        bar = self.output.verticalScrollBar()
        bar.valueChanged.connect(self._track_tail)
        bar.rangeChanged.connect(self._keep_tail)
        self._sync_output_min_height()

    def _sync_output_min_height(self) -> None:
        """Keep room for one whole output line. In the Compact panel the output area could
        shrink below one line of the (projector-sized) console font; the last printed line
        then had no room to draw and the console looked empty after a run."""
        # A viewport shorter than one line makes QPlainTextEdit scroll *past* the last line
        # (its scroll maximum counts no fully visible line), which shows an empty row.
        line = self.output.fontMetrics().lineSpacing()
        frame = 2 * self.output.frameWidth()
        margin = int(2 * self.output.document().documentMargin()) + 2
        self.output.setMinimumHeight(max(28, line + 12 + frame + margin))  # 12 = stylesheet padding 6px top + bottom

    def _track_tail(self, value: int) -> None:
        self._at_tail = value >= self.output.verticalScrollBar().maximum()

    def _keep_tail(self, _lo: int, hi: int) -> None:
        if self._at_tail:
            self.output.verticalScrollBar().setValue(hi)

    def set_log_dir(self, path: Path | str) -> None:
        """Set the directory where full per-run logs are stored."""
        self._log_dir = Path(path)

    def full_log_path(self) -> Optional[Path]:
        return self._log_path

    def start_new_run_log(self) -> Path:
        """Start a fresh full log file on disk and reset UI truncation state."""
        base = self._log_dir or (Path(tempfile.gettempdir()) / "replslide_run_logs")
        base.mkdir(parents=True, exist_ok=True)
        self._log_seq += 1
        target = base / f"run_{int(time.time() * 1000)}_{self._log_seq}.log"
        target.write_text("", encoding="utf-8")
        self._log_path = target
        self._total_lines = 0
        self.truncation_bar.hide()
        return target

    def _append_log_lines(self, lines) -> None:
        if not lines:
            return
        if self._log_path is None:
            self.start_new_run_log()
        if self._log_path is not None:
            try:
                with self._log_path.open("a", encoding="utf-8", errors="replace") as fp:
                    fp.write("".join(f"{line.text}\n" for line in lines))
            except OSError:
                pass

    def open_full_log(self) -> Optional[Path]:
        """Emit ``full_log_requested`` and open the run's full log file on desktop."""
        if self._log_path is None:
            return None
        self.full_log_requested.emit(self._log_path)
        if os.environ.get("QT_QPA_PLATFORM", "") != "offscreen":
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._log_path)))
        return self._log_path

    def apply_run_state(self, state: RunViewState) -> None:
        """Queue only unseen output lines and refresh live prompt and run controls."""
        stream = state.output_stream
        if stream:
            if stream[-1].seq <= self._last_seq:
                new_lines = ()
            elif stream[0].seq > self._last_seq:
                new_lines = stream
                self._last_seq = stream[-1].seq
            else:
                last = self._last_seq
                new_lines = tuple(line for line in stream if line.seq > last)
                if new_lines:
                    self._last_seq = new_lines[-1].seq
            if new_lines:
                self._append_log_lines(new_lines)
                self._total_lines += len(new_lines)
                max_blocks = self.output.maximumBlockCount() or self._MAX_VISIBLE_LINES
                if len(new_lines) > max_blocks:
                    self._queued_lines.extend((line.text, line.stream) for line in new_lines[-max_blocks:])
                else:
                    self._queued_lines.extend((line.text, line.stream) for line in new_lines)
                if self._total_lines > max_blocks and self.truncation_bar.isHidden():
                    self.truncation_bar.show()
        self._pending_text = state.pending_text
        if state.summary is not None and state.summary.message:
            self.waiting_label.setText(state.summary.message)
        else:
            self.waiting_label.setText(state.waiting_hint or "")
        self.waiting_label.setVisible(bool(self.waiting_label.text()))
        enabled = state.state == RunState.RUNNING
        self.input.setEnabled(enabled)
        self.send_button.setEnabled(enabled)
        if self._queued_lines or self._pending_text or self._pending_start is not None:
            if not self._flush_timer.isActive():
                self._flush_timer.start()

    def set_colors(self, colors: Mapping[str, str]) -> None:
        """Apply token colours to output streams, input surface, and hint label."""
        self._colors = dict(colors)
        palette = self.output.palette()
        self.output.setPalette(palette)
        self.output.setStyleSheet(
            "QPlainTextEdit { background: "
            + colors.get("ed-bg", "")
            + "; color: "
            + colors.get("text", "")
            + "; border: none; padding: 6px 8px; }"
            + "QPlainTextEdit:focus { border: 2px solid "
            + colors.get("accent", "")
            + "; padding: 4px 6px; }"
        )
        self.input.setStyleSheet(
            "QLineEdit { background: "
            + colors.get("surface-sunken", "")
            + "; color: "
            + colors.get("text", "")
            + "; border: 1px solid "
            + colors.get("border", "")
            + "; border-radius: 6px; padding: 0 8px; min-height: 26px; }"
            + "QLineEdit:disabled { color: " + colors.get("text-disabled", "") + "; }"
            + "QLineEdit:focus { border: 1px solid "
            + colors.get("accent", "")
            + "; }"
        )
        self.waiting_label.setStyleSheet("color: " + colors.get("text-muted", "") + ";")
        self._flush_output()

    def set_font_size(self, px: int) -> None:
        """Set a monospace pixel size for program output and input."""
        size = max(1, int(px))
        for widget in (self.output, self.input):
            font = QFont(widget.font())
            font.setPixelSize(size)
            widget.setFont(font)
        self._sync_output_min_height()
        if self._at_tail:
            bar = self.output.verticalScrollBar()
            QTimer.singleShot(0, bar, lambda sb=bar: sb.setValue(sb.maximum()))

    def add_input_tools(self, widgets) -> None:
        """Put run tools (Stop, EOF, Clear, History) to the right of the input line."""
        for w in widgets:
            w.setParent(self)
            self._input_row.addWidget(w)

    def focus_input(self) -> None:
        """Waiting for input: put the caret in the input line unless the user is typing elsewhere."""
        from PySide6.QtWidgets import QApplication

        fw = QApplication.focusWidget()
        if self.input.isEnabled() and (fw is None or fw is self.output or fw is self):
            self.input.setFocus()

    def clear(self) -> None:
        """Clear visible and queued output and reset the per-run sequence cursor."""
        self._flush_timer.stop()
        self._queued_lines.clear()
        self.output.clear()
        self._last_seq = 0
        self._pending_text = ""
        self._pending_start = None
        self._has_lines = False
        self._total_lines = 0
        self.truncation_bar.hide()

    def eventFilter(self, watched, event) -> bool:
        """Map Ctrl+D in the input field to an end-of-input request."""
        if watched is self.input and event.type() == QEvent.Type.KeyPress:
            key_event = event
            if (
                isinstance(key_event, QKeyEvent)
                and key_event.key() == Qt.Key.Key_D
                and key_event.modifiers() & Qt.KeyboardModifier.ControlModifier
            ):
                self.eof_requested.emit()
                return True
        if watched is self.output.viewport() and isinstance(event, QMouseEvent) and event.type() == QEvent.Type.MouseButtonRelease:
            cur = self.output.cursorForPosition(event.position().toPoint())
            block_text = cur.block().text()
            pos_in_block = cur.positionInBlock()
            for m in self._FILE_LOC_RE.finditer(block_text):
                if m.start() <= pos_in_block <= m.end():
                    self.file_location_clicked.emit(
                        m.group("path"), int(m.group("line")), int(m.group("col") or 1)
                    )
                    return True
        return super().eventFilter(watched, event)

    def _stream_format(self, stream: StreamTag) -> QTextCharFormat:
        key = {
            StreamTag.STDOUT: "text",
            StreamTag.STDERR: "error",
            StreamTag.STDIN_ECHO: "text-muted",
            StreamTag.SYSTEM: "text-muted",
        }.get(stream, "text")
        color = self._colors.get(key)
        text_format = QTextCharFormat()
        if color:
            text_format.setForeground(QColor(color))
        else:
            text_format.setForeground(self.output.palette().color(QPalette.ColorRole.Text))
        return text_format

    def _remove_pending_block(self, cursor: Optional[QTextCursor] = None) -> None:
        """Take the live (unfinished) line off the end; it is always the document's last block."""
        if self._pending_start is None:
            return
        cursor = cursor if cursor is not None else QTextCursor(self.output.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        if self._has_lines:
            cursor.deletePreviousChar()  # and the break before it, so the next line lands here
        self._pending_start = None

    def _insert_lines(self, cursor: QTextCursor, texts: list[str], stream: StreamTag) -> None:
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if self._has_lines:
            cursor.insertBlock()
        cursor.insertText("\n".join(texts), self._stream_format(stream))  # \n starts a new block
        self._has_lines = True

    def _append_line(self, text: str, stream: StreamTag) -> None:
        self._insert_lines(QTextCursor(self.output.document()), [text], stream)

    def _on_flush_tick(self) -> None:
        self._flush_output(budget_ms=15.0)

    def _schedule_tail_scroll(self) -> None:
        if self._scroll_pending:
            return
        self._scroll_pending = True
        scrollbar = self.output.verticalScrollBar()

        def _do_scroll() -> None:
            self._scroll_pending = False
            scrollbar.setValue(scrollbar.maximum())

        QTimer.singleShot(0, self, _do_scroll)

    def _flush_output(self, *, budget_ms: Optional[float] = None) -> None:
        """Coalesce text inserts in optional time-boxed slices without blocking the UI thread."""
        if not self._queued_lines and self._pending_start is None and not self._pending_text:
            return
        max_blocks = self.output.maximumBlockCount()
        if max_blocks > 0 and len(self._queued_lines) > max_blocks:
            while len(self._queued_lines) > max_blocks:
                self._queued_lines.popleft()
        if max_blocks > 0 and len(self._queued_lines) >= max_blocks:
            self.output.clear()
            self._has_lines = False
            self._pending_start = None

        scrollbar = self.output.verticalScrollBar()
        follow_tail = scrollbar.value() >= scrollbar.maximum()
        old_value = scrollbar.value()
        t0 = time.perf_counter()
        cursor = QTextCursor(self.output.document())
        cursor.beginEditBlock()
        try:
            self._remove_pending_block(cursor)
            batch: list[str] = []
            batch_stream: Optional[StreamTag] = None
            processed = 0
            slice_cap = 200 if budget_ms is not None else 512
            while self._queued_lines:
                text, stream = self._queued_lines.popleft()
                if batch and (stream != batch_stream or len(batch) >= slice_cap):
                    self._insert_lines(cursor, batch, batch_stream)
                    batch = []
                    if budget_ms is not None and (
                        processed >= slice_cap or (time.perf_counter() - t0) * 1000.0 >= budget_ms
                    ):
                        self._queued_lines.appendleft((text, stream))
                        break
                batch.append(text)
                batch_stream = stream
                processed += 1
                if budget_ms is not None and (
                    processed >= slice_cap
                    or ((processed & 63) == 0 and (time.perf_counter() - t0) * 1000.0 >= budget_ms)
                ):
                    break
            if batch:
                self._insert_lines(cursor, batch, batch_stream)
            if not self._queued_lines and self._pending_text:
                cursor.movePosition(QTextCursor.MoveOperation.End)
                if self._has_lines:
                    cursor.insertBlock()
                self._pending_start = cursor.block().position()
                cursor.insertText(self._pending_text, self._stream_format(StreamTag.STDOUT))
        finally:
            cursor.endEditBlock()
        if follow_tail:
            scrollbar.setValue(scrollbar.maximum())
            if not self._queued_lines:
                self._schedule_tail_scroll()
        else:
            scrollbar.setValue(min(old_value, scrollbar.maximum()))
        if self._queued_lines and not self._flush_timer.isActive():
            self._flush_timer.start(self._FLUSH_INTERVAL_MS)

    def _submit_input(self) -> None:
        text = self.input.text()
        self.input_submitted.emit(text)
        self.input.clear()
