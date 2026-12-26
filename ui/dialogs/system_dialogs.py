from __future__ import annotations

import difflib
from pathlib import Path
from typing import Callable, Optional, Sequence, Tuple

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QTextCursor, QTextFormat
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from application.benchmark_service import ImplementationSpec
from application.find_in_project import SearchHit
from contracts.commands import BenchmarkSpec
from ui import chrome
from ui.dialogs.help_dialogs import field
from ui.widgets.controls import SearchField
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.find_results import FindResults
from ui.widgets.info_line import InfoLine
from ui.widgets.version_rows import VersionCard



def _monospace_font(point_size: float = 0.0) -> QFont:
    """The code font used in the editor (Cascadia/Consolas), falling back to the system fixed font."""
    installed = {f.casefold(): f for f in QFontDatabase.families()}
    for fam in ("Cascadia Mono", "Cascadia Code", "JetBrains Mono", "Consolas", "DejaVu Sans Mono"):
        if fam.casefold() in installed:
            font = QFont(installed[fam.casefold()])
            break
    else:
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    if point_size > 0:
        font.setPointSizeF(point_size)
    font.setStyleHint(QFont.StyleHint.Monospace)
    return font


class BenchmarkDialog(DialogShell):
    """Choose what to time and on which input (D8.3, drawn for v2.9.1)."""

    def __init__(
        self,
        implementations: Sequence[ImplementationSpec],
        *,
        default_warmups: int = 2,
        default_repetitions: int = 15,
        default_timeout_s: float = 30.0,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__("Benchmark", "Time two or more versions on the same input.", parent=parent)
        self.setModal(True)
        self.resize(680, 482)
        self._result_spec: Optional[BenchmarkSpec] = None
        self._input_bytes: bytes = b""

        self.versions = VersionCard("Versions to compare", self, with_baseline=True)
        self.versions.set_versions([(imp.path, imp.language) for imp in implementations], most=3)
        self.body.addLayout(field("Versions to compare", self.versions, self))

        self.spin_warmups = QSpinBox(self)
        self.spin_warmups.setRange(0, 10)
        self.spin_warmups.setValue(max(0, int(default_warmups)))
        self.spin_warmups.setToolTip("Runs that are not counted, so every version starts warm")
        self.spin_reps = QSpinBox(self)
        self.spin_reps.setRange(1, 200)
        self.spin_reps.setValue(max(1, int(default_repetitions)))
        self.spin_reps.setToolTip("The result is the middle one of these times")
        self.spin_timeout = QDoubleSpinBox(self)
        self.spin_timeout.setRange(1.0, 300.0)
        self.spin_timeout.setDecimals(0)
        self.spin_timeout.setSuffix(" s")
        self.spin_timeout.setValue(max(1.0, float(default_timeout_s)))
        self.spin_timeout.setToolTip("A run that takes longer than this is stopped")
        self.spin_size = QSpinBox(self)
        self.spin_size.setRange(0, 10_000_000)
        self.spin_size.setGroupSeparatorShown(True)
        self.spin_size.setSpecialValueText("Automatic")
        self.spin_size.setToolTip("How many items the input has, to show with the result")
        numbers = QHBoxLayout()
        numbers.setSpacing(12)
        for text, spin in (("Warm-up runs", self.spin_warmups), ("Timed runs", self.spin_reps),
                           ("Stop after", self.spin_timeout), ("Input size", self.spin_size)):
            spin.setAccessibleName(text)
            numbers.addLayout(field(text, spin, self), 1)
        self.body.addLayout(numbers)

        self.stdin_box = QPlainTextEdit(self)
        self.stdin_box.setPlaceholderText("Type or load the input all versions get")
        self.stdin_box.setAccessibleName("Input for every run")
        self.stdin_box.setTabChangesFocus(True)
        self.stdin_box.setMinimumHeight(62)
        self.body.addLayout(field("Input for every run (optional)", self.stdin_box, self), 1)

        self.lbl_warn = InfoLine("", "warning", parent=self)
        self.body.addWidget(self.lbl_warn)

        self.btn_load = self.add_button("Load input file", "ghostButton")
        self.btn_load.clicked.connect(self._load_input_file)
        self.buttons.addStretch(1)
        self.add_button("Cancel", "ghostButton").clicked.connect(self.reject)
        self.btn_run = self.add_button("Start benchmark", "primaryButton")
        self.btn_run.clicked.connect(self._on_accept)
        self.versions.changed.connect(self._sync_validation)
        self._sync_validation()

    @property
    def benchmark_spec(self) -> Optional[BenchmarkSpec]:
        return self._result_spec

    @property
    def input_bytes(self) -> bytes:
        return self._input_bytes

    def _sync_validation(self) -> None:
        ok = len(self.versions.checked()) >= 2
        self.btn_run.setEnabled(ok)
        self.lbl_warn.setText("" if ok else "Tick at least two versions to compare.")
        self.lbl_warn.setVisible(not ok)

    def _load_input_file(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Load input file", "", "Text and data files (*.txt *.in *.csv);;All files (*.*)")
        if not chosen:
            return
        try:
            self.stdin_box.setPlainText(Path(chosen).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            self.lbl_warn.setText(f"{Path(chosen).name} could not be read. Check that it is still there.")
            self.lbl_warn.show()

    def _on_accept(self) -> None:
        checked = self.versions.checked()
        if len(checked) < 2:
            return
        n_val = int(self.spin_size.value())
        self._input_bytes = self.stdin_box.toPlainText().encode("utf-8")
        self._result_spec = BenchmarkSpec(
            implementations=tuple(checked),
            input_size=n_val if n_val > 0 else None,
            repetitions=int(self.spin_reps.value()),
            warmups=int(self.spin_warmups.value()),
            timeout_s=float(self.spin_timeout.value()),
            baseline=self.versions.baseline,
        )
        self.accept()


class _CodeSide(QPlainTextEdit):
    """One side of Compare: read-only code with the lines that differ marked across the whole width."""

    def __init__(self, name: str, ink: str, paper: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("codeSide")
        self.document().setDocumentMargin(10)
        self.setReadOnly(True)
        self.setAccessibleName(name)
        self.setFont(_monospace_font(self.font().pointSizeF()))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)  # so both sides stay level
        self._ink, self._paper = ink, paper
        self._marked: list[int] = []

    def marked_lines(self) -> list[int]:
        return list(self._marked)

    def show_lines(self, lines: Sequence[str], marked: Sequence[int]) -> None:
        self.setPlainText("\n".join(lines))
        self._marked = list(marked)
        colors, marks = chrome.current_colors(), []
        for number in self._marked:
            mark = QTextEdit.ExtraSelection()
            mark.cursor = QTextCursor(self.document().findBlockByNumber(number))
            mark.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            mark.format.setBackground(QColor(colors.get(self._paper, "transparent")))
            marks.append(mark)
            words = QTextEdit.ExtraSelection()
            words.cursor = QTextCursor(mark.cursor)
            words.cursor.select(QTextCursor.SelectionType.LineUnderCursor)
            words.format.setForeground(QColor(colors.get(self._ink, "gray")))
            marks.append(words)
        self.setExtraSelections(marks)


def side_by_side(mine: Sequence[str], theirs: Sequence[str]) -> tuple[list[str], list[int], list[str], list[int], int]:
    """Both texts with empty lines added so that equal lines are level, the line numbers that
    differ on each side, and in how many places they do."""
    left: list[str] = []
    right: list[str] = []
    left_marks: list[int] = []
    right_marks: list[int] = []
    places = 0
    for kind, a0, a1, b0, b1 in difflib.SequenceMatcher(None, mine, theirs).get_opcodes():
        if kind != "equal":
            places += 1
            left_marks += range(len(left), len(left) + a1 - a0)
            right_marks += range(len(right), len(right) + b1 - b0)
        left += mine[a0:a1]
        right += theirs[b0:b1]
        longest = max(len(left), len(right))
        left += [""] * (longest - len(left))
        right += [""] * (longest - len(right))
    return left, left_marks, right, right_marks, places


class CompareDialog(DialogShell):
    """The teacher's file and a reference side by side, with the lines that differ marked."""

    copy_reference_requested = Signal(str)

    def __init__(
        self,
        *,
        active_name: str,
        active_text: str,
        references: Sequence[Tuple[str, str]],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__("Compare with reference", " ", parent=parent)
        self.setModal(True)
        self.resize(900, 560)
        self._active_name = active_name
        self._active_text = active_text
        self._references = list(references)

        sides = QHBoxLayout()
        sides.setSpacing(12)
        self.left_edit = _CodeSide("Your file", "success", "success-bg", self)
        self.right_edit = _CodeSide("Reference file preview", "error", "error-bg", self)
        self.lbl_right = QLabel("Reference", self)
        for label, edit in ((QLabel(f"Your file: {active_name}", self), self.left_edit), (self.lbl_right, self.right_edit)):
            label.setObjectName("mutedLabel")
            side = QVBoxLayout()
            side.setSpacing(6)
            side.addWidget(label)
            side.addWidget(edit, 1)
            sides.addLayout(side, 1)
        self.body.addLayout(sides, 1)
        for bar in ("verticalScrollBar", "horizontalScrollBar"):
            one, two = getattr(self.left_edit, bar)(), getattr(self.right_edit, bar)()
            one.valueChanged.connect(two.setValue)
            two.valueChanged.connect(one.setValue)

        self.ref_combo = QComboBox(self)
        self.ref_combo.setAccessibleName("Reference file selector")
        self.ref_combo.setMinimumWidth(200)
        for r_name, _txt in self._references:
            self.ref_combo.addItem(r_name, r_name)
        self.ref_combo.currentIndexChanged.connect(self._refresh_views)
        self.buttons.addWidget(self.ref_combo)
        self.btn_copy_to_proj = self.add_button("Copy reference to src", "ghostButton")
        self.btn_copy_to_proj.setToolTip("Make a copy of the reference in src that you can change")
        self.btn_copy_to_proj.clicked.connect(self._emit_copy)
        self.btn_copy_to_proj.setEnabled(bool(self._references))
        self.buttons.addStretch(1)
        self.add_button("Close").clicked.connect(self.accept)

        self._refresh_views()

    def _refresh_views(self) -> None:
        mine, idx = self._active_text.splitlines(), self.ref_combo.currentIndex()
        if not (0 <= idx < len(self._references)):
            self.left_edit.show_lines(mine, ())
            self.right_edit.show_lines((), ())
            self.set_purpose("No reference file attached.")
            return
        ref_name, ref_text = self._references[idx]
        left, left_marks, right, right_marks, places = side_by_side(mine, ref_text.splitlines())
        self.lbl_right.setText(f"Reference: {ref_name}")
        self.left_edit.show_lines(left, left_marks)
        self.right_edit.show_lines(right, right_marks)
        self.set_purpose(
            f"{self._active_name} and {ref_name} differ in {places} place{'' if places == 1 else 's'}." if places
            else f"{self._active_name} and {ref_name} are the same.")

    def _emit_copy(self) -> None:
        idx = self.ref_combo.currentIndex()
        if 0 <= idx < len(self._references):
            ref_name, _ = self._references[idx]
            self.copy_reference_requested.emit(f"references/{ref_name}")
            self.accept()


def find_summary(hits: Sequence[SearchHit]) -> str:
    """The result line of Find in Project; says so when a limit stopped the search early
    (HP-016 / HPB-005), so a cut-off list is never presented as all the matches."""
    if not hits and getattr(hits, "limit", "") != "files":
        return "No matches"
    matches = f"{len(hits)} match{'' if len(hits) == 1 else 'es'}"
    limit = getattr(hits, "limit", "")
    if limit == "hits":
        return (f"Showing the first {len(hits)} matches; there are more. "
                "Tick Match case or Whole word, or search for something longer, to narrow it down.")
    if limit == "files":
        files = getattr(hits, "max_files", 0)
        return (f"{matches} in the first {files:,} files. This project has more "
                "files than Find in project searches, so some matches may be missing.")
    files = len({h.file for h in hits})
    return f"{matches} in {files} file{'' if files == 1 else 's'}"


class FindInProjectDialog(DialogShell):
    """Search across all project text files and jump directly to file:line."""

    location_selected = Signal(str, int)

    def __init__(
        self,
        search_fn: Callable[[str, bool, bool], list[SearchHit]],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__("Find in project", parent=parent)
        self.setModal(False)
        self.resize(680, 460)
        self._search_fn = search_fn

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.query_edit = SearchField(self)
        self.query_edit.setPlaceholderText("Search the text of every file in this lesson")
        self.query_edit.setAccessibleName("Project search query")
        self.query_edit.returnPressed.connect(self.run_search)
        bar.addWidget(self.query_edit, 1)
        self.btn_search = QPushButton("Find", self)
        self.btn_search.setObjectName("primaryButton")
        self.btn_search.setAutoDefault(False)  # Enter in the list opens a match
        self.btn_search.clicked.connect(self.run_search)
        bar.addWidget(self.btn_search)
        self.body.addLayout(bar)

        choices = QHBoxLayout()
        choices.setSpacing(18)
        self.chk_case = QCheckBox("Match case", self)
        self.chk_word = QCheckBox("Whole word", self)
        self.lbl_summary = QLabel("", self)
        self.lbl_summary.setObjectName("mutedLabel")
        self.lbl_summary.setWordWrap(True)
        choices.addWidget(self.chk_case)
        choices.addWidget(self.chk_word)
        choices.addWidget(self.lbl_summary, 1)
        self.body.addLayout(choices)

        self.results = FindResults(_monospace_font(9.5), self)
        self.results.setAccessibleName("Project search results")
        self.results.chosen.connect(self.location_selected)
        self.body.addWidget(self.results, 1)

    def hit_count(self) -> int:
        return sum(self.results.topLevelItem(i).childCount() for i in range(self.results.topLevelItemCount()))

    def run_search(self) -> None:
        q = self.query_edit.text()
        if not q:
            self.results.clear()
            self.lbl_summary.setText("Type what to look for.")
            return
        hits = self._search_fn(q, self.chk_case.isChecked(), self.chk_word.isChecked())
        self.results.show_hits(hits)
        self.lbl_summary.setText(find_summary(hits))


class ToastBanner(QFrame):
    """Non-modal floating bottom-right toast notification with optional Undo callback."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("toast")
        self.setAccessibleName("Notification toast")
        self._undo_cb: Optional[Callable[[], None]] = None
        self.place: Optional[Callable[[], QPoint]] = None  # set by the NotificationManager

        row = QHBoxLayout(self)
        row.setContentsMargins(14, 8, 14, 8)
        row.setSpacing(10)

        self.lbl_msg = QLabel("", self)
        row.addWidget(self.lbl_msg, 1)

        self.btn_undo = QPushButton("Undo", self)
        self.btn_undo.clicked.connect(self._on_undo)
        self.btn_undo.hide()
        row.addWidget(self.btn_undo)

        from ui import chrome  # local import: dialogs module must stay importable on its own

        self.btn_close = chrome.tool_button(self, icon="x", tip="Dismiss", size=14)
        self.btn_close.clicked.connect(lambda: self.dismiss(animate=True))
        row.addWidget(self.btn_close)

        from PySide6.QtCore import QPropertyAnimation
        from PySide6.QtWidgets import QGraphicsDropShadowEffect
        from ui import motion

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(22)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 0, 0, 95))
        self.setGraphicsEffect(shadow)

        self._remaining_ms = 0
        self._dismissing = False
        self._slide_anim = QPropertyAnimation(self, b"pos", self)
        self._slide_anim.setEasingCurve(motion.ease_drawer())
        self._slide_anim.finished.connect(self._on_slide_finished)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self.dismiss(animate=True))
        self.hide()

    def _target_pos(self) -> QPoint:
        """Bottom right, above whatever ``place`` says must stay in reach."""
        p = self.parentWidget()
        if p is None:
            return self.pos()
        if self.place is not None:
            return self.place()
        x = max(12, p.width() - self.width() - 20)
        sb = p.statusBar() if hasattr(p, "statusBar") else None
        bottom_gap = (sb.height() if sb is not None and sb.isVisible() else 0) + 14
        y = max(12, p.height() - self.height() - bottom_gap)
        return QPoint(x, y)

    def show_toast(
        self,
        message: str,
        *,
        duration_ms: int = 5000,
        undo_callback: Optional[Callable[[], None]] = None,
    ) -> None:
        from ui import motion

        self._undo_cb = undo_callback
        self._remaining_ms = 0
        self._dismissing = False
        self.lbl_msg.setText(message)
        self.btn_undo.setVisible(undo_callback is not None)
        self.adjustSize()
        end_pos = self._target_pos()
        p = self.parentWidget()
        dur = 0 if self.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen) else motion.duration_for("dur-slow")
        self._slide_anim.stop()
        if dur > 0 and p is not None:
            start_pos = QPoint(p.width() + 12, end_pos.y())
            self.move(start_pos)
            self.show()
            self.raise_()
            self._slide_anim.setDuration(dur)
            self._slide_anim.setEasingCurve(motion.ease_drawer())
            self._slide_anim.setStartValue(start_pos)
            self._slide_anim.setEndValue(end_pos)
            self._slide_anim.start()
        else:
            self.move(end_pos)
            self.show()
            self.raise_()
        self._timer.start(max(1000, int(duration_ms)))

    def dismiss(self, *, animate: bool = True) -> None:
        from ui import motion

        self._timer.stop()
        self._remaining_ms = 0
        p = self.parentWidget()
        dur = (
            0
            if (not animate or not self.isVisible() or self.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen))
            else motion.duration_for("dur-slow", exiting=True)
        )
        self._slide_anim.stop()
        if dur > 0 and p is not None:
            self._dismissing = True
            cur_pos = self.pos()
            end_pos = QPoint(p.width() + 12, cur_pos.y())
            self._slide_anim.setDuration(dur)
            self._slide_anim.setEasingCurve(motion.ease_drawer())
            self._slide_anim.setStartValue(cur_pos)
            self._slide_anim.setEndValue(end_pos)
            self._slide_anim.start()
            return
        self._dismissing = False
        self.hide()

    def _on_slide_finished(self) -> None:
        if self._dismissing:
            self._dismissing = False
            self.hide()

    def enterEvent(self, event) -> None:  # noqa: N802
        if self._undo_cb is not None and self._timer.isActive():
            self._remaining_ms = max(1000, self._timer.remainingTime())
            self._timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._undo_cb is not None and self._remaining_ms > 0 and self.isVisible() and not self._dismissing:
            rem, self._remaining_ms = self._remaining_ms, 0
            self._timer.start(max(1000, rem))
        super().leaveEvent(event)

    def reposition(self) -> None:
        if self.parentWidget() is None:
            return
        self.adjustSize()
        self.move(self._target_pos())

    def _on_undo(self) -> None:
        cb, self._undo_cb = self._undo_cb, None
        self._timer.stop()
        self._remaining_ms = 0
        self._dismissing = False
        self.hide()
        if cb is not None:
            cb()
