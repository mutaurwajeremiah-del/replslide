"""Lecture cues: the list, and the window that edits one cue."""
from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Optional

from PySide6.QtCore import QEvent, QPoint, QSize, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from domain.cues import BOTTOM_TABS, WORKBENCH_MODES, Cue, CueKind, new_cue_id
from ui import chrome
from ui.widgets.card_rows import CardRow
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.mini_filmstrip import CUE_ICONS

if TYPE_CHECKING:  # pragma: no cover
    from ui.cue_ui import CueUi

KIND_LABELS = {
    CueKind.RUN_FILE: "Run a file",
    CueKind.OPEN_FILE: "Open a file",
    CueKind.WORKBENCH_MODE: "Show code, notes or the whiteboard",
    CueKind.BOTTOM_TAB: "Show a tab of the bottom panel",
    CueKind.SPOTLIGHT: "Place the spotlight",
    CueKind.RESTORE_CHECKPOINT: "Go back to a checkpoint",
}
MODE_LABELS = {"prompt": "Offer it with a button", "auto": "Do it straight away (it can be undone)", "off": "Do nothing"}
_VIEWS = {"code": "the code", "notes": "the notes", "board": "the whiteboard", "image": "the image"}


def action_text(cue: Cue) -> str:
    """What a cue does, as a sentence: 'Open sort_demo.py at line 12'."""
    name = cue.file.replace("\\", "/").rsplit("/", 1)[-1] or "a file"
    if cue.kind is CueKind.OPEN_FILE:
        if cue.line_start and cue.line_end > cue.line_start:
            return f"Open {name} at lines {cue.line_start} to {cue.line_end}"
        return f"Open {name} at line {cue.line_start}" if cue.line_start else f"Open {name}"
    if cue.kind is CueKind.RUN_FILE:
        return f"Run {name}"
    if cue.kind is CueKind.RESTORE_CHECKPOINT:
        return f"Go back to checkpoint {cue.checkpoint_label or cue.checkpoint_id}"
    if cue.kind is CueKind.WORKBENCH_MODE:
        return f"Show {_VIEWS.get(cue.mode, cue.mode)}"
    if cue.kind is CueKind.BOTTOM_TAB:
        return f"Show the {cue.tab.title()} tab"
    return f"Spotlight on {'the slide' if cue.pane == 'stage' else 'the code side'}"


def _field(label: str, widget: QWidget, parent: QWidget) -> QWidget:
    """A label over its box; hiding it hides both."""
    host = QWidget(parent)
    col = QVBoxLayout(host)
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(6)
    lbl = QLabel(label, host)
    lbl.setObjectName("formLabel")
    lbl.setBuddy(widget)
    col.addWidget(lbl)
    col.addWidget(widget)
    if not widget.accessibleName():
        widget.setAccessibleName(label)
    return host


def _beside(*fields: QWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(12)
    for f in fields:
        row.addWidget(f, 1)
    return row


class CueEditDialog(DialogShell):
    """Add or edit one cue. A new one is filled in from what is on screen."""

    DELETED = 2  # exec() result, beside Accepted and Rejected

    def __init__(self, parent: QWidget, cue: Cue, *, slide_count: int, files: list[str],
                 checkpoints: list[tuple[str, str]]) -> None:
        super().__init__("Edit cue" if cue.id else "Add a cue", parent=parent)
        self.setMinimumWidth(420)
        self.resize(420, 300)
        self._cue = cue
        self.body.setSpacing(14)

        self.spin_slide = QSpinBox(self)
        self.spin_slide.setRange(1, max(1, slide_count, cue.slide))
        self.spin_slide.setValue(max(1, cue.slide))
        self.spin_step = QSpinBox(self)
        self.spin_step.setRange(0, 99)
        self.spin_step.setSpecialValueText("When it opens")
        self.spin_step.setValue(cue.build_step or 0)
        self.body.addLayout(_beside(_field("Slide", self.spin_slide, self), _field("After step", self.spin_step, self)))

        self.combo_kind = QComboBox(self)
        for kind, label in KIND_LABELS.items():
            self.combo_kind.addItem(label, kind)
        self.combo_kind.setCurrentIndex(list(KIND_LABELS).index(cue.kind))
        self.body.addWidget(_field("What should happen", self.combo_kind, self))

        self.combo_file = QComboBox(self)
        self.combo_file.setEditable(True)
        self.combo_file.addItems(files)
        self.combo_file.setCurrentText(cue.file)
        file_field = _field("File", self.combo_file, self)

        self.spin_line_from, self.spin_line_to = QSpinBox(self), QSpinBox(self)
        for spin, value in ((self.spin_line_from, cue.line_start), (self.spin_line_to, cue.line_end)):
            spin.setRange(0, 1_000_000)
            spin.setSpecialValueText("None")
            spin.setValue(value)
        lines = QWidget(self)
        row = _beside(_field("From line", self.spin_line_from, lines), _field("To line", self.spin_line_to, lines))
        row.setContentsMargins(0, 0, 0, 0)
        lines.setLayout(row)

        self.combo_checkpoint = QComboBox(self)
        for cid, label in checkpoints:
            self.combo_checkpoint.addItem(label, cid)
        if cue.checkpoint_id:
            idx = self.combo_checkpoint.findData(cue.checkpoint_id)
            if idx < 0:
                self.combo_checkpoint.addItem(f"{cue.checkpoint_label or cue.checkpoint_id} (missing)", cue.checkpoint_id)
                idx = self.combo_checkpoint.count() - 1
            self.combo_checkpoint.setCurrentIndex(idx)
        checkpoint_field = _field("Checkpoint", self.combo_checkpoint, self)

        self.combo_mode = QComboBox(self)
        for m in WORKBENCH_MODES:
            self.combo_mode.addItem({"board": "Whiteboard"}.get(m, m.title()), m)
        self.combo_mode.setCurrentIndex(max(0, self.combo_mode.findData(cue.mode or "code")))
        mode_field = _field("Show", self.combo_mode, self)

        self.combo_tab = QComboBox(self)
        for t in BOTTOM_TABS:
            self.combo_tab.addItem(t.title(), t)
        self.combo_tab.setCurrentIndex(max(0, self.combo_tab.findData(cue.tab or "terminal")))
        tab_field = _field("Tab", self.combo_tab, self)

        spot = QWidget(self)
        self.combo_pane = QComboBox(spot)
        self.combo_pane.addItem("The slide", "stage")
        self.combo_pane.addItem("The code side", "workbench")
        self.combo_pane.setCurrentIndex(max(0, self.combo_pane.findData(cue.pane or "stage")))
        self.spin_x, self.spin_y = QDoubleSpinBox(spot), QDoubleSpinBox(spot)
        for sp, v in ((self.spin_x, cue.x), (self.spin_y, cue.y)):
            sp.setRange(0.0, 1.0)
            sp.setSingleStep(0.05)
            sp.setDecimals(2)
            sp.setValue(v)
        self.spin_x.setToolTip("0 is the left edge, 1 is the right edge")
        self.spin_y.setToolTip("0 is the top edge, 1 is the bottom edge")
        row = _beside(_field("On", self.combo_pane, spot), _field("Across", self.spin_x, spot), _field("Down", self.spin_y, spot))
        row.setContentsMargins(0, 0, 0, 0)
        spot.setLayout(row)

        self._rows = {
            CueKind.OPEN_FILE: (file_field, lines),
            CueKind.RUN_FILE: (file_field,),
            CueKind.RESTORE_CHECKPOINT: (checkpoint_field,),
            CueKind.WORKBENCH_MODE: (mode_field,),
            CueKind.BOTTOM_TAB: (tab_field,),
            CueKind.SPOTLIGHT: (spot,),
        }
        for part in (file_field, lines, checkpoint_field, mode_field, tab_field, spot):
            self.body.addWidget(part)

        self.edit_label = QLineEdit(cue.label, self)
        self.edit_label.setPlaceholderText("Optional")
        self.body.addWidget(_field("Button text", self.edit_label, self))
        self.body.addStretch(1)

        self.btn_delete = self.add_button("Delete", "dangerButton", name="Delete this cue")
        self.btn_delete.setVisible(bool(cue.id))
        self.btn_delete.clicked.connect(lambda: self.done(self.DELETED))
        self.buttons.addStretch(1)
        self.add_button("Cancel", "ghostButton").clicked.connect(self.reject)
        self.btn_save = self.add_button("Save", "primaryButton")
        self.btn_save.clicked.connect(self.accept)

        self.combo_kind.currentIndexChanged.connect(self._sync_rows)
        self._sync_rows()

    def _sync_rows(self) -> None:
        shown = self._rows.get(self.combo_kind.currentData(), ())
        for part in {id(p): p for parts in self._rows.values() for p in parts}.values():
            part.setVisible(part in shown)
        self.fit_height()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.fit_height()  # the lettering is known now

    def result_cue(self) -> Cue:
        line_from = self.spin_line_from.value()
        line_to = max(line_from, self.spin_line_to.value())
        return replace(
            self._cue,
            id=self._cue.id or new_cue_id(),
            slide=self.spin_slide.value(),
            build_step=self.spin_step.value() or None,
            kind=self.combo_kind.currentData(),
            label=self.edit_label.text().strip(),
            file=self.combo_file.currentText().strip().replace("\\", "/"),
            line_start=line_from,
            line_end=line_to if line_from else 0,
            checkpoint_id=str(self.combo_checkpoint.currentData() or ""),
            checkpoint_label=self.combo_checkpoint.currentText().replace(" (missing)", ""),
            mode=str(self.combo_mode.currentData()),
            tab=str(self.combo_tab.currentData()),
            pane=str(self.combo_pane.currentData()),
            x=self.spin_x.value(),
            y=self.spin_y.value(),
        )


class _CueRow(CardRow):
    def __init__(self, row, parent: QWidget) -> None:
        cue = row.cue
        when = cue.position_text()
        if row.broken:
            when += f": {row.broken}"
        elif cue.label:
            when += f". The button says \u201c{cue.label}\u201d"
        super().__init__("edit" if cue.mode == "board" and cue.kind is CueKind.WORKBENCH_MODE else CUE_ICONS.get(cue.kind, "columns"),
                         action_text(cue), when, parent)
        self.row.setContentsMargins(0, 8, 0, 8)  # the list already leaves room round a row
        self.chip = chrome.chip(self, "Broken" if row.broken else "Ready", "chipError" if row.broken else "chipSuccess")
        self.row.addWidget(self.chip)
        self.btn_more = QToolButton(self)
        self.btn_more.setObjectName("floatingBarButton")
        self.btn_more.setAccessibleName(f"More for {self.lbl_title.text()}, {cue.position_text()}")
        self.btn_more.setToolTip("Edit, move or delete")
        self.btn_more.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the list's own keys reach the same menu
        chrome.bind_icon(self.btn_more, "more")
        self.row.addWidget(self.btn_more)


class CueListDialog(DialogShell):
    """Every cue of the lesson: edit, reorder and delete; choose what a cue does when its slide comes up."""

    def __init__(self, parent: QWidget, cue_ui: "CueUi") -> None:
        super().__init__("Lecture cues", "A cue is a reminder tied to a slide: it opens the file, line or view you planned for it.", parent=parent)
        self.setMinimumWidth(480)
        self.resize(620, 406)
        self._ui = cue_ui
        self.combo_mode = QComboBox(self)
        for key, label in MODE_LABELS.items():
            self.combo_mode.addItem(label, key)
        self.body.addWidget(_field("When a cue\u2019s slide comes up", self.combo_mode, self))

        self.list = QListWidget(self)
        self.list.setObjectName("cardList")
        self.list.setAccessibleName("Lecture cues")
        self.list.setSpacing(1)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        self.list.itemActivated.connect(lambda _i: self._edit())
        self.list.installEventFilter(self)
        self.body.addWidget(self.list, 1)
        self.lbl_empty = QLabel("No cues yet. Add one and it waits for its slide.", self)
        self.lbl_empty.setObjectName("shellPurpose")
        self.body.addWidget(self.lbl_empty, 1, Qt.AlignmentFlag.AlignTop)

        self.btn_add = self.add_button("Add a cue")
        self.btn_add.clicked.connect(self._add)
        self.buttons.addStretch(1)
        self.add_button("Close", "ghostButton").clicked.connect(self.reject)
        self.combo_mode.currentIndexChanged.connect(self._mode_changed)
        self.refresh()
        self.list.setCurrentRow(0)
        self.list.setFocus()

    def _service(self):
        return self._ui.service

    def refresh(self) -> None:
        self.combo_mode.blockSignals(True)
        self.combo_mode.setCurrentIndex(max(0, self.combo_mode.findData(self._service().mode.value)))
        self.combo_mode.blockSignals(False)
        rows = self._service().rows()
        self.list.clear()
        for row in rows:
            item = QListWidgetItem(self.list)
            widget = _CueRow(row, self.list)
            item.setData(Qt.ItemDataRole.UserRole, row.cue.id)
            item.setData(Qt.ItemDataRole.AccessibleTextRole,
                         f"{widget.lbl_title.text()}. {widget.lbl_line.text()}. {widget.chip.text()}")
            item.setSizeHint(QSize(0, 52))
            widget.btn_more.clicked.connect(lambda _on=False, cid=row.cue.id, b=widget.btn_more: self._open_menu(
                cid, b.mapToGlobal(QPoint(0, b.height()))))
            self.list.setItemWidget(item, widget)
        self.list.setMinimumHeight(54 * min(max(len(rows), 3), 6) + 12)  # the rest scrolls
        self.list.setVisible(bool(rows))
        self.lbl_empty.setVisible(not rows)

    def selected_id(self) -> Optional[str]:
        item = self.list.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole)) if item is not None else None

    def _select(self, cue_id: str) -> None:
        for r in range(self.list.count()):
            if self.list.item(r).data(Qt.ItemDataRole.UserRole) == cue_id:
                self.list.setCurrentRow(r)
                return

    # -- actions ---------------------------------------------------------------

    def menu_for(self, cue_id: str) -> QMenu:
        self._select(cue_id)
        menu = QMenu(self)
        menu.addAction("Edit", self._edit)
        up = menu.addAction("Move up", lambda: self._move(-1))
        down = menu.addAction("Move down", lambda: self._move(1))
        up.setEnabled(self.list.currentRow() > 0)
        down.setEnabled(self.list.currentRow() < self.list.count() - 1)
        menu.addSeparator()
        menu.addAction("Delete", self._delete)
        return menu

    def _open_menu(self, cue_id: str, at: QPoint) -> None:
        menu = self.menu_for(cue_id)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(at)

    def _context_menu(self, pos: QPoint) -> None:
        item = self.list.itemAt(pos) or self.list.currentItem()
        if item is not None:
            self._open_menu(str(item.data(Qt.ItemDataRole.UserRole)), self.list.viewport().mapToGlobal(pos))

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.list and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Delete:
                self._delete()
                return True
            if event.modifiers() & Qt.KeyboardModifier.AltModifier and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                self._move(-1 if event.key() == Qt.Key.Key_Up else 1)
                return True
        return super().eventFilter(obj, event)

    def _add(self) -> None:
        cue = self._ui.add_cue_dialog()
        self.refresh()
        if cue is not None:
            self._select(cue.id)

    def _edit(self) -> None:
        cid = self.selected_id()
        if cid:
            self._ui.edit_cue_dialog(cid)
            self.refresh()
            self._select(cid)

    def _move(self, delta: int) -> None:
        cid = self.selected_id()
        if cid and self._service().move(cid, delta):
            self.refresh()
            self._select(cid)

    def _delete(self) -> None:
        cid, row = self.selected_id(), self.list.currentRow()
        if cid and self._service().remove(cid):
            self.refresh()
            self.list.setCurrentRow(min(row, self.list.count() - 1))

    def _mode_changed(self) -> None:
        self._ui.set_mode(str(self.combo_mode.currentData()))


__all__ = ["CueEditDialog", "CueListDialog", "action_text"]
