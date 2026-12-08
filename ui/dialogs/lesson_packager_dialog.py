"""Student Lesson Packager dialog (P2-13): choose, preview, then write the zip."""
from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from application.lesson_packager import (
    PackageOptions,
    PackagePlan,
    default_zip_name,
    plan_package,
    write_package,
)
from contracts.errors import AppError


def _fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB"):
        if n < 1024 or unit == "MB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} MB"


def _checklist(items: Sequence[tuple[str, object]], parent: QWidget, *, checked: bool = True) -> QListWidget:
    lw = QListWidget(parent)
    for label, data in items:
        it = QListWidgetItem(label)
        it.setData(Qt.ItemDataRole.UserRole, data)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        it.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        lw.addItem(it)
    return lw


def _checked(lw: QListWidget) -> list:
    return [lw.item(i).data(Qt.ItemDataRole.UserRole) for i in range(lw.count())
            if lw.item(i).checkState() == Qt.CheckState.Checked]


class LessonPackagerDialog(QDialog):
    def __init__(
        self,
        project_root: Path,
        base: PackageOptions,
        *,
        checkpoints: Sequence[tuple[str, str]] = (),
        checkpoint_text: Callable[[str], tuple[str, str]] = lambda _cid: ("", ""),
        end_of_class_extras: Callable[[], tuple[str, Mapping[str, bytes]]] = lambda: ("", {}),
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export Student Lesson Pack")
        self.resize(860, 620)
        self._root = Path(project_root)
        self._base = base
        self._checkpoint_text = checkpoint_text
        self._extras = end_of_class_extras
        self._extras_cache: Optional[tuple[str, Mapping[str, bytes]]] = None
        self.plan: Optional[PackagePlan] = None
        self.written: Optional[Path] = None

        lay = QVBoxLayout(self)
        cols = QHBoxLayout()
        left = QVBoxLayout()
        left.addWidget(QLabel("Slides", self))
        self.slide_list = _checklist([(f"{s.index}. {s.title}", s.index) for s in base.slides], self)
        left.addWidget(self.slide_list, 2)
        self.chk_deck = QCheckBox("Include the .pptx deck", self)
        left.addWidget(self.chk_deck)
        left.addWidget(QLabel("Starter files", self))
        self.starter_list = _checklist([(p, p) for p in base.starter_files], self)
        left.addWidget(self.starter_list, 1)
        self.chk_refs = QCheckBox(f"Include reference files ({len(base.reference_files)})", self)
        self.chk_refs.setEnabled(bool(base.reference_files))
        left.addWidget(self.chk_refs)
        self.chk_notes = QCheckBox("Include my private notes", self)
        self.chk_notes.setToolTip("Off by default: your notes stay out of student packs")
        left.addWidget(self.chk_notes)
        self.chk_end = QCheckBox("End-of-class bundle (final code, diff, notes as HTML, whiteboard, benchmark CSV)", self)
        left.addWidget(self.chk_end)
        row = QHBoxLayout()
        row.addWidget(QLabel("Diff from checkpoint", self))
        self.combo_cp = QComboBox(self)
        self.combo_cp.addItem("(none)", "")
        for cid, label in checkpoints:
            self.combo_cp.addItem(label, cid)
        row.addWidget(self.combo_cp, 1)
        left.addLayout(row)
        left.addWidget(QLabel("Instructions for students", self))
        self.instructions = QPlainTextEdit(self)
        self.instructions.setPlaceholderText("What to do with these files…")
        self.instructions.setMaximumHeight(90)
        left.addWidget(self.instructions)
        cols.addLayout(left, 1)

        right = QVBoxLayout()
        right.addWidget(QLabel("Preview — nothing is written until you click Export", self))
        self.preview = QTreeWidget(self)
        self.preview.setHeaderLabels(["File", "Size"])
        self.preview.setColumnWidth(0, 300)
        right.addWidget(self.preview, 1)
        self.lbl_total = QLabel("", self)
        self.lbl_total.setObjectName("captionLabel")
        self.lbl_total.setWordWrap(True)
        right.addWidget(self.lbl_total)
        cols.addLayout(right, 1)
        lay.addLayout(cols, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        self.btn_export = btns.addButton("Export…", QDialogButtonBox.ButtonRole.AcceptRole)
        self.btn_export.setObjectName("primaryButton")
        btns.rejected.connect(self.reject)
        self.btn_export.clicked.connect(self._export_clicked)
        lay.addWidget(btns)

        for w in (self.chk_deck, self.chk_refs, self.chk_notes, self.chk_end):
            w.toggled.connect(self.refresh_preview)
        self.combo_cp.currentIndexChanged.connect(self.refresh_preview)
        self.slide_list.itemChanged.connect(self.refresh_preview)
        self.starter_list.itemChanged.connect(self.refresh_preview)
        self.instructions.textChanged.connect(self.refresh_preview)
        self.chk_refs.setChecked(bool(base.reference_files))
        self.refresh_preview()

    def options(self) -> PackageOptions:
        end = self.chk_end.isChecked()
        cp = None
        cid = self.combo_cp.currentData()
        if end and cid:
            try:
                cp = self._checkpoint_text(str(cid))
            except Exception:
                cp = None
        if end and self._extras_cache is None:
            self._extras_cache = self._extras()  # render notes/whiteboard once
        notes_html, boards = self._extras_cache if end and self._extras_cache else ("", {})
        return dataclasses.replace(
            self._base,
            chosen_slides=set(_checked(self.slide_list)),
            include_deck=self.chk_deck.isChecked(),
            starter_files=tuple(_checked(self.starter_list)),
            reference_files=self._base.reference_files if self.chk_refs.isChecked() else (),
            instructions=self.instructions.toPlainText(),
            include_private_notes=self.chk_notes.isChecked(),
            end_of_class=end,
            starting_checkpoint=cp,
            notes_html=notes_html,
            board_pngs=dict(boards),
            benchmark_csv=self._base.benchmark_csv if end else "",
        )

    def refresh_preview(self) -> PackagePlan:
        self.plan = plan_package(self._root, self.options())
        self.preview.clear()
        folders: dict[str, QTreeWidgetItem] = {}
        for e in self.plan.entries:
            folder, _, name = e.arcname.rpartition("/")
            parent = self.preview.invisibleRootItem()
            if folder:
                if folder not in folders:
                    folders[folder] = QTreeWidgetItem(parent, [f"{folder}/", ""])
                    folders[folder].setExpanded(True)
                parent = folders[folder]
            QTreeWidgetItem(parent, [name, _fmt_size(e.size)])
        msg = f"{len(self.plan.entries)} files · {_fmt_size(self.plan.total_size)} before compression."
        if self.plan.warnings:
            msg += "  " + "  ".join(self.plan.warnings)
        self.lbl_total.setText(msg)
        return self.plan

    def export_to(self, dest: Path) -> Path:
        plan = self.refresh_preview()
        self.written = write_package(plan, dest, top_folder=Path(dest).stem)
        return self.written

    def _export_clicked(self) -> None:
        name = default_zip_name(self.options())
        path, _ = QFileDialog.getSaveFileName(self, "Save Lesson Pack", str(Path.home() / name), "Zip archive (*.zip)")
        if not path:
            return
        try:
            self.export_to(Path(path))
        except (AppError, OSError, ValueError) as exc:
            msg = str(exc) or exc.__class__.__name__
            QMessageBox.warning(self, "Lesson Pack Not Saved", f"The lesson pack could not be saved.\n\n{msg}")
            return
        self.accept()
