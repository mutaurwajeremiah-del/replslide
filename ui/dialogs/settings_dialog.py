from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from application.keyboard_router import audit_shortcuts, effective_bindings, parse_chord
from contracts.commands import COMMAND_TABLE
from contracts.errors import ValidationError
from contracts.settings_schema import SETTINGS_TABLE, SettingSpec
from core.settings import SettingsStore
from ui import chrome


def _format_readonly_setting_value(val: object) -> str:
    """Format non-editable setting values cleanly (e.g. empty tuple -> 'None')."""
    if val is None:
        return "None"
    if isinstance(val, (tuple, list, set)):
        items = [str(item) for item in val if str(item).strip()]
        return ", ".join(items) if items else "None"
    text = str(val).strip()
    return text or "None"


# Settings that exist for compatibility but have no effect yet are not offered in the UI.
_HIDDEN_KEYS = frozenset(
    {
        "extensions.disabled_ids",
        "general.language",
        "appearance.ui_scale",
        "editor.default_encoding",
        "editor.line_ending",
        "annotation.palette",
        "annotation.pen_pressure",
        "view.custom_workspace_profiles",
        "view.active_workspace_profile",
        "keyboard.scopes",
        "presenter.splitter_state",  # v2x-claude: remembered layout, not a preference
    }
)

class SettingsDialog(QDialog):
    """Searchable 9-category Settings dialog with live shortcut auditing (D8.2)."""

    action_triggered = Signal(str)

    def __init__(
        self,
        store: SettingsStore,
        *,
        on_changed: Callable[[str], None] = lambda _k: None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setModal(True)
        self.resize(780, 540)
        self._store = store
        self._on_changed = on_changed
        self._row_widgets: list[tuple[str, str, QWidget]] = []
        # P2-18: per-setting reset buttons and refreshable controls.
        self._controls: dict[str, tuple[SettingSpec, QWidget]] = {}
        self._reset_buttons: dict[str, QToolButton] = {}
        self._category_reset_buttons: dict[str, QPushButton] = {}
        self._placed = False
        # Injectable for tests: confirmation and key capture.
        self.confirm: Callable[[str, str], bool] = self._confirm_box
        self.capture_chord: Callable[[str, str], Optional[str]] = self._capture_chord_dialog
        self.ask_replace: Callable[[str, str, str], bool] = self._ask_replace_box

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Search Filter
        search_row = QHBoxLayout()
        self.search_input = QLineEdit(self)
        self.search_input.setPlaceholderText("Filter settings by name or key…")
        self.search_input.setAccessibleName("Filter settings")
        self.search_input.setMinimumHeight(36)
        self.search_input.textChanged.connect(self._apply_search_filter)
        search_row.addWidget(self.search_input, 1)
        root.addLayout(search_row)

        split = QSplitter(Qt.Orientation.Horizontal, self)
        self.cat_list = QListWidget(split)
        self.cat_list.setAccessibleName("Settings categories")
        self.cat_list.setFixedWidth(196)

        self.pages = QStackedWidget(split)
        categories = list(dict.fromkeys(spec.category for spec in SETTINGS_TABLE))
        for cat in categories:
            self.cat_list.addItem(cat)
            if cat == "Keyboard":
                self.pages.addWidget(self._build_keyboard_page())
            else:
                self.pages.addWidget(self._build_category_page(cat))

        self.cat_list.currentRowChanged.connect(self.pages.setCurrentIndex)
        if categories:
            self.cat_list.setCurrentRow(0)
        self._categories = categories
        self._sync_reset_buttons()

        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        root.addWidget(split, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.accept)
        btns.accepted.connect(self.accept)
        root.addWidget(btns)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        from ui import chrome
        from ui.studio_art import apply_windows_titlebar_theme, is_dark_colors
        from ui.widgets.shared_chrome import clamp_dialog_to_screen

        if not self._placed:
            self._placed = True
            owner = self.parentWidget()
            clamp_dialog_to_screen(self, owner.window() if owner is not None else None, preferred_height=540)
        apply_windows_titlebar_theme(self, is_dark_colors(chrome.current_colors()))

    def show_category(self, category: str) -> bool:
        """Open on one category (the ribbon's annotation Settings opens on "Annotation")."""
        if category in self._categories:
            self.cat_list.setCurrentRow(self._categories.index(category))
            return True
        return False

    def _build_category_page(self, category: str) -> QWidget:
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget(scroll)
        form = QFormLayout(content)
        form.setSpacing(10)

        for spec in SETTINGS_TABLE:
            if spec.category != category or spec.key in _HIDDEN_KEYS:
                continue
            ctrl = self._make_control(spec, content)
            row_wrap = QWidget(content)
            rl = QHBoxLayout(row_wrap)
            rl.setContentsMargins(0, 0, 0, 0)
            scope_badge = "[Project]" if spec.scope.value == "project" else ""
            lbl = QLabel(f"{spec.label} {scope_badge}".strip(), row_wrap)
            rl.addWidget(lbl, 1)
            rl.addWidget(ctrl)
            if spec.kind != "action":
                self._controls[spec.key] = (spec, ctrl)
                btn = QToolButton(row_wrap)
                btn.setObjectName("iconButton")
                btn.setToolTip(f"Reset '{spec.label}' to its default")
                btn.setAccessibleName(f"Reset {spec.label}")
                chrome.bind_icon(btn, "undo", role="muted", size=14)
                btn.clicked.connect(lambda _c=False, k=spec.key: self.reset_setting(k))
                rl.addWidget(btn)
                self._reset_buttons[spec.key] = btn
            form.addRow(row_wrap)
            self._row_widgets.append((category, f"{spec.label} {spec.key}".lower(), row_wrap))

        cat_btn = QPushButton(f"Reset {category} Settings…", content)
        cat_btn.setObjectName("ghostButton")
        cat_btn.clicked.connect(lambda _c=False, c=category: self.reset_category(c))
        form.addRow(cat_btn)
        self._category_reset_buttons[category] = cat_btn

        scroll.setWidget(content)
        return scroll

    def sync_from_store(self) -> None:
        """Refresh controls and shortcuts table when reusing a cached dialog."""
        if self.search_input.text():
            self.search_input.clear()
        for key, (spec, ctrl) in self._controls.items():
            self._set_control_value(spec, ctrl, self._store.get(key))
        self._sync_reset_buttons()
        if hasattr(self, "kb_table"):
            self._refresh_keyboard_table()

    # -- P2-18: resets ---------------------------------------------------------

    def _is_default(self, spec: SettingSpec) -> bool:
        return self._store.get(spec.key) == spec.default

    def _sync_reset_buttons(self) -> None:
        for key, btn in self._reset_buttons.items():
            spec, _ctrl = self._controls[key]
            btn.setEnabled(not self._is_default(spec))

    def _set_control_value(self, spec: SettingSpec, ctrl: QWidget, val: object) -> None:
        ctrl.blockSignals(True)
        try:
            if isinstance(ctrl, QCheckBox):
                ctrl.setChecked(bool(val))
            elif isinstance(ctrl, QDoubleSpinBox):
                ctrl.setValue(0.0 if val is None else float(val))
            elif isinstance(ctrl, QSpinBox):
                ctrl.setValue(int(val) if isinstance(val, int) else int(spec.default or 0))
            elif isinstance(ctrl, QComboBox):
                idx = ctrl.findData(val)
                if idx >= 0:
                    ctrl.setCurrentIndex(idx)
            elif isinstance(ctrl, QLineEdit):
                ctrl.setText(str(val or ""))
            elif isinstance(ctrl, QLabel):
                formatted = _format_readonly_setting_value(val)
                ctrl.setText(formatted)
                ctrl.setToolTip("" if formatted == "None" else formatted)
        finally:
            ctrl.blockSignals(False)

    def reset_setting(self, key: str) -> None:
        """Reset one setting to its default (no confirmation: it's one click to redo)."""
        try:
            self._store.reset(key)
        except ValidationError as exc:  # e.g. a project setting on a read-only project
            QMessageBox.warning(self, "Setting Not Reset", exc.info.safe_message)
            return
        entry = self._controls.get(key)
        if entry is not None:
            self._set_control_value(entry[0], entry[1], self._store.get(key))
        self._on_changed(key)
        self._sync_reset_buttons()

    def reset_category(self, category: str) -> bool:
        keys = [k for k, (spec, _c) in self._controls.items() if spec.category == category]
        changed = [k for k in keys if not self._is_default(self._controls[k][0])]
        if not changed:
            return False
        if not self.confirm(f"Reset {category} settings?", f"{len(changed)} {category} setting(s) go back to their defaults."):
            return False
        for k in changed:
            self.reset_setting(k)
        return True

    def reset_all(self) -> bool:
        if not self.confirm(
            "Reset all settings?",
            "Every app setting and keyboard shortcut goes back to its default. Project settings are kept. This can't be undone.",
        ):
            return False
        self._store.reset_all()
        for key, (spec, ctrl) in self._controls.items():
            self._set_control_value(spec, ctrl, self._store.get(key))
        self._on_changed("*")
        self._sync_reset_buttons()
        if hasattr(self, "kb_table"):
            self._refresh_keyboard_table()
        return True

    def _confirm_box(self, title: str, text: str) -> bool:
        return (
            QMessageBox.question(self, title, text, QMessageBox.StandardButton.Reset | QMessageBox.StandardButton.Cancel,
                                 QMessageBox.StandardButton.Cancel)
            == QMessageBox.StandardButton.Reset
        )

    def _ask_replace_box(self, chord: str, other_label: str, new_label: str) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("Shortcut already in use")
        box.setText(f"{chord} is already used by '{other_label}'.")
        box.setInformativeText(f"Replace it, so {chord} runs '{new_label}' and '{other_label}' has no shortcut?")
        replace_btn = box.addButton("Replace", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is replace_btn

    def _capture_chord_dialog(self, label: str, current: str) -> Optional[str]:
        dlg = KeyCaptureDialog(label, current, self)
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
            return dlg.chord
        finally:
            dlg.deleteLater()

    def _make_control(self, spec: SettingSpec, parent: QWidget) -> QWidget:
        val = self._store.get(spec.key)
        if spec.kind == "bool":
            chk = QCheckBox(parent)
            chk.setChecked(bool(val))
            chk.setAccessibleName(spec.label)
            chk.toggled.connect(lambda v, k=spec.key: self._apply_val(k, bool(v)))
            return chk

        if spec.kind == "int":
            sp = QSpinBox(parent)
            sp.setRange(int(spec.minimum or 0), int(spec.maximum or 999999))
            sp.setValue(int(val) if isinstance(val, int) else int(spec.default or 0))
            sp.setAccessibleName(spec.label)
            sp.valueChanged.connect(lambda v, k=spec.key: self._apply_val(k, int(v)))
            return sp

        if spec.kind == "float":
            dsp = QDoubleSpinBox(parent)
            # Two decimals where the default needs them (0.25 MB), else one.
            fine = isinstance(spec.default, float) and round(spec.default, 1) != spec.default
            dsp.setDecimals(2 if fine else 1)
            if fine:
                dsp.setSingleStep(0.05)
            dsp.setRange(float(spec.minimum or 0.0), float(spec.maximum or 9999.0))
            if spec.default is None:
                # Nullable (default "Disabled"): keep 0 = Disabled reachable even when a
                # value is set now, so Reset can show "Disabled" instead of the minimum.
                dsp.setRange(0.0, float(spec.maximum or 9999.0))
                dsp.setSpecialValueText("Disabled")
                dsp.setValue(0.0 if val is None else float(val))
                dsp.valueChanged.connect(
                    lambda v, k=spec.key: self._apply_val(k, None if v <= 0.0 else float(v))
                )
            else:
                dsp.setValue(float(val if val is not None else (spec.default or 0.0)))
                dsp.valueChanged.connect(lambda v, k=spec.key: self._apply_val(k, float(v)))
            dsp.setAccessibleName(spec.label)
            return dsp

        if spec.kind == "enum" and spec.choices:
            cb = QComboBox(parent)
            cb.setAccessibleName(spec.label)
            for ch in spec.choices:
                cb.addItem(str(ch), ch)
            idx = cb.findData(val)
            if idx >= 0:
                cb.setCurrentIndex(idx)
            cb.currentIndexChanged.connect(
                lambda _i, combo=cb, k=spec.key: self._apply_val(k, combo.currentData())
            )
            return cb

        if spec.kind == "action":
            btn = QPushButton(spec.label, parent)
            btn.clicked.connect(lambda _c=False, k=spec.key: self._on_action_clicked(k))
            return btn

        if spec.kind == "str":
            le = QLineEdit(str(val or ""), parent)
            le.setAccessibleName(spec.label)
            le.editingFinished.connect(
                lambda edit=le, k=spec.key: self._apply_val(k, edit.text().strip())
            )
            return le

        formatted = _format_readonly_setting_value(val)
        lbl = QLabel(formatted, parent)
        lbl.setWordWrap(True)
        if formatted != "None":
            lbl.setToolTip(formatted)
        return lbl

    def _build_keyboard_page(self) -> QWidget:
        page = QWidget(self)
        pl = QVBoxLayout(page)
        pl.setSpacing(8)

        self.conflict_banner = QFrame(page)
        self.conflict_banner.setObjectName("bannerWarning")
        cbl = QVBoxLayout(self.conflict_banner)
        cbl.setContentsMargins(8, 4, 8, 4)
        self.lbl_conflicts = QLabel("", self.conflict_banner)
        self.lbl_conflicts.setWordWrap(True)
        cbl.addWidget(self.lbl_conflicts)
        self.conflict_banner.hide()
        pl.addWidget(self.conflict_banner)

        self.kb_table = QTableWidget(len(COMMAND_TABLE), 4, page)
        self.kb_table.setHorizontalHeaderLabels(["Command", "Scope", "Shortcut", "Default"])
        self.kb_table.setAccessibleName("Keyboard shortcuts table")
        from PySide6.QtWidgets import QHeaderView

        hh = self.kb_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        self.kb_table.setColumnWidth(1, 110)
        self.kb_table.setColumnWidth(2, 150)
        self.kb_table.setColumnWidth(3, 150)
        self.kb_table.itemDoubleClicked.connect(self._edit_shortcut_item)
        pl.addWidget(self.kb_table, 1)

        btn_row = QHBoxLayout()
        btn_edit_sc = QPushButton("Change Selected Shortcut…", page)
        btn_edit_sc.clicked.connect(self._edit_selected_shortcut)
        btn_reset_sc = QPushButton("Reset All Shortcuts", page)
        btn_reset_sc.clicked.connect(self._reset_shortcuts)
        btn_row.addWidget(btn_edit_sc)
        btn_row.addWidget(btn_reset_sc)
        btn_row.addStretch(1)
        pl.addLayout(btn_row)

        self._refresh_keyboard_table()
        return page

    def _refresh_keyboard_table(self) -> None:
        overrides = dict(self._store.get("keyboard.overrides") or {})
        self.kb_table.setUpdatesEnabled(False)
        try:
            for row, cmd in enumerate(COMMAND_TABLE):
                eff = overrides.get(cmd.id, cmd.shortcut or "")
                for col, text in enumerate((cmd.label, cmd.scope, eff or "—", cmd.shortcut or "—")):
                    it = QTableWidgetItem(text)
                    it.setData(Qt.ItemDataRole.UserRole, cmd.id)
                    it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    self.kb_table.setItem(row, col, it)
        finally:
            self.kb_table.setUpdatesEnabled(True)

        eff_map = effective_bindings(overrides)
        conflicts = audit_shortcuts(eff_map)
        if conflicts:
            self.lbl_conflicts.setText(
                "\n".join(f"• {c.shortcut}: {c.message}" for c in conflicts[:4])
            )
            self.conflict_banner.show()
        else:
            self.conflict_banner.hide()

    def _edit_shortcut_item(self, item: QTableWidgetItem) -> None:
        cmd_id = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(cmd_id, str):
            self._prompt_shortcut(cmd_id)

    def _edit_selected_shortcut(self) -> None:
        row = self.kb_table.currentRow()
        if 0 <= row < len(COMMAND_TABLE):
            self._prompt_shortcut(COMMAND_TABLE[row].id)

    def _prompt_shortcut(self, cmd_id: str) -> None:
        """P2-18: press the keys to capture; a clash asks Replace / Cancel."""
        overrides = dict(self._store.get("keyboard.overrides") or {})
        spec = next(c for c in COMMAND_TABLE if c.id == cmd_id)
        cur = overrides.get(cmd_id, spec.shortcut or "")
        captured = self.capture_chord(spec.label, cur)
        if captured is None:
            return
        cleaned = captured.strip()
        if cleaned:
            try:
                cleaned = str(parse_chord(cleaned))
            except ValidationError as exc:
                self.lbl_conflicts.setText(exc.info.safe_message)
                self.conflict_banner.show()
                return
            other = effective_bindings(overrides).get(cleaned)
            if other and other != cmd_id:
                other_spec = next((c for c in COMMAND_TABLE if c.id == other), None)
                other_label = other_spec.label if other_spec else other
                if not self.ask_replace(cleaned, other_label, spec.label):
                    return
                overrides[other] = ""  # the other command loses this chord
        overrides[cmd_id] = cleaned
        self._apply_val("keyboard.overrides", overrides)
        self._refresh_keyboard_table()

    def _reset_shortcuts(self) -> None:
        if not self.confirm("Reset all shortcuts?", "Every keyboard shortcut goes back to its default."):
            return
        self._store.reset("keyboard.overrides")
        self._on_changed("keyboard.overrides")
        self._refresh_keyboard_table()

    def _apply_val(self, key: str, val: object) -> None:
        err = self._store.set(key, val)
        if err is None:
            self._on_changed(key)
        if key in self._reset_buttons:
            self._sync_reset_buttons()

    def _on_action_clicked(self, key: str) -> None:
        if key == "advanced.reset_all":
            if self.reset_all():  # P2-18: confirm first
                self.accept()
            return
        self.action_triggered.emit(key)

    def _apply_search_filter(self, query: str) -> None:
        q = query.strip().lower()
        for _cat, searchable, row_widget in self._row_widgets:
            row_widget.setVisible(not q or q in searchable)
        if hasattr(self, "kb_table"):
            for row, cmd in enumerate(COMMAND_TABLE):
                text = f"{cmd.label} {cmd.id} {cmd.scope} {cmd.shortcut or ''}".lower()
                self.kb_table.setRowHidden(row, bool(q) and q not in text)


class KeyCaptureDialog(QDialog):
    """P2-18: 'Press the new shortcut' — captures the next key chord (Esc cancels)."""

    def __init__(self, label: str, current: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Change Shortcut")
        self.chord = current
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Press the new shortcut for '{label}'.", self))
        self.lbl_chord = QLabel(current or "—", self)
        self.lbl_chord.setObjectName("sectionTitle")
        self.lbl_chord.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.lbl_chord)
        hint = QLabel("Esc cancels. Backspace clears the shortcut.", self)
        hint.setObjectName("captionLabel")
        lay.addWidget(hint)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        ok = btns.button(QDialogButtonBox.StandardButton.Ok)
        ok.setObjectName("primaryButton")
        ok.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btns.button(QDialogButtonBox.StandardButton.Cancel).setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape and not event.modifiers():
            self.reject()
            return
        if event.key() == Qt.Key.Key_Backspace and not event.modifiers():
            self.chord = ""
            self.lbl_chord.setText("— (no shortcut)")
            return
        from ui.main_window import qt_event_to_chord  # lazy: avoids an import cycle

        chord = qt_event_to_chord(event)
        if chord is None:
            return  # a lone modifier: keep waiting
        self.chord = str(chord)
        self.lbl_chord.setText(self.chord)
        event.accept()
