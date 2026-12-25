"""Lecture Cue Engine UI (P1-1): cue pill, applier, Add-Cue dialog and Cue List dialog.

Logic lives in ``application/cue_service.py``; this module only turns cues into widget
actions and back. Nothing here ever calls ``activateWindow`` or takes keyboard focus,
so a Prompt-mode pill never steals focus from the presentation.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from application.cue_service import CueMode, CueViewState
from contracts.enums import WorkbenchMode
from domain.cues import (
    BOTTOM_TABS,
    SPOTLIGHT_PANES,
    WORKBENCH_MODES,
    Cue,
    CueKind,
    new_cue_id,
)
from ui import chrome

if TYPE_CHECKING:  # pragma: no cover
    from ui.main_window import MainWindow

_MODE_TO_ENUM = {
    "code": WorkbenchMode.CODE,
    "notes": WorkbenchMode.NOTES,
    "board": WorkbenchMode.BOARD,
    "image": WorkbenchMode.IMAGE,
}
_ENUM_TO_MODE = {v: k for k, v in _MODE_TO_ENUM.items()}
_TAB_NAMES = {0: "terminal", 1: "output", 2: "problems", 3: "benchmark"}
_KIND_LABELS = {
    CueKind.OPEN_FILE: "Open file at lines",
    CueKind.RESTORE_CHECKPOINT: "Restore checkpoint",
    CueKind.WORKBENCH_MODE: "Switch Lab mode",
    CueKind.BOTTOM_TAB: "Show Bottom Panel tab",
    CueKind.SPOTLIGHT: "Place Spotlight",
    CueKind.RUN_FILE: "Run file",
}
_MODE_LABELS = {"prompt": "Prompt (offer a pill)", "auto": "Auto-Sync (apply, with Undo)", "off": "Off"}


# =========================================================================== applier

@dataclass
class _Snapshot:
    active: Optional[str] = None
    caret_line: int = 1
    mode: Optional[WorkbenchMode] = None
    bottom_tab: int = 0
    bottom_collapsed: bool = False
    buffers: dict[str, str] = field(default_factory=dict)
    spotlights: dict[str, tuple[bool, bool, Optional[tuple[float, float]]]] = field(default_factory=dict)


class MainWindowCueApplier:
    """Applies cues to the live window; snapshot/restore back Auto-Sync Undo."""

    def __init__(self, window: "MainWindow") -> None:
        self._w = window

    # -- overlays -------------------------------------------------------------

    def _overlay(self, pane: str):
        w = self._w
        if pane == "workbench":
            return w.workbench.active_overlay()
        if w.stage_mode_window.isVisible():
            return w.stage_mode_window.overlay
        if w.external_stage_overlay._target_hwnd > 0:
            return w.external_stage_overlay.overlay
        return w.stage.stage_overlay

    # -- CueApplier -----------------------------------------------------------

    def apply_cue(self, cue: Cue) -> None:
        w = self._w
        focus_before = QApplication.focusWidget()
        try:
            if cue.kind is CueKind.OPEN_FILE:
                w.controller.open_file(cue.file, activate=True)
                w.workbench.set_mode(WorkbenchMode.CODE)
                ed = w.workbench.editor
                if cue.line_start:
                    ed.goto_line(cue.line_start)
                    self._select_lines(cue.line_start, max(cue.line_start, cue.line_end))
            elif cue.kind is CueKind.RUN_FILE:
                w.controller.open_file(cue.file, activate=True)
                w.workbench.set_mode(WorkbenchMode.CODE)
                w.execute_command("run.run")
            elif cue.kind is CueKind.RESTORE_CHECKPOINT:
                w._restore_checkpoint(cue.checkpoint_id)
            elif cue.kind is CueKind.WORKBENCH_MODE:
                w.workbench.set_mode(_MODE_TO_ENUM[cue.mode])
            elif cue.kind is CueKind.BOTTOM_TAB:
                w.bottom_panel.select_tab(cue.tab)
            elif cue.kind is CueKind.SPOTLIGHT:
                self._place_spotlight(cue)
        finally:
            # Applying a cue must never move keyboard focus away from where it was.
            if focus_before is not None and QApplication.focusWidget() is not focus_before:
                focus_before.setFocus(Qt.FocusReason.OtherFocusReason)

    def _select_lines(self, first: int, last: int) -> None:
        ed = self._w.workbench.editor
        doc = ed.document()
        b1 = doc.findBlockByNumber(max(0, first - 1))
        b2 = doc.findBlockByNumber(max(0, min(doc.blockCount(), last) - 1))
        if not b1.isValid() or not b2.isValid():
            return
        cur = ed.textCursor()
        cur.setPosition(b1.position())
        cur.setPosition(b2.position() + max(0, b2.length() - 1), cur.MoveMode.KeepAnchor)
        ed.setTextCursor(cur)
        ed.centerCursor()

    def _place_spotlight(self, cue: Cue) -> None:
        ov = self._overlay(cue.pane)
        if ov.spotlight_machine.active:
            ov.set_spotlight_active(False)
        point = (cue.x * max(1, ov.width()), cue.y * max(1, ov.height()))
        ov.set_spotlight_active(True, initial_point=point, pointer_inside=True)
        if cue.radius_pct:
            cur = ov.spotlight_machine.config.radius_pct
            ov.adjust_spotlight_radius(cue.radius_pct - cur)
        if not ov.spotlight_view_state().pinned:
            ov.toggle_spotlight_pin()

    def snapshot(self) -> _Snapshot:
        w = self._w
        ctrl = w.controller
        snap = _Snapshot(
            active=ctrl.tabs.active,
            caret_line=w.workbench.editor.textCursor().blockNumber() + 1,
            mode=w.workbench.mode,
            bottom_tab=w.bottom_panel.tabs.currentIndex(),
            bottom_collapsed=w.bottom_panel.is_collapsed,
        )
        for path in ctrl.tabs.order:
            try:
                snap.buffers[path] = ctrl.buffer_text(path)
            except Exception:
                continue
        for pane in SPOTLIGHT_PANES:
            ov = self._overlay(pane)
            st = ov.spotlight_view_state()
            snap.spotlights[pane] = (bool(st.active), bool(st.pinned), ov.spotlight_machine.centre)
        return snap

    def restore(self, snap: Any) -> None:
        if not isinstance(snap, _Snapshot):
            return
        w = self._w
        ctrl = w.controller
        for path, text in snap.buffers.items():
            try:
                if path in ctrl.tabs.order and ctrl.buffer_text(path) != text:
                    ctrl.replace_buffer_text(path, text)  # bumps the epoch so the editor reloads
            except Exception:
                continue
        if snap.active and snap.active in ctrl.tabs.order:
            ctrl.open_file(snap.active, activate=True)
            w.workbench.editor.goto_line(max(1, snap.caret_line))
        if snap.mode is not None:
            w.workbench.set_mode(snap.mode)
        w.bottom_panel.select_tab(_TAB_NAMES.get(snap.bottom_tab, "terminal"))
        if snap.bottom_collapsed:
            w.bottom_panel.set_collapsed(True)
        for pane, (active, pinned, centre) in snap.spotlights.items():
            ov = self._overlay(pane)
            if not active:
                if ov.spotlight_machine.active:
                    ov.set_spotlight_active(False)
                continue
            # Put the lecturer's own Spotlight back where it was, pinned or not.
            if ov.spotlight_machine.active:
                ov.set_spotlight_active(False)
            point = (float(centre[0]), float(centre[1])) if centre else None
            ov.set_spotlight_active(True, initial_point=point, pointer_inside=point is not None)
            if bool(ov.spotlight_view_state().pinned) != bool(pinned):
                ov.toggle_spotlight_pin()


# =========================================================================== pill

class CuePill(QFrame):
    """Small non-focus pill: "Slide 4 cue: open main.c:9 ⏎". Reuses the toast styling."""

    def __init__(self, parent: QWidget, icons_tool_button) -> None:
        super().__init__(parent)
        self.setObjectName("toast")
        self.setAccessibleName("Lecture cue")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 6, 6)
        row.setSpacing(8)
        self.lbl = QLabel("", self)
        row.addWidget(self.lbl, 1)
        self.btn_apply = QPushButton("Apply ⏎", self)
        self.btn_apply.setObjectName("primaryButton")
        self.btn_apply.setToolTip("Apply this cue (Enter on the Stage, Alt+Enter anywhere)")
        self.btn_apply.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        row.addWidget(self.btn_apply)
        self.btn_dismiss = icons_tool_button(self, icon="x", tip="Dismiss (Esc)", size=14)
        self.btn_dismiss.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        row.addWidget(self.btn_dismiss)
        self.hide()

    def show_text(self, text: str, *, applicable: bool) -> None:
        self.lbl.setText(text)
        self.btn_apply.setVisible(applicable)
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()

    def reposition(self) -> None:
        host = self.parentWidget()
        if host is None:
            return
        self.adjustSize()
        w = min(self.width(), max(160, host.width() - 24))
        self.resize(w, self.height())
        self.move(max(12, (host.width() - w) // 2), max(12, host.height() - self.height() - 64))


# =========================================================================== dialogs

class CueEditDialog(QDialog):
    """Add / edit one cue. Prefilled from the current workspace state."""

    def __init__(
        self,
        parent: QWidget,
        cue: Cue,
        *,
        slide_count: int,
        files: list[str],
        checkpoints: list[tuple[str, str]],
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Cue" if not cue.id else "Edit Cue")
        self._cue = cue
        lay = QVBoxLayout(self)
        form = QFormLayout()
        lay.addLayout(form)

        self.spin_slide = QSpinBox(self)
        self.spin_slide.setRange(1, max(1, slide_count, cue.slide))
        self.spin_slide.setValue(max(1, cue.slide))
        form.addRow("Slide", self.spin_slide)
        self.spin_step = QSpinBox(self)
        self.spin_step.setRange(0, 99)
        self.spin_step.setSpecialValueText("On arrival")
        self.spin_step.setValue(cue.build_step or 0)
        form.addRow("Build step", self.spin_step)

        self.combo_kind = QComboBox(self)
        for kind, label in _KIND_LABELS.items():
            self.combo_kind.addItem(label, kind)
        self.combo_kind.setCurrentIndex(list(_KIND_LABELS).index(cue.kind))
        form.addRow("Action", self.combo_kind)

        self.combo_file = QComboBox(self)
        self.combo_file.setEditable(True)
        self.combo_file.addItems(files)
        self.combo_file.setCurrentText(cue.file)
        form.addRow("File", self.combo_file)
        lines = QWidget(self)
        ll = QHBoxLayout(lines)
        ll.setContentsMargins(0, 0, 0, 0)
        self.spin_line_from = QSpinBox(lines)
        self.spin_line_from.setRange(0, 1_000_000)
        self.spin_line_from.setSpecialValueText("—")
        self.spin_line_from.setValue(cue.line_start)
        self.spin_line_to = QSpinBox(lines)
        self.spin_line_to.setRange(0, 1_000_000)
        self.spin_line_to.setSpecialValueText("—")
        self.spin_line_to.setValue(cue.line_end)
        ll.addWidget(self.spin_line_from)
        ll.addWidget(QLabel("to", lines))
        ll.addWidget(self.spin_line_to)
        form.addRow("Lines", lines)
        self._row_lines = lines

        self.combo_checkpoint = QComboBox(self)
        for cid, label in checkpoints:
            self.combo_checkpoint.addItem(label, cid)
        if cue.checkpoint_id:
            idx = self.combo_checkpoint.findData(cue.checkpoint_id)
            if idx < 0:
                self.combo_checkpoint.addItem(f"{cue.checkpoint_label or cue.checkpoint_id} (missing)", cue.checkpoint_id)
                idx = self.combo_checkpoint.count() - 1
            self.combo_checkpoint.setCurrentIndex(idx)
        form.addRow("Checkpoint", self.combo_checkpoint)

        self.combo_mode = QComboBox(self)
        for m in WORKBENCH_MODES:
            self.combo_mode.addItem({"board": "Whiteboard"}.get(m, m.title()), m)
        self.combo_mode.setCurrentIndex(max(0, self.combo_mode.findData(cue.mode or "code")))
        form.addRow("Mode", self.combo_mode)

        self.combo_tab = QComboBox(self)
        for t in BOTTOM_TABS:
            self.combo_tab.addItem(t.title(), t)
        self.combo_tab.setCurrentIndex(max(0, self.combo_tab.findData(cue.tab or "terminal")))
        form.addRow("Tab", self.combo_tab)

        spot = QWidget(self)
        sl = QHBoxLayout(spot)
        sl.setContentsMargins(0, 0, 0, 0)
        self.combo_pane = QComboBox(spot)
        self.combo_pane.addItem("Stage", "stage")
        self.combo_pane.addItem("Lab", "workbench")
        self.combo_pane.setCurrentIndex(max(0, self.combo_pane.findData(cue.pane or "stage")))
        self.spin_x = QDoubleSpinBox(spot)
        self.spin_y = QDoubleSpinBox(spot)
        for sp, v in ((self.spin_x, cue.x), (self.spin_y, cue.y)):
            sp.setRange(0.0, 1.0)
            sp.setSingleStep(0.05)
            sp.setDecimals(2)
            sp.setValue(v)
        sl.addWidget(self.combo_pane)
        sl.addWidget(QLabel("x", spot))
        sl.addWidget(self.spin_x)
        sl.addWidget(QLabel("y", spot))
        sl.addWidget(self.spin_y)
        form.addRow("Spotlight", spot)
        self._row_spot = spot

        self.edit_label = QLineEdit(cue.label, self)
        self.edit_label.setPlaceholderText("Optional text for the pill")
        form.addRow("Label", self.edit_label)

        self._rows = {
            CueKind.OPEN_FILE: (self.combo_file, self._row_lines),
            CueKind.RUN_FILE: (self.combo_file,),
            CueKind.RESTORE_CHECKPOINT: (self.combo_checkpoint,),
            CueKind.WORKBENCH_MODE: (self.combo_mode,),
            CueKind.BOTTOM_TAB: (self.combo_tab,),
            CueKind.SPOTLIGHT: (self._row_spot,),
        }
        self._form = form
        self.combo_kind.currentIndexChanged.connect(self._sync_rows)
        self._sync_rows()

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        ok = btns.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText("Save Cue")
        ok.setObjectName("primaryButton")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _sync_rows(self) -> None:
        kind = self.combo_kind.currentData()
        shown = set(id(w) for w in self._rows.get(kind, ()))
        for widgets in self._rows.values():
            for wdg in widgets:
                self._form.setRowVisible(wdg, id(wdg) in shown)

    def result_cue(self) -> Cue:
        kind = self.combo_kind.currentData()
        line_from = self.spin_line_from.value()
        line_to = max(line_from, self.spin_line_to.value())
        cid = self.combo_checkpoint.currentData() or ""
        return replace(
            self._cue,
            id=self._cue.id or new_cue_id(),
            slide=self.spin_slide.value(),
            build_step=self.spin_step.value() or None,
            kind=kind,
            label=self.edit_label.text().strip(),
            file=self.combo_file.currentText().strip().replace("\\", "/"),
            line_start=line_from,
            line_end=line_to if line_from else 0,
            checkpoint_id=str(cid),
            checkpoint_label=self.combo_checkpoint.currentText().replace(" (missing)", ""),
            mode=str(self.combo_mode.currentData()),
            tab=str(self.combo_tab.currentData()),
            pane=str(self.combo_pane.currentData()),
            x=self.spin_x.value(),
            y=self.spin_y.value(),
        )


class CueListDialog(QDialog):
    """Edit, reorder and delete cues; choose Prompt / Auto-Sync / Off."""

    def __init__(self, parent: QWidget, cue_ui: "CueUi") -> None:
        super().__init__(parent)
        self.setWindowTitle("Lecture Cues")
        self.resize(640, 380)
        self._ui = cue_ui
        lay = QVBoxLayout(self)
        about = QLabel("A cue is a reminder tied to a slide: it opens the file, line or view you planned for it.", self)
        about.setObjectName("captionLabel")
        about.setWordWrap(True)
        lay.addWidget(about)
        top = QHBoxLayout()
        top.addWidget(QLabel("When a cue's slide comes up:", self))
        self.combo_mode = QComboBox(self)
        for key, label in _MODE_LABELS.items():
            self.combo_mode.addItem(label, key)
        top.addWidget(self.combo_mode)
        top.addStretch(1)
        lay.addLayout(top)

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["Position", "Action", "Status"])
        chrome.narrow_columns(self.table)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.doubleClicked.connect(lambda _i: self._edit())
        lay.addWidget(self.table, 1)

        row = QHBoxLayout()
        self.btn_add = QPushButton("Add…", self)
        self.btn_add.setObjectName("primaryButton")
        self.btn_edit = QPushButton("Edit…", self)
        self.btn_up = QPushButton("Move Up", self)
        self.btn_down = QPushButton("Move Down", self)
        self.btn_delete = QPushButton("Delete", self)
        for b in (self.btn_add, self.btn_edit, self.btn_up, self.btn_down, self.btn_delete):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

        self.btn_add.clicked.connect(lambda: (self._ui.add_cue_dialog(), self.refresh()))
        self.btn_edit.clicked.connect(self._edit)
        self.btn_up.clicked.connect(lambda: self._move(-1))
        self.btn_down.clicked.connect(lambda: self._move(1))
        self.btn_delete.clicked.connect(self._delete)
        self.combo_mode.currentIndexChanged.connect(self._mode_changed)
        self.refresh()

    def _service(self):
        return self._ui.service

    def refresh(self) -> None:
        svc = self._service()
        mode = svc.mode.value
        self.combo_mode.blockSignals(True)
        self.combo_mode.setCurrentIndex(max(0, self.combo_mode.findData(mode)))
        self.combo_mode.blockSignals(False)
        rows = svc.rows()
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            pos = QTableWidgetItem(row.cue.position_text())
            pos.setData(Qt.ItemDataRole.UserRole, row.cue.id)
            self.table.setItem(r, 0, pos)
            self.table.setItem(r, 1, QTableWidgetItem(row.cue.describe()))
            self.table.setItem(r, 2, QTableWidgetItem(f"Broken: {row.broken}" if row.broken else "OK"))
        has = bool(rows)
        for b in (self.btn_edit, self.btn_up, self.btn_down, self.btn_delete):
            b.setEnabled(has)

    def selected_id(self) -> Optional[str]:
        row = self.table.currentRow()
        item = self.table.item(row, 0) if row >= 0 else None
        val = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        return str(val) if val else None

    def _select(self, cue_id: str) -> None:
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) == cue_id:
                self.table.selectRow(r)
                return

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
        cid = self.selected_id()
        if cid and self._service().remove(cid):
            self.refresh()

    def _mode_changed(self) -> None:
        self._ui.set_mode(str(self.combo_mode.currentData()))


# =========================================================================== controller

class CueUi:
    """Owns the pill, routes ``cue.*`` commands and wires the applier to the service."""

    COMMANDS = ("cue.add_for_slide", "cue.add_here", "cue.apply", "cue.dismiss", "cue.undo", "cue.list")

    def __init__(self, window: "MainWindow", tool_button_factory) -> None:
        self._w = window
        self.service = window.controller.cues
        self.applier = MainWindowCueApplier(window)
        self.service.set_applier(self.applier)
        self.pill = CuePill(window.stage, tool_button_factory)
        self.pill.btn_apply.clicked.connect(lambda: self.execute("cue.apply"))
        self.pill.btn_dismiss.clicked.connect(lambda: self.execute("cue.dismiss"))
        window.controller.bus.subscribe(CueViewState, self._on_state)
        window.stage.filmstrip.cue_clicked.connect(self._apply_from_strip)
        window.stage.filmstrip.set_cues(self.service.rows())
        self._dialog_factory = CueEditDialog  # swapped in tests
        for host in (window.stage, window.stage_mode_window):
            host.installEventFilter(self._resize_watcher())

    def _resize_watcher(self):
        from PySide6.QtCore import QEvent, QObject

        pill, stage_window, rehost = self.pill, self._w.stage_mode_window, self._rehost

        class _Watcher(QObject):
            def eventFilter(self, obj, event):  # noqa: N802 - Qt naming
                if event.type() == QEvent.Type.Resize and pill.parentWidget() is obj and pill.isVisible():
                    pill.reposition()
                elif obj is stage_window and event.type() in (QEvent.Type.Show, QEvent.Type.Hide):
                    QTimer.singleShot(0, pill, rehost)  # once the window is where it belongs
                return False

        if not hasattr(self, "_watcher"):
            self._watcher = _Watcher(self.pill)
        return self._watcher

    @property
    def pending(self) -> bool:
        return self.service.pending is not None

    # -- state -------------------------------------------------------------

    def _host(self) -> QWidget:
        """Presenter side: the main window's Stage, unless Stage Mode is on this same screen."""
        w = self._w
        smw = w.stage_mode_window
        if smw.isVisible() and smw.screen() is w.screen():
            return smw
        return w.stage

    def _rehost(self) -> None:
        """With one screen, F11 covers the main window: a waiting cue goes with the slide."""
        if self.pending:
            self._show_offer(self.service.pending)

    def _on_state(self, st: CueViewState) -> None:
        self._w.stage.filmstrip.set_cues(st.rows)
        if st.offer is None:
            self.pill.hide()
            return
        self._show_offer(st.offer)

    def _show_offer(self, offer) -> None:
        host = self._host()
        if self.pill.parentWidget() is not host:
            self.pill.setParent(host)
        self.pill.show_text(offer.text, applicable=bool(offer.cues))

    # -- commands ----------------------------------------------------------

    def execute(self, cmd_id: str) -> bool:
        # A menu press or shortcut always answers: with no cue waiting (or nothing to undo)
        # the teacher is told so instead of the press seeming to do nothing.
        if cmd_id == "cue.apply":
            if self.service.pending is None:
                self._w.toast.show_toast("No cue is waiting. Cues appear when you reach a slide that has one.")
            else:
                QTimer.singleShot(0, self._apply_and_toast)
        elif cmd_id == "cue.dismiss":
            if not self.service.dismiss_pending():
                self._w.toast.show_toast("No cue is waiting.")
        elif cmd_id == "cue.undo":
            if self.service.undo_last():
                self._w.toast.show_toast("Cue undone.")
            else:
                self._w.toast.show_toast("No cue to undo.")
        elif cmd_id == "cue.add_for_slide":
            self.add_cue_dialog()
        elif cmd_id == "cue.add_here":
            self.add_cue_dialog(prefer=CueKind.OPEN_FILE)
        elif cmd_id == "cue.list":
            CueListDialog(self._w, self).exec()
        else:
            return False
        return True

    def _apply_from_strip(self, cue_id: str) -> None:
        row = next((r for r in self.service.rows() if r.cue.id == cue_id), None)
        if row is not None and row.broken:
            self._w.toast.show_toast(f"This cue does not work: {row.broken}")
            return
        self._toast_applied(self.service.apply_one(cue_id))

    def _apply_and_toast(self) -> None:
        self._toast_applied(self.service.apply_pending())

    def _toast_applied(self, applied: bool) -> None:
        if applied:
            self._w.toast.show_toast(
                f"Cue applied: {self.service.view_state().last_applied}",
                undo_callback=lambda: self.execute("cue.undo"),
            )

    def set_mode(self, mode: str) -> None:
        self._w.controller.settings.set("cues.mode", CueMode.parse(mode).value)

    # -- authoring ---------------------------------------------------------

    def capture(self, prefer: Optional[CueKind] = None) -> Cue:
        """A new cue prefilled from what is on screen now."""
        w = self._w
        ctrl = w.controller
        st = ctrl.presentation.view_state()
        slide = max(1, st.slide_index or 1)
        step = st.step_index or None
        active = ctrl.tabs.active or ""
        cur = w.workbench.editor.textCursor()
        doc = w.workbench.editor.document()
        line_from = doc.findBlock(cur.selectionStart()).blockNumber() + 1
        line_to = doc.findBlock(max(cur.selectionStart(), cur.selectionEnd() - (1 if cur.hasSelection() else 0))).blockNumber() + 1
        mode = _ENUM_TO_MODE.get(w.workbench.mode, "code")
        tab = _TAB_NAMES.get(w.bottom_panel.tabs.currentIndex(), "terminal")
        spot_pane, sx, sy = "stage", 0.5, 0.5
        for pane in ("stage", "workbench"):
            ov = self.applier._overlay(pane)
            centre = ov.spotlight_machine.centre if ov.spotlight_machine.active else None
            if centre is not None and ov.width() > 0 and ov.height() > 0:
                spot_pane, sx, sy = pane, centre[0] / ov.width(), centre[1] / ov.height()
                break
        if prefer is not None:
            kind = prefer
        elif active and mode == "code":
            kind = CueKind.OPEN_FILE
        else:
            kind = CueKind.WORKBENCH_MODE
        return Cue(
            id="",
            slide=slide,
            build_step=step,
            kind=kind,
            file=active,
            line_start=line_from if active else 0,
            line_end=line_to if active else 0,
            mode=mode,
            tab=tab,
            pane=spot_pane,
            x=min(1.0, max(0.0, sx)),
            y=min(1.0, max(0.0, sy)),
        )

    def _dialog(self, cue: Cue):
        ctrl = self._w.controller
        files = sorted({imp.path for imp in ctrl.runnable_project_files()} | set(ctrl.tabs.order))
        checkpoints = [(e.id, e.label) for e in ctrl.list_checkpoints()]
        return self._dialog_factory(
            self._w,
            cue,
            slide_count=ctrl.presentation.view_state().slide_count,
            files=files,
            checkpoints=checkpoints,
        )

    def add_cue_dialog(self, prefer: Optional[CueKind] = None) -> Optional[Cue]:
        dlg = self._dialog(self.capture(prefer))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        cue = self.service.add(dlg.result_cue())
        self._w.toast.show_toast(f"Cue added for {cue.position_text()}: {cue.describe()}")
        return cue

    def edit_cue_dialog(self, cue_id: str) -> Optional[Cue]:
        cue = next((c for c in self.service.cues if c.id == cue_id), None)
        if cue is None:
            return None
        dlg = self._dialog(cue)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        updated = dlg.result_cue()
        self.service.update(updated)
        return updated
