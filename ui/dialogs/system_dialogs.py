from __future__ import annotations

import difflib
from pathlib import Path
from typing import Callable, Optional, Sequence, Tuple

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from application.benchmark_service import ImplementationSpec
from application.find_in_project import SearchHit
from contracts.commands import COMMAND_TABLE, BenchmarkSpec
from contracts.view_states import EnvironmentViewState, RuntimeEnv
from ui import chrome
from ui.labels.shell import COMMAND_HELP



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


class _DiffHighlighter(QSyntaxHighlighter):
    """Colour unified-diff lines: additions, removals and hunk headers."""

    def highlightBlock(self, text: str) -> None:  # noqa: N802
        from ui import chrome

        colors = chrome.current_colors()
        key = None
        if text.startswith("+++") or text.startswith("---"):
            key = "text-muted"
        elif text.startswith("@@"):
            key = "accent"
        elif text.startswith("+"):
            key = "success"
        elif text.startswith("-"):
            key = "error"
        if key and colors.get(key):
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(colors[key]))
            if key in ("success", "error"):
                bg = QColor(colors[key])
                bg.setAlpha(28)
                fmt.setBackground(bg)
            self.setFormat(0, len(text), fmt)



def _runtime_line(tool: Optional[RuntimeEnv]) -> str:
    """Java and Node.js are looked for only when a file needs them; say which case it is."""
    if tool is None:
        return "Not looked for yet (checked when you open a file that needs it)"
    return f"Found ({tool.version})" if tool.found else tool.note


class BenchmarkDialog(QDialog):
    """Configure and launch an empirical multi-file classroom benchmark (D8.3)."""

    def __init__(
        self,
        implementations: Sequence[ImplementationSpec],
        *,
        default_warmups: int = 2,
        default_repetitions: int = 15,
        default_timeout_s: float = 30.0,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Run Classroom Benchmark")
        self.setModal(True)
        self.setMinimumWidth(720)
        self.resize(840, 520)
        self._impls = list(implementations)
        self._result_spec: Optional[BenchmarkSpec] = None
        self._input_bytes: bytes = b""

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        banner = QFrame(self)
        banner.setObjectName("bannerInfo")
        bl = QVBoxLayout(banner)
        bl.setContentsMargins(12, 8, 12, 8)
        lbl_note = QLabel(
            "Select at least two implementations to compare on identical stdin input. "
            "Warm-up runs are excluded from median/IQR statistics and checked against your chosen baseline.",
            banner,
        )
        lbl_note.setWordWrap(True)
        bl.addWidget(lbl_note)
        root.addWidget(banner)

        cols = QHBoxLayout()
        cols.setSpacing(12)

        grp_impls = QGroupBox("Implementations to compare", self)
        gil = QVBoxLayout(grp_impls)
        gil.setContentsMargins(10, 10, 10, 10)
        gil.setSpacing(8)
        self.impl_list = QListWidget(grp_impls)
        self.impl_list.setAccessibleName("Benchmark implementations list")
        for imp in self._impls:
            it = QListWidgetItem(f"{imp.id} ({imp.language}) — {imp.path}")
            it.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            it.setCheckState(Qt.CheckState.Checked)
            it.setData(Qt.ItemDataRole.UserRole, imp.path)
            self.impl_list.addItem(it)
        self.impl_list.itemChanged.connect(self._sync_validation)
        gil.addWidget(self.impl_list, 1)

        base_row = QHBoxLayout()
        base_row.addWidget(QLabel("Output baseline:", grp_impls))
        self.baseline_combo = QComboBox(grp_impls)
        self.baseline_combo.setAccessibleName("Trusted baseline implementation")
        for imp in self._impls:
            self.baseline_combo.addItem(f"{imp.id} ({imp.path})", imp.path)
        base_row.addWidget(self.baseline_combo, 1)
        gil.addLayout(base_row)
        cols.addWidget(grp_impls, 1)

        right_col = QVBoxLayout()
        right_col.setSpacing(10)

        grp_timing = QGroupBox("Timing && trials", self)
        tgrid = QGridLayout(grp_timing)
        tgrid.setContentsMargins(10, 10, 10, 10)
        tgrid.setHorizontalSpacing(10)
        tgrid.setVerticalSpacing(8)
        self.spin_warmups = QSpinBox(grp_timing)
        self.spin_warmups.setRange(0, 10)
        self.spin_warmups.setValue(max(0, int(default_warmups)))
        self.spin_warmups.setAccessibleName("Warmup runs")
        self.spin_reps = QSpinBox(grp_timing)
        self.spin_reps.setRange(1, 200)
        self.spin_reps.setValue(max(1, int(default_repetitions)))
        self.spin_reps.setAccessibleName("Measured repetitions")
        self.spin_timeout = QDoubleSpinBox(grp_timing)
        self.spin_timeout.setRange(1.0, 300.0)
        self.spin_timeout.setDecimals(1)
        self.spin_timeout.setSuffix(" s")
        self.spin_timeout.setValue(max(1.0, float(default_timeout_s)))
        self.spin_timeout.setAccessibleName("Per-trial timeout seconds")
        self.spin_size = QSpinBox(grp_timing)
        self.spin_size.setRange(0, 10_000_000)
        self.spin_size.setSpecialValueText("Auto")
        self.spin_size.setValue(0)
        self.spin_size.setAccessibleName("Nominal input size N")
        tgrid.addWidget(QLabel("Warm-ups", grp_timing), 0, 0)
        tgrid.addWidget(self.spin_warmups, 0, 1)
        tgrid.addWidget(QLabel("Repetitions", grp_timing), 0, 2)
        tgrid.addWidget(self.spin_reps, 0, 3)
        tgrid.addWidget(QLabel("Timeout", grp_timing), 1, 0)
        tgrid.addWidget(self.spin_timeout, 1, 1)
        tgrid.addWidget(QLabel("Nominal N", grp_timing), 1, 2)
        tgrid.addWidget(self.spin_size, 1, 3)
        tgrid.setColumnStretch(1, 1)
        tgrid.setColumnStretch(3, 1)
        right_col.addWidget(grp_timing)

        grp_stdin = QGroupBox("Standard input (optional)", self)
        sil = QVBoxLayout(grp_stdin)
        sil.setContentsMargins(10, 10, 10, 10)
        sil.setSpacing(6)
        stdin_hdr = QHBoxLayout()
        stdin_hdr.addWidget(QLabel("Fed identically to every trial:", grp_stdin), 1)
        btn_load_in = QPushButton("Load Input File…", grp_stdin)
        btn_load_in.setObjectName("outlineButton")
        btn_load_in.clicked.connect(self._load_input_file)
        stdin_hdr.addWidget(btn_load_in)
        sil.addLayout(stdin_hdr)
        self.stdin_box = QPlainTextEdit(grp_stdin)
        self.stdin_box.setPlaceholderText("Optional stdin text fed identically to every implementation…")
        self.stdin_box.setAccessibleName("Benchmark standard input")
        sil.addWidget(self.stdin_box, 1)
        right_col.addWidget(grp_stdin, 1)
        cols.addLayout(right_col, 1)
        root.addLayout(cols, 1)

        footer = QHBoxLayout()
        self.lbl_warn = QLabel("", self)
        self.lbl_warn.setWordWrap(True)
        footer.addWidget(self.lbl_warn, 1)
        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.btn_run = btns.button(QDialogButtonBox.StandardButton.Ok)
        self.btn_run.setText("Start Benchmark")
        self.btn_run.setObjectName("primaryButton")
        btns.accepted.connect(self._on_accept)
        btns.rejected.connect(self.reject)
        footer.addWidget(btns)
        root.addLayout(footer)

        self._sync_validation()

    @property
    def benchmark_spec(self) -> Optional[BenchmarkSpec]:
        return self._result_spec

    @property
    def input_bytes(self) -> bytes:
        return self._input_bytes

    def _checked_paths(self) -> list[str]:
        selected: list[str] = []
        for idx in range(self.impl_list.count()):
            it = self.impl_list.item(idx)
            if it is not None and it.checkState() == Qt.CheckState.Checked:
                p = it.data(Qt.ItemDataRole.UserRole)
                if isinstance(p, str):
                    selected.append(p)
        return selected

    def _sync_validation(self) -> None:
        checked = self._checked_paths()
        ok = len(checked) >= 2
        self.btn_run.setEnabled(ok)
        self.lbl_warn.setText(
            "" if ok else "Check at least two runnable source files in src/ to run a comparison."
        )

    def _load_input_file(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Select Benchmark Input File",
            "",
            "Text & Data Files (*.txt *.in *.csv *.*)",
        )
        if chosen:
            try:
                content = Path(chosen).read_text(encoding="utf-8", errors="replace")
                self.stdin_box.setPlainText(content)
            except OSError:
                return

    def _on_accept(self) -> None:
        checked = self._checked_paths()
        if len(checked) < 2:
            return
        baseline = str(self.baseline_combo.currentData() or checked[0])
        if baseline not in checked:
            baseline = checked[0]
        n_val = int(self.spin_size.value())
        self._input_bytes = self.stdin_box.toPlainText().encode("utf-8")
        self._result_spec = BenchmarkSpec(
            implementations=tuple(checked),
            input_size=n_val if n_val > 0 else None,
            repetitions=int(self.spin_reps.value()),
            warmups=int(self.spin_warmups.value()),
            timeout_s=float(self.spin_timeout.value()),
            baseline=baseline,
        )
        self.accept()


class CompareDialog(QDialog):
    """Side-by-side read-only Reference vs Active Code comparison with unified diff."""

    copy_reference_requested = Signal(str)

    def __init__(
        self,
        *,
        active_name: str,
        active_text: str,
        references: Sequence[Tuple[str, str]],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Compare with Reference — {active_name}")
        self.setModal(True)
        self.resize(920, 580)
        self._active_name = active_name
        self._active_text = active_text
        self._references = list(references)

        root = QVBoxLayout(self)
        root.setSpacing(8)

        top = QHBoxLayout()
        top.addWidget(QLabel("Reference file:", self))
        self.ref_combo = QComboBox(self)
        self.ref_combo.setAccessibleName("Reference file selector")
        for r_name, _txt in self._references:
            self.ref_combo.addItem(r_name, r_name)
        self.ref_combo.currentIndexChanged.connect(self._refresh_views)
        top.addWidget(self.ref_combo, 1)

        self.btn_copy_to_proj = QPushButton("Copy Reference into src/ as Editable File", self)
        self.btn_copy_to_proj.clicked.connect(self._emit_copy)
        self.btn_copy_to_proj.setEnabled(bool(self._references))
        top.addWidget(self.btn_copy_to_proj)
        root.addLayout(top)

        split = QSplitter(Qt.Orientation.Vertical, self)

        panes = QSplitter(Qt.Orientation.Horizontal, split)
        left_wrap = QWidget(panes)
        ll = QVBoxLayout(left_wrap)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(QLabel(f"Active File: {active_name}", left_wrap))
        self.left_edit = QPlainTextEdit(left_wrap)
        self.left_edit.setReadOnly(True)
        self.left_edit.setAccessibleName("Active buffer preview")
        mono = _monospace_font(self.left_edit.font().pointSizeF())
        self.left_edit.setFont(mono)
        self.left_edit.setPlainText(active_text)
        ll.addWidget(self.left_edit, 1)

        right_wrap = QWidget(panes)
        rl = QVBoxLayout(right_wrap)
        rl.setContentsMargins(0, 0, 0, 0)
        self.lbl_right = QLabel("Reference File (Read-Only)", right_wrap)
        rl.addWidget(self.lbl_right)
        self.right_edit = QPlainTextEdit(right_wrap)
        self.right_edit.setReadOnly(True)
        self.right_edit.setAccessibleName("Reference file preview")
        self.right_edit.setFont(mono)
        rl.addWidget(self.right_edit, 1)

        diff_wrap = QWidget(split)
        dl = QVBoxLayout(diff_wrap)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.addWidget(QLabel("Unified Diff (Reference → Active):", diff_wrap))
        self.diff_edit = QPlainTextEdit(diff_wrap)
        self.diff_edit.setReadOnly(True)
        self.diff_edit.setAccessibleName("Unified diff output")
        self.diff_edit.setFont(mono)
        self._diff_highlighter = _DiffHighlighter(self.diff_edit.document())
        dl.addWidget(self.diff_edit, 1)

        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        root.addWidget(split, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.accept)
        btns.accepted.connect(self.accept)
        root.addWidget(btns)

        self._refresh_views()

    def _refresh_views(self) -> None:
        idx = self.ref_combo.currentIndex()
        if not (0 <= idx < len(self._references)):
            self.right_edit.setPlainText("")
            self.diff_edit.setPlainText("No reference file attached.")
            return
        ref_name, ref_text = self._references[idx]
        self.lbl_right.setText(f"Reference: {ref_name} (Read-Only)")
        self.right_edit.setPlainText(ref_text)
        diff_lines = list(
            difflib.unified_diff(
                ref_text.splitlines(),
                self._active_text.splitlines(),
                fromfile=f"references/{ref_name}",
                tofile=self._active_name,
                lineterm="",
            )
        )
        self.diff_edit.setPlainText(
            "\n".join(diff_lines) if diff_lines else "Files are identical."
        )

    def _emit_copy(self) -> None:
        idx = self.ref_combo.currentIndex()
        if 0 <= idx < len(self._references):
            ref_name, _ = self._references[idx]
            self.copy_reference_requested.emit(f"references/{ref_name}")
            self.accept()


class RecoveryDialog(QDialog):
    """Prompt the user when unsaved crash-recovery journal snapshots are detected (D8.4)."""

    @staticmethod
    def _format_candidate(item: object) -> tuple[str, str]:
        if isinstance(item, str):
            return item, "journal_newer_than_file"
        rel = str(getattr(item, "rel_path", str(item)))
        reason = str(getattr(item, "reason", "journal_newer_than_file"))
        entry = getattr(item, "entry", None)
        ts = str(getattr(entry, "timestamp_utc", "") or "")
        ts_part = f" ({ts})" if ts else ""
        if reason == "file_newer_than_snapshot":
            return f"{rel} — disk file is newer than snapshot{ts_part}; kept on disk", reason
        if reason == "file_missing":
            return f"{rel} — file missing on disk (snapshot{ts_part})", reason
        if reason == "stale_lock":
            return f"{rel} — unclean shutdown{ts_part}", reason
        return f"{rel} — snapshot newer than disk{ts_part}", reason

    def __init__(
        self,
        candidate_paths: Sequence[object],
        parent: Optional[QWidget] = None,
        *,
        diff_for: Optional[Callable[[str], str]] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Recover Unsaved Work")
        self.setModal(True)
        self.setMinimumWidth(520)
        self._choice = "cancel"

        formatted = [self._format_candidate(p) for p in candidate_paths]
        reasons = [r for _, r in formatted]
        has_candidates = bool(reasons)
        all_disk_newer = has_candidates and all(r == "file_newer_than_snapshot" for r in reasons)
        has_disk_newer = any(r == "file_newer_than_snapshot" for r in reasons)

        if all_disk_newer:
            banner_text = (
                "ReplSlide found older recovery snapshots, but the files currently on disk "
                "are newer than every snapshot. Restoring is disabled so newer work is not overwritten; "
                "you can discard the stale recovery data."
            )
        elif has_disk_newer:
            banner_text = (
                "ReplSlide found recovery snapshots from a previous session. "
                "Restoring writes snapshots that are newer than disk (saving a backup copy of replaced "
                "disk files in .pw/journal), while files that are already newer on disk stay untouched."
            )
        else:
            banner_text = (
                "ReplSlide found unsaved recovery snapshots from a previous session. "
                "Restoring replaces the listed files with their saved snapshots and writes a backup copy "
                "of the replaced disk files to .pw/journal."
            )

        root = QVBoxLayout(self)
        root.setSpacing(10)

        banner = QFrame(self)
        banner.setObjectName("bannerWarning")
        bl = QVBoxLayout(banner)
        bl.setContentsMargins(10, 8, 10, 8)
        lbl = QLabel(banner_text, banner)
        lbl.setWordWrap(True)
        bl.addWidget(lbl)
        root.addWidget(banner)

        self.path_list = QListWidget(self)
        self.path_list.setAccessibleName("Recoverable files")
        for label_text, _reason in formatted:
            self.path_list.addItem(label_text)
        if not formatted:
            self.path_list.addItem("(Previous session closed uncleanly — lock recovered)")
        root.addWidget(self.path_list, 1)
        # v2.1 A14 (Build File 3.2.6): show what restoring the picked file would change.
        self._rels = [str(getattr(p, "rel_path", p)) for p in candidate_paths]
        self._diff_for = diff_for
        self.diff_view = QPlainTextEdit(self)
        self.diff_view.setReadOnly(True)
        self.diff_view.setAccessibleName("Changes the recovered copy would make")
        self.diff_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        self.diff_view.setFont(mono)
        self.diff_view.setMinimumHeight(160)
        self.diff_view.setVisible(diff_for is not None and bool(self._rels))
        root.addWidget(self.diff_view, 2)
        if self.diff_view.isVisibleTo(self):
            self.path_list.currentRowChanged.connect(self._show_diff)
            self.path_list.setCurrentRow(0)
            self.setMinimumWidth(680)

        btn_row = QHBoxLayout()
        self.btn_restore = QPushButton("Restore All Snapshots", self)
        self.btn_restore.setObjectName("primaryButton")
        self.btn_restore.setEnabled(not all_disk_newer)
        self.btn_restore.clicked.connect(lambda: self._choose("restore_all"))

        self.btn_discard = QPushButton("Discard Recovery Data", self)
        self.btn_discard.clicked.connect(lambda: self._choose("discard"))

        self.btn_later = QPushButton("Keep for Later", self)
        self.btn_later.clicked.connect(self.reject)

        btn_row.addWidget(self.btn_restore)
        btn_row.addWidget(self.btn_discard)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_later)
        root.addLayout(btn_row)

    def _show_diff(self, row: int) -> None:
        if self._diff_for is None or not (0 <= row < len(self._rels)):
            return
        try:
            text = self._diff_for(self._rels[row])
        except Exception:  # a broken snapshot must not take the dialog down
            text = "The changes could not be shown for this file."
        self.diff_view.setPlainText(text)

    @property
    def choice(self) -> str:
        return self._choice

    def _choose(self, action: str) -> None:
        self._choice = action
        self.accept()


def find_summary(hits: Sequence[SearchHit]) -> str:
    """The result line of Find in Project; says so when a limit stopped the search early
    (HP-016 / HPB-005), so a cut-off list is never presented as all the matches."""
    limit = getattr(hits, "limit", "")
    if limit == "hits":
        return (f"Showing the first {len(hits)} matches; there are more. "
                "Tick Case or Whole word, or search for something longer, to narrow it down.")
    if limit == "files":
        files = getattr(hits, "max_files", 0)
        return (f"{len(hits)} match(es) found in the first {files:,} files. This project has more "
                "files than Find in Project searches, so some matches may be missing.")
    return f"{len(hits)} match(es) found."


class FindInProjectDialog(QDialog):
    """Search across all project text files and jump directly to file:line."""

    location_selected = Signal(str, int)

    def __init__(
        self,
        search_fn: Callable[[str, bool, bool], list[SearchHit]],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Find in Project")
        self.setModal(False)
        self.resize(680, 440)
        self._search_fn = search_fn

        root = QVBoxLayout(self)
        root.setSpacing(8)

        bar = QHBoxLayout()
        self.query_edit = QLineEdit(self)
        self.query_edit.setPlaceholderText("Search text across project files…")
        self.query_edit.setAccessibleName("Project search query")
        self.query_edit.returnPressed.connect(self.run_search)
        bar.addWidget(self.query_edit, 1)

        self.chk_case = QCheckBox("Case", self)
        self.chk_word = QCheckBox("Whole word", self)
        bar.addWidget(self.chk_case)
        bar.addWidget(self.chk_word)

        self.btn_search = QPushButton("Find All", self)
        self.btn_search.setObjectName("primaryButton")
        self.btn_search.clicked.connect(self.run_search)
        bar.addWidget(self.btn_search)
        root.addLayout(bar)

        self.lbl_summary = QLabel("Enter a search term and press Find All.", self)
        root.addWidget(self.lbl_summary)

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["File", "Line", "Preview"])
        self.table.setAccessibleName("Project search results")
        self.table.verticalHeader().setVisible(False)
        chrome.narrow_columns(self.table)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemDoubleClicked.connect(self._on_item_activated)
        root.addWidget(self.table, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.close)
        root.addWidget(btns)

    def run_search(self) -> None:
        q = self.query_edit.text()
        if not q:
            self.table.setRowCount(0)
            self.lbl_summary.setText("Enter a search term.")
            return
        hits = self._search_fn(q, self.chk_case.isChecked(), self.chk_word.isChecked())
        self.table.setRowCount(len(hits))
        for row, hit in enumerate(hits):
            f_it = QTableWidgetItem(hit.file)
            f_it.setData(Qt.ItemDataRole.UserRole, (hit.file, hit.line))
            f_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            l_it = QTableWidgetItem(str(hit.line))
            l_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            p_it = QTableWidgetItem(hit.text.strip())
            p_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.table.setItem(row, 0, f_it)
            self.table.setItem(row, 1, l_it)
            self.table.setItem(row, 2, p_it)
        self.table.resizeColumnToContents(0)
        self.table.resizeColumnToContents(1)
        self.lbl_summary.setText(find_summary(hits))

    def _on_item_activated(self, item: QTableWidgetItem) -> None:
        first = self.table.item(item.row(), 0)
        if first is None:
            return
        loc = first.data(Qt.ItemDataRole.UserRole)
        if isinstance(loc, tuple) and len(loc) == 2:
            self.location_selected.emit(str(loc[0]), int(loc[1]))


class SelectToolchainDialog(QDialog):
    """Select active Python interpreter and C/C++ compiler for runs and benchmarks."""

    def __init__(
        self,
        *,
        python_options: Sequence[Tuple[str, str]],
        compiler_options: Sequence[Tuple[str, str]],
        current_python: str,
        current_compiler: str,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Select Compiler & Python Interpreter")
        self.setModal(True)
        self.setMinimumWidth(520)

        root = QVBoxLayout(self)
        form = QFormLayout()

        self.py_combo = QComboBox(self)
        self.py_combo.setAccessibleName("Python interpreter")
        for label, val in python_options:
            self.py_combo.addItem(label, val)
        idx_py = self.py_combo.findData(current_python)
        if idx_py >= 0:
            self.py_combo.setCurrentIndex(idx_py)
        form.addRow("Python interpreter:", self.py_combo)

        self.cc_combo = QComboBox(self)
        self.cc_combo.setAccessibleName("C and C++ compiler")
        for label, val in compiler_options:
            self.cc_combo.addItem(label, val)
        idx_cc = self.cc_combo.findData(current_compiler)
        if idx_cc >= 0:
            self.cc_combo.setCurrentIndex(idx_cc)
        form.addRow("C / C++ compiler:", self.cc_combo)

        root.addLayout(form)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)

    @property
    def selected_python(self) -> str:
        return str(self.py_combo.currentData() or "auto")

    @property
    def selected_compiler(self) -> str:
        return str(self.cc_combo.currentData() or "auto")


class EnvironmentDetailsDialog(QDialog):
    """Detailed machine readiness report with non-prescriptive install guidance."""

    reprobe_requested = Signal()

    def __init__(
        self,
        env: EnvironmentViewState,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Machine Readiness")
        self.setModal(True)
        self.resize(620, 420)

        root = QVBoxLayout(self)
        self.box = QPlainTextEdit(self)
        self.box.setReadOnly(True)
        self.box.setAccessibleName("Environment details")
        root.addWidget(self.box, 1)
        self.set_environment(env)

        row = QHBoxLayout()
        btn_reprobe = QPushButton("Re-probe Machine", self)
        btn_reprobe.clicked.connect(self.reprobe_requested.emit)
        row.addWidget(btn_reprobe)
        row.addStretch(1)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.accept)
        btns.accepted.connect(self.accept)
        row.addWidget(btns)
        root.addLayout(row)

    def set_environment(self, env: EnvironmentViewState) -> None:
        lines = [
            "=== ReplSlide — Machine Readiness ===",
            "",
            f"Microsoft PowerPoint : {'Found (' + env.powerpoint.version + ')' if env.powerpoint.found else 'Not detected — Outline/PDF modes remain available'}",
            f"  Note               : {env.powerpoint.note or 'Ready'}",
            "",
            f"Python 3 Interpreter : {'Found (' + env.python.version + ')' if env.python.found else 'Not detected on PATH'}",
            f"  Executable         : {env.python.path or '—'}",
            "",
            f"C / C++ Compiler     : {'Found (' + env.c_compiler.name + ' ' + env.c_compiler.version + ')' if env.c_compiler.found else 'Not detected on PATH (install MinGW-w64 GCC, LLVM Clang, or MSVC Build Tools to compile C/C++)'}",
            f"  Executable         : {env.c_compiler.path or '—'}",
            "",
            f"Java (JDK)           : {_runtime_line(env.jdk)}",
            f"Node.js              : {_runtime_line(env.node)}",
            "",
            f"LibreOffice (PDF)    : {'Found (' + env.libreoffice.version + ')' if env.libreoffice.found else 'Not installed (optional static slide fallback)'}",
            f"QtPdf Renderer       : {'Available' if env.qtpdf_available else 'Not available'}",
        ]
        self._env_lines = lines
        self._render()

    def set_math_lines(self, lines: list[str]) -> None:
        """P3-31: maths tools block (R, LaTeX, Python maths stack) appended to the report."""
        self._math_lines = list(lines)
        self._render()

    def _render(self) -> None:
        lines = list(getattr(self, "_env_lines", []))
        math = getattr(self, "_math_lines", [])
        if math:
            lines += ["", *math]
        self.box.setPlainText("\n".join(lines))


class DiagnosticReportDialog(QDialog):
    """Preview redacted diagnostic report Markdown and copy to clipboard (R-096)."""

    def __init__(
        self,
        report_markdown: str,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Diagnostic Report (Redacted)")
        self.setModal(True)
        self.resize(700, 480)
        self._report = report_markdown

        root = QVBoxLayout(self)
        lbl = QLabel(
            "User profile paths and credentials have been redacted. Review below before copying:",
            self,
        )
        lbl.setWordWrap(True)
        root.addWidget(lbl)

        self.viewer = QPlainTextEdit(self)
        self.viewer.setReadOnly(True)
        self.viewer.setPlainText(report_markdown)
        self.viewer.setAccessibleName("Redacted diagnostic report")
        root.addWidget(self.viewer, 1)

        row = QHBoxLayout()
        self.btn_copy = QPushButton("Copy to Clipboard", self)
        self.btn_copy.setObjectName("primaryButton")
        self.btn_copy.clicked.connect(self._copy)
        row.addWidget(self.btn_copy)
        self.lbl_copied = QLabel("", self)
        row.addWidget(self.lbl_copied)
        row.addStretch(1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.accept)
        btns.accepted.connect(self.accept)
        row.addWidget(btns)
        root.addLayout(row)

    def _copy(self) -> None:
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(self._report)
            self.lbl_copied.setText("Copied to clipboard.")


class HelpShortcutsDialog(QDialog):
    """Searchable keyboard shortcuts & classroom quick-start reference (F1)."""

    def __init__(
        self,
        overrides: Optional[dict[str, str]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Help & Keyboard Shortcuts")
        self.setModal(True)
        self.resize(840, 560)
        self._overrides = dict(overrides or {})

        root = QVBoxLayout(self)
        self.filter_edit = QLineEdit(self)
        self.filter_edit.setPlaceholderText("Search commands or shortcuts (e.g. Spotlight, F5, Run)…")
        self.filter_edit.setAccessibleName("Filter shortcuts")
        self.filter_edit.textChanged.connect(self._apply_filter)
        root.addWidget(self.filter_edit)

        self.table = QTableWidget(len(COMMAND_TABLE), 3, self)
        self.table.setHorizontalHeaderLabels(["Command", "Shortcut", "Works in"])
        self.table.setAccessibleName("Keyboard shortcuts reference")
        self.table.verticalHeader().setVisible(False)
        chrome.narrow_columns(self.table)
        from PySide6.QtWidgets import QHeaderView

        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for row, spec in enumerate(COMMAND_TABLE):
            sc = self._overrides.get(spec.id, spec.shortcut or "—")
            what = COMMAND_HELP.get(spec.id, "")
            label = f"{spec.label}: {what}" if what else spec.label
            for col, txt in enumerate((label, sc or "—", spec.scope)):
                it = QTableWidgetItem(txt)
                it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(row, col, it)
        self.table.setColumnWidth(1, 190)
        self.table.setColumnWidth(2, 170)
        hh.sectionResized.connect(lambda i, _o, _n: self.table.resizeRowsToContents() if i == 0 else None)
        root.addWidget(self.table, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.accept)
        btns.accepted.connect(self.accept)
        root.addWidget(btns)

    def _apply_filter(self, needle: str) -> None:
        q = needle.strip().lower()
        for row in range(self.table.rowCount()):
            match = not q or any(
                q in (self.table.item(row, col).text().lower() if self.table.item(row, col) else "")
                for col in range(self.table.columnCount())
            )
            self.table.setRowHidden(row, not match)


class AboutLicensesDialog(QDialog):
    """About ReplSlide and open-source dynamic linking / licence notices."""

    def __init__(
        self,
        app_version: str,
        third_party_text: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("About ReplSlide & Licences")
        self.setModal(True)
        self.resize(660, 460)

        root = QVBoxLayout(self)
        hdr = QLabel(f"ReplSlide v{app_version}", self)
        hf = QFont(self.font())
        hf.setPixelSize(18)
        hf.setWeight(QFont.Weight.DemiBold)
        hdr.setFont(hf)
        root.addWidget(hdr)

        sub = QLabel(
            "Native offline Windows classroom environment for side-by-side live coding and presentations.\n"
            "Built with Python & Qt for Python (PySide6, dynamically linked under LGPLv3).",
            self,
        )
        sub.setWordWrap(True)
        root.addWidget(sub)

        self.lic_box = QTextEdit(self)
        self.lic_box.setReadOnly(True)
        self.lic_box.setAccessibleName("Third-party licence notices")
        default_notice = (
            "ReplSlide — MIT License.\n\n"
            "Third-Party Components & Attribution:\n"
            "• PySide6 / Qt 6 — Licensed under the GNU Lesser General Public License v3 (LGPLv3), "
            "dynamically linked as unmodified shared libraries (.dll / .pyd).\n"
            "• Lucide Icons — ISC License (Copyright © Lucide Contributors) and MIT License "
            "for Feather-derived icons (Copyright © Cole Bemis).\n"
            "• pywin32 — PSF License; Send2Trash — BSD License.\n"
            "• Architectural & snippet format references: microsoft/vscode (MIT), "
            "storytold/deckcraft (MIT OR Apache-2.0), geovens/gInk (MIT).\n"
            "See THIRD_PARTY_NOTICES.md in the application directory for full license texts."
        )
        if third_party_text:
            self.lic_box.setMarkdown(third_party_text.replace("`", ""))  # code marks only add a second font
        else:
            self.lic_box.setPlainText(default_notice)
        root.addWidget(self.lic_box, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.accept)
        btns.accepted.connect(self.accept)
        root.addWidget(btns)


class _WelcomeBanner(QWidget):
    """Atmospheric studio header banner for FirstRunNoticeDialog."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        from ui import chrome
        from ui.studio_art import BrandEmblemWidget, fallback_colors, is_dark_colors

        self._colors = chrome.current_colors() or fallback_colors()
        self._is_dark = is_dark_colors(self._colors)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(14)

        self.emblem = BrandEmblemWidget(44, self)
        self.emblem.set_colors(self._colors)
        lay.addWidget(self.emblem, 0, Qt.AlignmentFlag.AlignVCenter)

        col = QVBoxLayout()
        col.setSpacing(3)
        eyebrow = QLabel("FIRST-RUN ORIENTATION", self)
        eyebrow.setObjectName("eyebrowPill")
        title = QLabel("Welcome to ReplSlide", self)
        title.setObjectName("dialogTitle")
        sub = QLabel("Live code, terminal, whiteboard, and PowerPoint slides unified offline.", self)
        sub.setObjectName("mutedLabel")
        sub.setWordWrap(True)
        col.addWidget(eyebrow, 0, Qt.AlignmentFlag.AlignLeft)
        col.addWidget(title)
        col.addWidget(sub)
        lay.addLayout(col, 1)

    def paintEvent(self, _event) -> None:  # noqa: N802
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter
        from ui.studio_art import paint_studio_backdrop

        painter = QPainter(self)
        paint_studio_backdrop(
            painter,
            QRectF(self.rect()),
            self._colors,
            is_dark=self._is_dark,
            variant="onboarding",
        )
        painter.end()


class FirstRunNoticeDialog(QDialog):
    """Concise, non-nagging first-run orientation card."""

    def __init__(self, env: EnvironmentViewState, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Welcome to ReplSlide")
        self.setModal(True)
        self.setMinimumWidth(560)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 18)
        root.setSpacing(14)

        banner = _WelcomeBanner(self)
        root.addWidget(banner)

        body = QVBoxLayout()
        body.setContentsMargins(22, 2, 22, 0)
        body.setSpacing(12)

        card = QFrame(self)
        card.setObjectName("cardSurface")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(8)
        hdr = QLabel("Detected on this machine", card)
        hdr.setObjectName("fieldLabel")
        cl.addWidget(hdr)

        rows = (
            ("Microsoft PowerPoint", f"Ready ({env.powerpoint.version})" if env.powerpoint.found else "Not detected (Outline mode enabled)", env.powerpoint.found),
            ("Python Interpreter", f"Ready ({env.python.version})" if env.python.found else "Not detected", env.python.found),
            ("C / C++ Compiler", f"Ready ({env.c_compiler.name})" if env.c_compiler.found else "Not detected", env.c_compiler.found),
        )
        for name, detail, ok in rows:
            r = QHBoxLayout()
            r.setSpacing(10)
            name_lbl = QLabel(name, card)
            name_lbl.setObjectName("fieldLabel")
            pill = QLabel(detail, card)
            pill.setObjectName("chipSuccess" if ok else "chip")
            r.addWidget(name_lbl, 1)
            r.addWidget(pill, 0, Qt.AlignmentFlag.AlignRight)
            cl.addLayout(r)
        body.addWidget(card)

        tip = QFrame(self)
        tip.setObjectName("bannerInfo")
        tl = QHBoxLayout(tip)
        tl.setContentsMargins(14, 10, 14, 10)
        lbl = QLabel(
            "Tip: Click Samples on the Home screen and open one to explore a ready-made lesson."
            + chr(10) + chr(10)
            # R-068 execution disclaimer: nothing runs automatically, and code that does run
            # is not isolated from the user's files.
            + "Code only runs when you press Run. Programs you run have the same access as you do. "
            "This is not a sandbox.",
            tip,
        )
        lbl.setWordWrap(True)
        tl.addWidget(lbl)
        body.addWidget(tip)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok, self)
        ok_btn = btns.button(QDialogButtonBox.StandardButton.Ok)
        ok_btn.setText("Get Started")
        ok_btn.setObjectName("primaryButton")
        ok_btn.setMinimumHeight(36)
        btns.accepted.connect(self.accept)
        body.addWidget(btns)
        root.addLayout(body)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        from ui import chrome
        from ui.studio_art import apply_windows_titlebar_theme, is_dark_colors

        apply_windows_titlebar_theme(self, is_dark_colors(chrome.current_colors()))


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
