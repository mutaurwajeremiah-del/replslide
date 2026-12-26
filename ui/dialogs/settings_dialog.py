"""Settings (v2.9.1): one page for each subject, small headings, plain words, and a reset for one setting or a page."""
from __future__ import annotations

from typing import Callable, Optional, Sequence

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from application.keyboard_router import audit_shortcuts, effective_bindings, parse_chord
from contracts.commands import COMMAND_TABLE
from contracts.errors import ValidationError
from contracts.settings_schema import SETTINGS_TABLE, SettingSpec
from core.settings import SettingsStore
from domain.ai_studio.models import OWN_WORDS
from ui import chrome
from ui.labels import settings as words
from ui.widgets.card_rows import RowCard
from ui.widgets.controls import AccentPicker, SearchField, Switch
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.info_line import InfoLine
from ui.widgets.key_caps import KeyCaps
from ui.widgets.shortcut_list import ShortcutList
from ui.widgets.theme_picker import ThemePicker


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
        *(f"ai_studio.{name}" for name in OWN_WORDS),  # written in AI Studio's own menus
        "presenter.splitter_state",  # v2x-claude: remembered layout, not a preference
    }
)

ROLE_CATEGORY = int(Qt.ItemDataRole.UserRole)  # the page a row opens; empty on a heading
ROLE_ICON = int(Qt.ItemDataRole.UserRole) + 1  # the icon's name, so a theme change can repaint it

# The side list, in order. A page missing here (a new one) goes under the last heading.
_SIDEBAR_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Workspace", ("General", "Appearance", "Display", "Keyboard")),
    ("Teaching", ("Presentation", "Annotation", "Notes", "Clip Studio")),
    ("Code", ("Editor", "Run & Build")),
    ("AI and privacy", ("AI Studio", "Advanced & Privacy")),
)
_CATEGORY_ICONS = {
    "General": "settings", "Appearance": "sun", "Display": "monitor", "Keyboard": "keyboard",
    "Presentation": "presentation", "Annotation": "pen-tool", "Notes": "book-open",
    "Clip Studio": "film", "Editor": "code", "Run & Build": "hammer", "AI Studio": "sparkles",
    "Advanced & Privacy": "shield-check",
}
# Buttons that are no setting: page -> section -> (what is asked for, name, line, the button's word)
_EXTRA_ROWS = {("AI Studio", "Pictures"): ("ai_studio.picture_keys", "Picture keys", "Kept by Windows on this PC only", "Open")}


class _Section(QWidget):
    """A small heading with its rows on one card."""

    def __init__(self, title: str, parent: QWidget) -> None:
        super().__init__(parent)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        self.head = QHBoxLayout()
        self.head.setContentsMargins(0, 0, 10, 0)
        self.title = title
        lbl = QLabel(title, self)
        lbl.setObjectName("groupHeading")
        self.head.addWidget(lbl, 1)
        col.addLayout(self.head)
        self.card: Optional[RowCard] = None
        self.rows: list[QWidget] = []

    def add(self, row: QWidget, *, bare: bool = False) -> None:
        """``bare``: straight on the page, because it brings its own cards."""
        if bare:
            self.layout().addWidget(row)
        else:
            if self.card is None:
                self.card = RowCard(self)
                self.layout().addWidget(self.card)
            self.card.add_row(row)
        self.rows.append(row)


def _setting_row(parent: QWidget, title: QWidget, line: str, arrow: Optional[QToolButton], control: QWidget) -> QWidget:
    row = QWidget(parent)
    lay = QHBoxLayout(row)
    lay.setContentsMargins(10, 8, 10, 8)
    lay.setSpacing(8)
    said = QVBoxLayout()
    said.setSpacing(2)
    said.addStretch(1)
    said.addWidget(title)
    if line:
        lbl = QLabel(line, row)
        lbl.setObjectName("rowLine")
        lbl.setWordWrap(True)
        said.addWidget(lbl)
    said.addStretch(1)
    lay.addLayout(said, 1)
    if arrow is not None:
        lay.addWidget(arrow, 0, Qt.AlignmentFlag.AlignVCenter)
    lay.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
    return row


class SettingsDialog(DialogShell):
    """The pages on the left, the chosen one on the right. Every change counts at once."""

    action_triggered = Signal(str)

    def __init__(
        self,
        store: SettingsStore,
        *,
        on_changed: Callable[[str], None] = lambda _k: None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__("Settings", parent=parent)
        self.setModal(True)
        self.resize(860, 640)
        self._store = store
        self._on_changed = on_changed
        self._controls: dict[str, tuple[SettingSpec, QWidget]] = {}
        self._reset_buttons: dict[str, QToolButton] = {}
        self._category_reset_buttons: dict[str, QPushButton] = {}
        self._rows: list[tuple[str, str, QWidget, _Section]] = []  # page, what a search looks in, row, its section
        self._placed_keys: list[str] = []
        self._placed = False
        # Injectable for tests: confirmation and key capture.
        self.confirm: Callable[[str, str], bool] = self._confirm_box
        self.capture_chord: Callable[[str, str], Optional[str]] = self._capture_chord_dialog
        self.ask_replace: Callable[[str, str, str], bool] = self._ask_replace_box

        across = QHBoxLayout()
        across.setSpacing(20)
        side = QWidget(self)
        side.setFixedWidth(200)
        left = QVBoxLayout(side)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(6)
        self.search_input = SearchField(side)
        self.search_input.setPlaceholderText("Search settings")
        self.search_input.setAccessibleName("Search settings")
        self.search_input.textChanged.connect(self._apply_search_filter)
        left.addWidget(self.search_input)
        self.cat_list = QListWidget(side)
        self.cat_list.setObjectName("settingsNav")
        self.cat_list.setAccessibleName("Pages of settings")
        self.cat_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left.addWidget(self.cat_list, 1)
        across.addWidget(side)

        right = QVBoxLayout()
        right.setSpacing(0)
        self.pages = QStackedWidget(self)
        self.lbl_nothing = QLabel("", self)
        self.lbl_nothing.setObjectName("softText")
        self.lbl_nothing.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_nothing.hide()
        right.addWidget(self.pages, 1)
        right.addWidget(self.lbl_nothing, 1)
        across.addLayout(right, 1)
        self.body.addLayout(across, 1)
        self.layout().setContentsMargins(24, 18, 24, 6)

        self._page_index: dict[str, int] = {}
        self._categories = list(dict.fromkeys(spec.category for spec in SETTINGS_TABLE))
        for cat in self._categories:
            self._page_index[cat] = self.pages.addWidget(self._build_keyboard_page() if cat == "Keyboard" else self._build_category_page(cat))
        self._fill_sidebar(self._categories)
        self.cat_list.currentRowChanged.connect(self._on_nav_row)
        first = self._row_of(self._categories[0]) if self._categories else -1
        if first >= 0:
            self.cat_list.setCurrentRow(first)  # not show_category: callers spy on that
        self._sync_reset_buttons()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        from ui import motion
        from ui.widgets.shared_chrome import clamp_dialog_to_screen

        if not self._placed:
            self._placed = True
            owner = self.parentWidget()
            clamp_dialog_to_screen(self, owner.window() if owner is not None else None, preferred_height=640)
        self._paint_sidebar()  # the theme may have changed since this dialog was cached
        motion.animate_dialog_open(self)

    def show_category(self, category: str) -> bool:
        """Open on one page (the ribbon's annotation Settings opens on "Annotation")."""
        row = self._row_of(category)
        if row < 0:
            return False
        self.cat_list.setCurrentRow(row)
        return True

    def current_category(self) -> str:
        item = self.cat_list.currentItem()
        return str(item.data(ROLE_CATEGORY) or "") if item is not None else ""

    def placed_keys(self) -> list[str]:
        return list(self._placed_keys)

    # -- sidebar ----------------------------------------------------------------------------

    def _fill_sidebar(self, categories: list[str]) -> None:
        known = {c for _t, cats in _SIDEBAR_GROUPS for c in cats}
        groups = [(title, [c for c in cats if c in categories]) for title, cats in _SIDEBAR_GROUPS]
        extra = [c for c in categories if c not in known]
        if extra:
            groups[-1] = (groups[-1][0], groups[-1][1] + extra)
        for title, cats in groups:
            if not cats:
                continue
            head = QListWidgetItem(title)
            head.setFlags(Qt.ItemFlag.NoItemFlags)  # not selectable: arrow keys step over it
            head.setData(ROLE_CATEGORY, "")
            head.setSizeHint(QSize(100, 34))
            self.cat_list.addItem(head)
            for cat in cats:
                item = QListWidgetItem(words.PAGE_NAMES.get(cat, cat))
                item.setData(ROLE_CATEGORY, cat)
                item.setData(ROLE_ICON, _CATEGORY_ICONS.get(cat, "settings"))
                self.cat_list.addItem(item)
        self._paint_sidebar()

    def _paint_sidebar(self) -> None:
        muted = chrome.current_colors().get("text-muted", "")
        for i in range(self.cat_list.count()):
            item = self.cat_list.item(i)
            name = item.data(ROLE_ICON)
            if name:
                item.setIcon(chrome.icon(str(name), role="muted", size=16))
            elif muted:
                item.setForeground(QBrush(QColor(muted)))

    def _row_of(self, category: str) -> int:
        for i in range(self.cat_list.count()):
            if category and self.cat_list.item(i).data(ROLE_CATEGORY) == category:
                return i
        return -1

    def _on_nav_row(self, row: int) -> None:
        item = self.cat_list.item(row)
        cat = item.data(ROLE_CATEGORY) if item is not None else ""
        if cat in self._page_index:
            from ui import motion

            idx = self._page_index[cat]
            if idx != self.pages.currentIndex():
                prev_pix = None
                if self.pages.isVisible() and motion.duration_for("t-fast") > 0:
                    prev_pix = self.pages.grab()
                self.pages.setCurrentIndex(idx)
                if prev_pix is not None:
                    motion.crossfade_widget(self.pages, prev_pix, token="t-fast")

    # -- pages ------------------------------------------------------------------------------

    def _page(self, category: str) -> tuple[QWidget, QVBoxLayout]:
        name = words.PAGE_NAMES.get(category, category)
        page = QWidget(self)
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        head = QHBoxLayout()
        lbl = QLabel(name, page)
        lbl.setObjectName("pageTitle")
        head.addWidget(lbl, 1)
        btn = QPushButton("Reset this page", page)
        btn.setObjectName("ghostButton")
        btn.setAccessibleName(f"Reset the {name} page")
        btn.setAutoDefault(False)  # Enter in a setting must never offer to reset the page
        btn.clicked.connect(lambda _c=False, c=category: self._reset_shortcuts() if c == "Keyboard" else self.reset_category(c))
        head.addWidget(btn)
        col.addLayout(head)
        self._category_reset_buttons[category] = btn
        return page, col

    def _build_category_page(self, category: str) -> QWidget:
        page, col = self._page(category)
        scroll = QScrollArea(page)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # long lines wrap
        content = QWidget(scroll)
        content.setObjectName("plainPage")
        inner = QVBoxLayout(content)
        inner.setContentsMargins(0, 0, 0, 16)
        inner.setSpacing(16)

        left = {s.key: s for s in SETTINGS_TABLE if s.category == category and s.key not in _HIDDEN_KEYS}
        plan = [(title, [left.pop(k) for k in keys if k in left]) for title, keys in words.SECTIONS.get(category, ())]
        if left:
            plan.append(("Other", list(left.values())))  # a new setting nobody has placed yet
        for title, specs in plan:
            if not specs:
                continue
            section = _Section(title, content)
            for spec in specs:
                self._add_setting(category, section, spec)
            extra = _EXTRA_ROWS.get((category, title))
            if extra is not None:
                self._add_button_row(category, section, *extra)
            inner.addWidget(section)
        inner.addStretch(1)
        scroll.setWidget(content)
        content.setAutoFillBackground(False)
        col.addWidget(scroll, 1)
        return page

    def _add_setting(self, category: str, section: _Section, spec: SettingSpec) -> None:
        name, line = words.WORDS.get(spec.key, (spec.label, ""))
        control = self._make_control(spec, section, name)
        arrow = None
        if spec.kind != "action":
            self._controls[spec.key] = (spec, control)
            arrow = QToolButton(section)
            arrow.setObjectName("iconButton")
            arrow.setToolTip("Back to how it was at first")
            arrow.setAccessibleName(f"Reset {name}")
            keep = arrow.sizePolicy()
            keep.setRetainSizeWhenHidden(True)  # nothing may move under the mouse
            arrow.setSizePolicy(keep)
            chrome.bind_icon(arrow, "undo", role="muted", size=14)
            arrow.clicked.connect(lambda _c=False, k=spec.key: self.reset_setting(k))
            self._reset_buttons[spec.key] = arrow
        if isinstance(control, ThemePicker):
            section.head.addWidget(arrow)
            section.add(control, bare=True)
            row: QWidget = control
        else:
            if isinstance(control, AccentPicker):
                title: QLabel = control.lbl_name  # the row is named after the colour
            else:
                title = QLabel(name, section)
                title.setWordWrap(True)
            title.setObjectName("rowTitle")
            row = _setting_row(section, title, line, arrow, control)
            section.add(row)
        self._note_row(category, section, row, f"{name} {line} {spec.label} {spec.key}")
        self._placed_keys.append(spec.key)

    def _add_button_row(self, category: str, section: _Section, asked: str, name: str, line: str, verb: str) -> None:
        btn = QPushButton(verb, section)
        btn.setAccessibleName(name)
        btn.setAutoDefault(False)
        btn.clicked.connect(lambda: self.action_triggered.emit(asked))
        title = QLabel(name, section)
        title.setObjectName("rowTitle")
        row = _setting_row(section, title, line, None, btn)
        section.add(row)
        self._note_row(category, section, row, f"{name} {line}")

    def _note_row(self, category: str, section: _Section, row: QWidget, said: str) -> None:
        page = words.PAGE_NAMES.get(category, category)
        self._rows.append((category, f"{said} {section.title} {page}".casefold(), row, section))

    def sync_from_store(self) -> None:
        """Show what is saved now, when this window is opened again."""
        if self.search_input.text():
            self.search_input.clear()
        for key, (spec, ctrl) in self._controls.items():
            self._set_control_value(spec, ctrl, self._store.get(key))
        self._sync_reset_buttons()
        self._refresh_keyboard()

    # -- P2-18: resets ---------------------------------------------------------

    def _is_default(self, spec: SettingSpec) -> bool:
        return self._store.get(spec.key) == spec.default

    def _sync_reset_buttons(self) -> None:
        for key, btn in self._reset_buttons.items():
            spec, _ctrl = self._controls[key]
            changed = not self._is_default(spec)
            btn.setEnabled(changed)
            btn.setVisible(changed)
        for cat, btn in self._category_reset_buttons.items():
            if cat != "Keyboard":
                btn.setEnabled(any(not self._is_default(spec) for spec, _c in self._controls.values() if spec.category == cat))

    def _set_control_value(self, spec: SettingSpec, ctrl: QWidget, val: object) -> None:
        ctrl.blockSignals(True)
        try:
            if isinstance(ctrl, QCheckBox):
                ctrl.setChecked(bool(val))
            elif isinstance(ctrl, (AccentPicker, ThemePicker)):
                ctrl.set_value(str(val))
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
        many = f"{len(changed)} settings go" if len(changed) > 1 else "1 setting goes"
        if not self.confirm(f"Reset {words.PAGE_NAMES.get(category, category)} settings?", f"{many} back to how they were at first." if len(changed) > 1 else f"{many} back to how it was at first."):
            return False
        for k in changed:
            self.reset_setting(k)
        return True

    def reset_all(self) -> bool:
        if not self.confirm(
            "Reset all settings?",
            "Every setting and shortcut goes back to how it was at first. Settings kept with a project stay. You can't undo this.",
        ):
            return False
        self._store.reset_all()
        for key, (spec, ctrl) in self._controls.items():
            self._set_control_value(spec, ctrl, self._store.get(key))
        self._on_changed("*")
        self._sync_reset_buttons()
        self._refresh_keyboard()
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
        box.setInformativeText(f"Use it for '{new_label}' instead? '{other_label}' will have no shortcut.")
        replace_btn = box.addButton("Replace", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is replace_btn

    def _capture_chord_dialog(self, label: str, current: str) -> Optional[str]:
        taken = effective_bindings(dict(self._store.get("keyboard.overrides") or {}))
        names = {c.id: c.label.rstrip("\u2026") for c in COMMAND_TABLE}
        dlg = KeyCaptureDialog(label, current, self, used_by=lambda keys: names.get(taken.get(keys, ""), "") if keys != current else "")
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
            return dlg.chord
        finally:
            dlg.deleteLater()

    def _make_control(self, spec: SettingSpec, parent: QWidget, name: str) -> QWidget:
        val = self._store.get(spec.key)
        if spec.kind == "bool":
            chk = Switch(parent)
            chk.setChecked(bool(val))
            chk.setAccessibleName(name)
            chk.toggled.connect(lambda v, k=spec.key: self._apply_val(k, bool(v)))
            return chk

        if spec.kind == "int":
            sp = QSpinBox(parent)
            sp.setRange(int(spec.minimum or 0), int(spec.maximum or 999999))
            sp.setValue(int(val) if isinstance(val, int) else int(spec.default or 0))
            sp.setAccessibleName(name)
            sp.setFixedWidth(104)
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
                # Nullable (none at first): keep 0 = Off reachable even when a
                # value is set now, so Reset can show "Off" instead of the minimum.
                dsp.setRange(0.0, float(spec.maximum or 9999.0))
                dsp.setSpecialValueText("Off")
                dsp.setValue(0.0 if val is None else float(val))
                dsp.valueChanged.connect(
                    lambda v, k=spec.key: self._apply_val(k, None if v <= 0.0 else float(v))
                )
            else:
                dsp.setValue(float(val if val is not None else (spec.default or 0.0)))
                dsp.valueChanged.connect(lambda v, k=spec.key: self._apply_val(k, float(v)))
            dsp.setAccessibleName(name)
            dsp.setFixedWidth(104)
            return dsp

        if spec.key in ("appearance.accent", "appearance.theme"):
            pick = AccentPicker(parent) if spec.key == "appearance.accent" else ThemePicker(parent)
            pick.set_value(str(val))
            pick.setAccessibleName(name)
            pick.chosen.connect(lambda value, k=spec.key: self._apply_val(k, value))
            return pick

        if spec.kind == "enum" and spec.choices:
            cb = QComboBox(parent)
            cb.setAccessibleName(name)
            for ch in spec.choices:
                cb.addItem(words.choice_words(spec.key, ch), ch)
            idx = cb.findData(val)
            if idx >= 0:
                cb.setCurrentIndex(idx)
            cb.setMaximumWidth(250)
            cb.view().setMinimumWidth(cb.view().sizeHintForColumn(0) + 24)
            cb.currentIndexChanged.connect(
                lambda _i, combo=cb, k=spec.key: self._apply_val(k, combo.currentData())
            )
            return cb

        if spec.kind == "action":
            btn = QPushButton(words.ACTION_WORDS.get(spec.key, "Open"), parent)
            btn.setAutoDefault(False)
            btn.setAccessibleName(name)
            btn.clicked.connect(lambda _c=False, k=spec.key: self._on_action_clicked(k))
            return btn

        if spec.kind == "str":
            le = QLineEdit(str(val or ""), parent)
            le.setFixedWidth(210)
            le.setAccessibleName(name)
            le.editingFinished.connect(
                lambda edit=le, k=spec.key: self._apply_val(k, edit.text().strip())
            )
            return le

        formatted = _format_readonly_setting_value(val)
        lbl = QLabel(formatted, parent)
        lbl.setObjectName("softText")
        lbl.setWordWrap(True)
        lbl.setMaximumWidth(260)
        if formatted != "None":
            lbl.setToolTip(formatted)
        return lbl

    def _build_keyboard_page(self) -> QWidget:
        page, col = self._page("Keyboard")
        hint = QLabel("Pick a command, then press the keys you want.", page)
        hint.setObjectName("softText")
        col.addWidget(hint)
        self.conflict_banner = QFrame(page)
        self.conflict_banner.setObjectName("bannerWarning")
        inside = QVBoxLayout(self.conflict_banner)
        inside.setContentsMargins(12, 8, 12, 8)
        self.lbl_conflicts = QLabel("", self.conflict_banner)
        self.lbl_conflicts.setWordWrap(True)
        inside.addWidget(self.lbl_conflicts)
        self.conflict_banner.hide()
        col.addWidget(self.conflict_banner)
        self.kb_list = ShortcutList(page)
        self.kb_list.picked.connect(self._prompt_shortcut)
        col.addWidget(self.kb_list, 1)
        col.addSpacing(10)
        self._refresh_keyboard()
        return page

    def _refresh_keyboard(self) -> None:
        overrides = dict(self._store.get("keyboard.overrides") or {})
        self.kb_list.show_keys({c.id: overrides.get(c.id, c.shortcut or "") for c in COMMAND_TABLE})
        self._category_reset_buttons["Keyboard"].setEnabled(bool(overrides))
        conflicts = audit_shortcuts(effective_bindings(overrides))
        self.lbl_conflicts.setText("\n".join(f"{c.shortcut}: {c.message}" for c in conflicts[:4]))
        self.conflict_banner.setVisible(bool(conflicts))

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
        self._refresh_keyboard()

    def _reset_shortcuts(self) -> None:
        if not self.confirm("Reset all shortcuts?", "Every shortcut goes back to how it was at first."):
            return
        self._store.reset("keyboard.overrides")
        self._on_changed("keyboard.overrides")
        self._refresh_keyboard()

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
        """Show only what matches, on the pages that have any. An empty search puts everything back."""
        typed = query.casefold().split()
        found: dict[str, int] = {}
        alive: set[int] = set()
        for cat, said, row, section in self._rows:
            fits = all(w in said for w in typed)
            row.setVisible(fits)
            if fits:
                found[cat] = found.get(cat, 0) + 1
                alive.add(id(section))
        for _cat, _said, _row, section in self._rows:
            section.setVisible(id(section) in alive)
        keys = self.kb_list.narrow(query)
        if keys:
            found["Keyboard"] = keys if typed else 0
        self.pages.setVisible(bool(found))
        self.lbl_nothing.setVisible(not found)
        self.lbl_nothing.setText("" if found else f"Nothing matches \u201c{query.strip()}\u201d.")
        self._filter_sidebar(set(found) if typed else None, found)

    def _filter_sidebar(self, keep: Optional[set[str]], counts: dict[str, int]) -> None:
        """Hide pages with no match (keep=None shows all), and any heading left empty."""
        head = None
        head_has = False
        for i in range(self.cat_list.count()):
            item = self.cat_list.item(i)
            cat = item.data(ROLE_CATEGORY)
            if not cat:
                if head is not None:
                    head.setHidden(not head_has)
                head, head_has = item, False
                continue
            show = keep is None or cat in keep
            item.setHidden(not show)
            head_has = head_has or show
        if head is not None:
            head.setHidden(not head_has)
        if keep and self.current_category() not in keep:
            # the page with the most matches; the commands' own list only when nothing else fits
            order = [c for c in self._categories if c in keep]
            best = max(order, key=lambda c: (c != "Keyboard", counts.get(c, 0)))
            self.show_category(best)


class KeyCaptureDialog(DialogShell):
    """Press the new keys. Esc cancels, Backspace empties the box."""

    def __init__(self, label: str, current: str, parent: Optional[QWidget] = None, *,
                 used_by: Callable[[str], Sequence[str]] = lambda _keys: ()) -> None:
        """``used_by``: the names of the other commands that have these keys now."""
        super().__init__("Change shortcut", label.rstrip("\u2026"), parent=parent)
        self.resize(400, 328)
        self.chord = current
        self._used_by = used_by
        self._before = current
        box = QFrame(self)
        box.setObjectName("keyBox")
        col = QVBoxLayout(box)
        col.setSpacing(10)
        col.addStretch(1)
        hint = QLabel("Press the new keys", box)
        hint.setObjectName("softText")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(hint)
        self.lbl_chord = KeyCaps(box)
        col.addWidget(self.lbl_chord)
        col.addStretch(1)
        box.setMinimumHeight(110)
        self.body.addWidget(box, 1)
        self.lbl_state = InfoLine(parent=self)
        self.body.addWidget(self.lbl_state)
        self.btn_remove = self.add_button("Remove shortcut", "ghostButton")
        self.btn_remove.clicked.connect(self._remove)
        self.buttons.addStretch(1)
        self.add_button("Cancel", "ghostButton").clicked.connect(self.reject)
        self.btn_use = self.add_button("Use these keys", "primaryButton")
        self.btn_use.setToolTip("Enter")
        self.btn_use.clicked.connect(self.accept)
        for button in self.findChildren(QPushButton) + [self.btn_close]:
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # every key belongs to the box
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._show_keys(current)

    def _show_keys(self, keys: str) -> None:
        self.chord = keys
        self.lbl_chord.setText(keys)
        others = list(self._used_by(keys)) if keys and keys != self._before else []
        if keys and keys == self._before:
            self.lbl_state.say("These are its keys now.")
        elif len(others) == 1:
            self.lbl_state.say(f"{others[0]} uses these keys now. It will have none.", "warning")
        elif others:
            self.lbl_state.say(f"{', '.join(others[:-1])} and {others[-1]} use these keys now. They will have none.", "warning")
        elif keys:
            self.lbl_state.say("Nothing else uses these keys.", "success")
        else:
            self.lbl_state.say("This command will have no keys.")

    def _remove(self) -> None:
        self._show_keys("")
        self.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape and not event.modifiers():
            self.reject()
            return
        if event.key() == Qt.Key.Key_Backspace and not event.modifiers():
            self._show_keys("")
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            self.accept()  # the buttons cannot be reached with Tab here
            return
        from ui.main_window import qt_event_to_chord  # lazy: avoids an import cycle

        chord = qt_event_to_chord(event)
        if chord is None:
            return  # only Ctrl, Shift or Alt so far
        self._show_keys(str(chord))
        event.accept()
