"""Student lesson pack (P2-13, drawn for v2.9.1): choose, see what students get, then write the zip."""
from __future__ import annotations

import dataclasses
from pathlib import Path, PurePosixPath
from typing import Callable, Mapping, Optional, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QToolButton,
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
from ui import chrome
from ui.dialogs.help_dialogs import field, group_heading
from ui.widgets.card_rows import CardRow, RowCard, TickRow
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.info_line import InfoLine
from ui.widgets.scroll_card import ScrollCard

_ICONS = {".pptx": "presentation", ".ppt": "presentation", ".png": "image", ".jpg": "image", ".jpeg": "image",
          ".md": "book-open", ".html": "book-open", ".csv": "bar-chart", ".diff": "git-compare"}


def _fmt_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    return f"{n / 1024:.0f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"


def _names(names: Sequence[str]) -> str:
    """"main.c and sort.py", or the first two and how many more."""
    names = list(names)
    if len(names) > 3:
        return f"{names[0]}, {names[1]} and {len(names) - 2} more"
    return " and ".join(p for p in (", ".join(names[:-1]), names[-1] if names else "") if p)


def _checklist(name: str, items: Sequence[tuple[str, object]], parent: QWidget) -> QListWidget:
    lw = QListWidget(parent)
    lw.setObjectName("studioList")
    lw.setAccessibleName(name)
    for label, data in items:
        it = QListWidgetItem(label)
        it.setData(Qt.ItemDataRole.UserRole, data)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        it.setCheckState(Qt.CheckState.Checked)
        lw.addItem(it)
    lw.setFixedHeight(28 * min(max(len(items), 1), 4) + 8)
    lw.hide()
    return lw


def _checked(lw: QListWidget) -> list:
    return [lw.item(i).data(Qt.ItemDataRole.UserRole) for i in range(lw.count())
            if lw.item(i).checkState() == Qt.CheckState.Checked]


class LessonPackagerDialog(DialogShell):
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
        super().__init__("Student lesson pack", "Choose what students get. Nothing is written until you press Export.",
                         parent=parent)
        self.resize(820, 668)
        self._root = Path(project_root)
        self._base = base
        self._checkpoint_text = checkpoint_text
        self._extras = end_of_class_extras
        self._extras_cache: Optional[tuple[str, Mapping[str, bytes]]] = None
        self.plan: Optional[PackagePlan] = None
        self.written: Optional[Path] = None

        columns = QHBoxLayout()
        columns.setSpacing(14)
        self.body.addLayout(columns, 1)
        scroll = QScrollArea(self)
        scroll.setObjectName("bareScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        page = QWidget(scroll)
        page.setObjectName("plainPage")
        left = QVBoxLayout(page)
        left.setContentsMargins(0, 0, 4, 0)
        left.setSpacing(12)

        card = RowCard(page)
        deck = base.deck_path.name if base.deck_path is not None else ""
        references = [Path(r).name for r in base.reference_files]
        self.slide_list = _checklist("Slides in the pack", [(f"{s.index}. {s.title}", s.index) for s in base.slides], card)
        self.starter_list = _checklist("Starter code in the pack", [(p, p) for p in base.starter_files], card)
        self.row_slides, self.btn_choose_slides = self._tick(card, "Slides", self.slide_list)
        self.row_deck = self._row(card, "PowerPoint file", f"{deck}, with any speaker notes in it" if deck else "This lesson has none")
        self.row_starter, self.btn_choose_starter = self._tick(card, "Starter code", self.starter_list)
        self.row_refs = self._row(card, "Reference answers", f"{_names(references)}, hidden unless you tick this" if references
                                  else "This lesson has none")
        self.row_notes = self._row(card, "Private notes", "")
        self.row_end = self._row(card, "End-of-class bundle", "Final code, changes, notes and board")
        self.chk_slides, self.chk_deck, self.chk_starter = self.row_slides.box, self.row_deck.box, self.row_starter.box
        self.chk_refs, self.chk_notes, self.chk_end = self.row_refs.box, self.row_notes.box, self.row_end.box
        for box, there in ((self.chk_slides, base.slides), (self.chk_deck, deck), (self.chk_starter, base.starter_files),
                           (self.chk_refs, references)):
            box.setEnabled(bool(there))
        self.chk_slides.setChecked(bool(base.slides))
        self.chk_starter.setChecked(bool(base.starter_files))
        left.addWidget(card)

        self.combo_cp = QComboBox(page)
        self.combo_cp.addItem("Leave out what changed", "")
        for cid, label in checkpoints:
            self.combo_cp.addItem(label, cid)
        self.combo_cp.setAccessibleName("Show changes since")
        self.combo_cp.setToolTip("Part of the end-of-class bundle: what changed in the code since a saved version")
        left.addLayout(field("Show changes since", self.combo_cp, page))
        self.instructions = QPlainTextEdit(page)
        self.instructions.setAccessibleName("Instructions for students")
        self.instructions.setPlaceholderText("What should they do with these files?")
        self.instructions.setTabChangesFocus(True)
        self.instructions.setFixedHeight(70)
        left.addLayout(field("Instructions for students", self.instructions, page))
        left.addStretch(1)
        scroll.setWidget(page)
        page.setAutoFillBackground(False)
        columns.addWidget(scroll, 60)

        right = QVBoxLayout()
        right.setSpacing(6)
        right.addWidget(group_heading("In the pack", self))
        self.preview = ScrollCard("In the pack", self)
        right.addWidget(self.preview)
        self.lbl_warning = InfoLine("", parent=self)
        self.lbl_warning.hide()
        right.addWidget(self.lbl_warning)
        right.addStretch(1)
        columns.addLayout(right, 40)

        self.lbl_total = QLabel("", self)
        self.lbl_total.setObjectName("shellPurpose")
        self.buttons.addWidget(self.lbl_total)
        self.buttons.addStretch(1)
        self.add_button("Cancel", "ghostButton").clicked.connect(self.reject)
        self.btn_export = self.add_button("Export", "primaryButton")
        self.btn_export.clicked.connect(self._export_clicked)

        for box, items in ((self.chk_slides, self.slide_list), (self.chk_starter, self.starter_list)):
            box.toggled.connect(lambda on, lw=items: self._tick_all_again(on, lw))
        for w in (self.chk_slides, self.chk_starter, self.chk_deck, self.chk_refs, self.chk_notes, self.chk_end):
            w.toggled.connect(self.refresh_preview)
        self.combo_cp.currentIndexChanged.connect(self.refresh_preview)
        self.slide_list.itemChanged.connect(self.refresh_preview)
        self.starter_list.itemChanged.connect(self.refresh_preview)
        self.instructions.textChanged.connect(self.refresh_preview)
        self.refresh_preview()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.preview.fit(120)

    # -- the ticks -----------------------------------------------------------------------------

    @staticmethod
    def _row(card: RowCard, title: str, line: str) -> TickRow:
        row = TickRow(title, line, card)
        card.add_row(row)
        return row

    def _tick(self, card: RowCard, title: str, items: QListWidget) -> tuple[TickRow, QToolButton]:
        """A row whose single things can be chosen too, in a list that opens under it."""
        row = self._row(card, title, " ")
        choose = QToolButton(row)
        choose.setObjectName("floatingBarButton")
        choose.setCheckable(True)
        choose.setAccessibleName(f"Choose from {title.lower()}")
        choose.setToolTip("Choose which ones")
        chrome.bind_icon(choose, "chevron-down")
        choose.setVisible(items.count() > 1)
        choose.toggled.connect(items.setVisible)
        row.row.insertWidget(row.row.indexOf(row.box), choose)
        card.add_row(items)
        return row, choose

    @staticmethod
    def _tick_all_again(on: bool, items: QListWidget) -> None:
        if on and not _checked(items):
            for i in range(items.count()):
                items.item(i).setCheckState(Qt.CheckState.Checked)

    def _say_what_is_chosen(self) -> None:
        slides, files = _checked(self.slide_list), [PurePosixPath(p).name for p in _checked(self.starter_list)]
        total = self.slide_list.count()
        self.row_slides.say("This lesson has none" if not total else
                            f"{len(slides) if len(slides) == total else f'{len(slides)} of {total}'} "
                            f"slide{'' if total == 1 else 's'}, as pictures and an outline")
        total = self.starter_list.count()
        some = f"{len(files)} of {total}: " if 0 < len(files) < total else ""
        self.row_starter.say(some + _names(files) if files else ("None chosen" if total else "This lesson has none"))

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
            chosen_slides=set(_checked(self.slide_list)) if self.chk_slides.isChecked() else set(),
            include_deck=self.chk_deck.isChecked(),
            starter_files=tuple(_checked(self.starter_list)) if self.chk_starter.isChecked() else (),
            reference_files=self._base.reference_files if self.chk_refs.isChecked() else (),
            instructions=self.instructions.toPlainText(),
            include_private_notes=self.chk_notes.isChecked(),
            end_of_class=end,
            starting_checkpoint=cp,
            notes_html=notes_html,
            board_pngs=dict(boards),
            benchmark_csv=self._base.benchmark_csv if end else "",
        )

    def refresh_preview(self, *_changed) -> PackagePlan:
        self.combo_cp.setEnabled(self.chk_end.isChecked())
        self._say_what_is_chosen()
        self.plan = plan_package(self._root, self.options())
        names = [e.arcname for e in self.plan.entries]
        if [r.toolTip() for r in self.preview.rows] != names:
            self.preview.clear()
            for name in names:
                path = PurePosixPath(name)
                row = CardRow(_ICONS.get(path.suffix.lower(), "file-code"), path.name, " ", self.preview)
                row.setToolTip(name)
                self.preview.add_row(row)
            self.preview.fit(120)
        for row, e in zip(self.preview.rows, self.plan.entries):  # typing instructions only changes a size
            folder = e.arcname.rpartition("/")[0]
            row.say(_fmt_size(e.size) + (f", in {folder}" if folder else ""))
        count = len(names)
        self.lbl_total.setText(f"{count} file{'' if count == 1 else 's'}, {_fmt_size(self.plan.total_size)}")
        self.lbl_warning.setVisible(bool(self.plan.warnings))
        self.lbl_warning.say("\n".join(self.plan.warnings))
        return self.plan

    def export_to(self, dest: Path) -> Path:
        plan = self.refresh_preview()
        self.written = write_package(plan, dest, top_folder=Path(dest).stem)
        return self.written

    def _export_clicked(self) -> None:
        name = default_zip_name(self.options())
        path, _ = QFileDialog.getSaveFileName(self, "Save the lesson pack", str(Path.home() / name), "Zip archive (*.zip)")
        if not path:
            return
        try:
            self.export_to(Path(path))
        except (AppError, OSError, ValueError) as exc:
            msg = str(exc) or exc.__class__.__name__
            QMessageBox.warning(self, "Lesson pack not saved", f"The lesson pack could not be saved.\n\n{msg}")
            return
        self.accept()
