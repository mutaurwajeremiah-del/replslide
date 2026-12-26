"""The two small windows of a start: Welcome, and Recover unsaved work."""
from __future__ import annotations

from datetime import datetime
from pathlib import PurePosixPath
from typing import Callable, Optional, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QToolButton, QWidget

from application.compiler_name import compiler_name
from contracts.view_states import EnvironmentViewState
from ui import chrome
from ui.widgets.card_rows import CardRow, RowCard
from ui.widgets.dialog_shell import DialogShell


class FirstRunNoticeDialog(DialogShell):
    """What works on this PC, and that code is not run in a sandbox. Shown once."""

    def __init__(self, env: EnvironmentViewState, parent: Optional[QWidget] = None) -> None:
        super().__init__("Welcome to ReplSlide", "Live code, slides, notes and a whiteboard in one window.", parent=parent)
        self.setModal(True)
        self.setMinimumWidth(560)
        self.wants_sample = False

        card = RowCard(self)
        compiler = compiler_name(env.c_compiler.name, env.c_compiler.version)
        for icon, name, found, line in (
            ("presentation", "Microsoft PowerPoint", env.powerpoint.found,
             _version(env.powerpoint.version) if env.powerpoint.found else "Slides open as an outline without it"),
            ("file-code", "Python", env.python.found,
             _version(env.python.version) if env.python.found else "Needed only to run Python code"),
            ("cpu", "C and C++ compiler", env.c_compiler.found,
             compiler if env.c_compiler.found else "Needed only to run C and C++ code"),
        ):
            row = CardRow(icon, name, line, card)
            chip = QLabel("Ready" if found else "Not found", row)
            chip.setObjectName("chipSuccess" if found else "chip")
            row.row.addWidget(chip)
            card.add_row(row)
        self.body.addWidget(card)

        note = QFrame(self)
        note.setObjectName("noteCard")
        lay = QHBoxLayout(note)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(10)
        mark = QToolButton(note)
        mark.setObjectName("cardPicture")
        mark.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        mark.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        chrome.bind_icon(mark, "info", role="accent", size=16)
        lay.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        words = QLabel(  # R-068: nothing runs by itself, and what runs is not kept apart from the teacher's files
            "Code runs only when you press Run, with the same access to this PC as you have. It is not a sandbox.", note
        )
        words.setWordWrap(True)
        lay.addWidget(words, 1)
        self.body.addWidget(note)
        self.body.addStretch(1)

        self.btn_sample = self.add_button("Open a sample lesson")
        self.btn_sample.clicked.connect(self._take_sample)
        self.buttons.addStretch(1)
        self.btn_start = self.add_button("Get started", "primaryButton")
        self.btn_start.clicked.connect(self.accept)
        self.btn_start.setFocus()

    def _take_sample(self) -> None:
        self.wants_sample = True
        self.accept()


def _version(text: str) -> str:
    text = text.strip()
    return f"Version {text.removesuffix('.0')}" if text else "Installed"


_FILE_ICONS = {".md": "book-open", ".txt": "book-open", ".json": "settings"}
_KEPT = "file_newer_than_snapshot"


def _when(stamp: str) -> str:
    """'13:42', or '24 December, 13:42' when it was another day."""
    try:
        then = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return ""
    clock = f"{then:%H:%M}"
    return clock if then.date() == datetime.now().astimezone().date() else f"{then.day} {then:%B}, {clock}"


class _FileRow(CardRow):
    def __init__(self, found: object, parent: QWidget) -> None:
        self.rel = str(getattr(found, "rel_path", found))
        self.reason = str(getattr(found, "reason", "journal_newer_than_file"))
        when = _when(str(getattr(getattr(found, "entry", None), "timestamp_utc", "") or ""))
        copy = f"Saved copy from {when}" if when else "Saved copy"
        line = {
            _KEPT: f"The file is newer than the {copy[0].lower()}{copy[1:]}, so it is kept",
            "file_missing": f"{copy}. The file itself is gone",
            "stale_lock": f"{copy}, the same as the file",
        }.get(self.reason, f"{copy}, newer than the file")
        path = PurePosixPath(self.rel.replace("\\", "/"))
        super().__init__(_FILE_ICONS.get(path.suffix.lower(), "file-code"), path.name, line, parent)
        self.lbl_title.setToolTip(self.rel)
        self.row.setContentsMargins(10, 8, 0, 8)
        self.tick = QCheckBox(self)
        self.tick.setObjectName("rowTick")
        self.tick.setAccessibleName(f"Restore {self.rel}")
        self.tick.setChecked(self.reason != _KEPT)
        self.tick.setEnabled(self.reason != _KEPT)
        self.lead.addWidget(self.tick)
        self.btn_compare = QPushButton("Compare", self)
        self.btn_compare.setObjectName("ghostButton")
        self.btn_compare.setCheckable(True)
        self.btn_compare.setAutoDefault(False)
        self.btn_compare.setAccessibleName(f"Compare {self.rel} with its saved copy")
        self.row.addWidget(self.btn_compare)


class RecoveryDialog(DialogShell):
    """Unsaved work found after ReplSlide closed without saving (D8.4)."""

    _LIST_MAX = 6 * 54 + 12

    def __init__(self, candidate_paths: Sequence[object], parent: Optional[QWidget] = None, *,
                 diff_for: Optional[Callable[[str], str]] = None) -> None:
        super().__init__("Recover unsaved work", parent=parent)
        self.setModal(True)
        self.setMinimumWidth(540)
        self._choice = "cancel"
        self._diff_for = diff_for

        card = RowCard(self)
        self.rows = [_FileRow(found, card) for found in candidate_paths]
        for row in self.rows:
            card.add_row(row)
            row.tick.toggled.connect(self._count)
            row.btn_compare.setVisible(diff_for is not None)
            row.btn_compare.clicked.connect(lambda on, r=row: self._compare(r, on))
        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("bareScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(card)
        card.setAutoFillBackground(False)  # setWidget turns it on, which squares the corners
        self.scroll.setFixedHeight(min(self._LIST_MAX, 54 * len(self.rows) + 10))
        self.scroll.setVisible(bool(self.rows))
        self.body.addWidget(self.scroll)
        self.diff_view = QPlainTextEdit(self)
        self.diff_view.setReadOnly(True)
        self.diff_view.setAccessibleName("Changes the recovered copy would make")
        self.diff_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.diff_view.setObjectName("codeSide")
        self.diff_view.setFont(chrome.monospace_font())
        self.diff_view.setMinimumHeight(170)
        self.diff_view.hide()
        self.body.addWidget(self.diff_view, 1)
        self.body.addStretch(0)

        self.btn_discard = self.add_button("Discard all", "dangerButton", name="Discard the saved copies")
        self.btn_discard.setToolTip("Delete the saved copies and keep the files as they are")
        self.btn_discard.clicked.connect(self._discard)
        self.btn_discard.setVisible(bool(self.rows))
        self.buttons.addStretch(1)
        self.btn_later = self.add_button("Decide later", "ghostButton")
        self.btn_later.clicked.connect(self.reject)
        self.btn_restore = self.add_button("Restore", "primaryButton")
        self.btn_restore.clicked.connect(lambda: self._choose("restore_all"))

        if not self.rows:
            self.set_purpose("ReplSlide did not close properly last time. Nothing unsaved was found.")
            self.btn_restore.setText("Continue")
            return
        if all(r.reason == _KEPT for r in self.rows):
            self.set_purpose("The files are newer than every saved copy, so there is nothing to restore.")
        else:
            self.set_purpose("ReplSlide closed before these were saved. The current files are backed up first.")
        self._count()

    @property
    def choice(self) -> str:
        return self._choice

    @property
    def picked(self) -> tuple[str, ...]:
        """The files to restore."""
        return tuple(r.rel for r in self.rows if r.tick.isChecked())

    def _count(self) -> None:
        n = len(self.picked)
        self.btn_restore.setText(f"Restore {n} file{'' if n == 1 else 's'}" if n else "Restore")
        self.btn_restore.setEnabled(n > 0)

    def _compare(self, row: _FileRow, on: bool) -> None:
        for other in self.rows:
            other.btn_compare.setChecked(on and other is row)
        if on and self._diff_for is not None:
            try:
                text = self._diff_for(row.rel)
            except Exception:  # a broken copy must not take the window down
                text = "The changes could not be shown for this file."
            self.diff_view.setPlainText(text)
        self.diff_view.setVisible(on)
        self.adjustSize()

    def _discard(self) -> None:
        n = len(self.rows)
        what = "the saved copy" if n == 1 else f"all {n} saved copies"
        if QMessageBox.question(self, "Discard the saved copies", f"Delete {what}? This cannot be undone.",
                                defaultButton=QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self._choose("discard")

    def _choose(self, action: str) -> None:
        self._choice = action
        self.accept()
