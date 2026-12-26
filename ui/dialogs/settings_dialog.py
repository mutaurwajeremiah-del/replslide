from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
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
    QListWidgetItem,
    QSizePolicy,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTabWidget,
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
from domain.ai_studio.models import OWN_WORDS
from ui import chrome
from ui.widgets.controls import AccentPicker, SearchField, Switch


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

# -- v2.4.2 layout (the user's settings clean-up video): grouped sidebar, tabs, folds ---------
ROLE_CATEGORY = int(Qt.ItemDataRole.UserRole)  # category name; empty on a heading row
ROLE_ICON = int(Qt.ItemDataRole.UserRole) + 1  # the icon name, so a theme change can repaint it

# Sidebar sections, in order. A category missing here (a new one) goes under the last section.
_SIDEBAR_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Workspace", ("General", "Appearance", "Display", "Keyboard")),
    ("Teaching", ("Presentation", "Annotation", "Notes", "Clip Studio")),
    ("Code", ("Editor", "Run & Build")),
    ("AI & privacy", ("AI Studio", "Advanced & Privacy")),
)
_CATEGORY_ICONS = {
    "General": "settings", "Appearance": "sun", "Display": "monitor", "Keyboard": "keyboard",
    "Presentation": "presentation", "Annotation": "pen-tool", "Notes": "sticky-note",
    "Clip Studio": "play", "Editor": "code", "Run & Build": "hammer", "AI Studio": "sparkles",
    "Advanced & Privacy": "shield-check",
}


def _place(tab: str, keys: str, fold: str = "") -> dict[str, tuple[str, str]]:
    return {k: (tab, fold) for k in keys.split()}


# Long categories get tabs across the top; repeated blocks inside a tab fold. A setting of a tabbed
# category that is not listed here (a new one) goes on that category's last tab, so none is lost.
_PLACEMENT: dict[str, dict[str, tuple[str, str]]] = {
    "Appearance": {
        **_place("Window", "appearance.theme appearance.accent appearance.background_glow "
                           "appearance.touch_friendly appearance.ribbon_layout appearance.ribbon_show "
                           "appearance.file_list appearance.file_list_width appearance.bottom_panel_state view.layout_preset appearance.projector_preset"),
        **_place("Whiteboard", "whiteboard.board_theme whiteboard.ink_refine whiteboard.ink_refine_size "
                               "whiteboard.ink_refine_strength"),
    },
    "Editor": {
        **_place("Text", "editor.code_font_family editor.code_font_size editor.console_font_size editor.line_height "
                         "editor.font_ligatures editor.cursor_style"),
        **_place("Editing", "editor.tab_width editor.tab_use_spaces editor.auto_close_brackets editor.word_wrap "
                            "editor.render_whitespace editor.show_line_numbers editor.show_current_line "
                            "editor.show_indent_guides"),
        **_place("Saving", "editor.autosave_interval_s editor.recovery_debounce_s editor.max_highlight_file_mb"),
        **_place("Notes", "notes.follow_slides editor.notes_math_typesetting"),
    },
    "Presentation": {
        **_place("Slides", "presentation.backend_order presentation.link_or_copy presentation.honour_timings "
                           "presentation.clicker_mode_default presentation.stage_display cues.mode "
                           "presentation.prevent_sleep"),
        **_place("Presenter", "presentation.show_presenter_view presenter.notes_font_px presentation.focus_tip_shown "
                              "notifications.dnd_while_presenting"),
        **_place("Timer", "presentation.timer_mode presentation.timer_target_min"),
    },
    "Annotation": {
        **_place("Pen", "annotation.duration_s annotation.mark_width_px annotation.palm_rejection"),
        **_place("Spotlight", "annotation.spotlight_radius_pct annotation.spotlight_dim_pct "
                              "annotation.spotlight_feather_px annotation.spotlight_ring", "Spotlight look"),
        **_place("Spotlight", "annotation.spotlight_input_mode annotation.spotlight_click_mode "
                              "annotation.spotlight_linger_s annotation.spotlight_release_pin_on_slide_change "
                              "annotation.spotlight_idle_off_s", "Spotlight behaviour"),
    },
    "Run & Build": {
        **_place("Tools", "run.python_interpreter run.c_compiler run.extra_flags run.visualizer run.save_before_run "
                          "run.output_encoding"),
        **_place("Limits", "run.timeout_s run.memory_limit_mb run.output_limit_mb run.output_limit_lines", "Run limits"),
        **_place("Limits", "lens.max_steps lens.max_mb", "Code Lens limits"),
        **_place("Code help", "lsp.enabled lsp.completions"),
    },
    "AI Studio": {
        **_place("Provider", "ai_studio.provider ai_studio.model ai_studio.endpoint ai_studio.fallback_provider "
                             "ai_studio.image_provider ai_studio.image_fallback"),
        **_place("Privacy", "ai_studio.allow_external_transmission ai_studio.allow_external_research "
                            "ai_studio.privacy_banner_dismissed ai_studio.onboarded"),
        **_place("Lesson defaults", "ai_studio.audience ai_studio.class_notes ai_studio.learner_band ai_studio.technical_depth ai_studio.tone",
                 "Audience"),
        **_place("Lesson defaults", "ai_studio.teaching_mode ai_studio.duration_min ai_studio.deck_theme "
                                    "ai_studio.interactivity_level ai_studio.presentation_style", "Lesson format"),
        **_place("Math ink", "ai_studio.math_ink_stage5_enabled ai_studio.math_ink_keep_original"),
    },
}


_ACTION_VERBS = {
    "appearance.projector_preset": "Apply or revert",
    "advanced.show_first_run_notices_again": "Show again",
    "advanced.copy_diagnostic_report": "Copy…",
    "advanced.reset_all": "Reset all…",
}


class _Fold(QFrame):
    """A titled block that opens on demand (Space/Enter on its header, or a click)."""

    def __init__(self, title: str, parent: QWidget) -> None:
        super().__init__(parent)
        from PySide6.QtCore import QPropertyAnimation
        from ui import motion

        self.setObjectName("settingsFold")
        self.title = title
        self._open = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.header = QToolButton(self)
        self.header.setObjectName("foldHeader")
        self.header.setText(title)
        self.header.setCheckable(True)
        self.header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.header.setMinimumHeight(34)
        chrome.bind_icon(self.header, "chevron-right", role="muted", size=14)
        lay.addWidget(self.header)
        self.body = QWidget(self)
        self.body.setObjectName("foldBody")
        body_lay = QVBoxLayout(self.body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(0)
        self._content = QWidget(self.body)
        self._content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.form = QFormLayout(self._content)
        self.form.setContentsMargins(10, 8, 6, 8)
        self.form.setSpacing(10)
        body_lay.addWidget(self._content, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.body)
        self._height_anim = QPropertyAnimation(self.body, b"maximumHeight", self)
        self._height_anim.setEasingCurve(motion.ease_in_out())
        self._height_anim.finished.connect(self._on_anim_finished)
        self.body.setMaximumHeight(0)
        self.body.hide()
        self.header.toggled.connect(lambda on: self._show(on, animate=True))
        self._show(False, animate=False)

    def is_open(self) -> bool:
        return self._open

    def set_open(self, on: bool, *, animate: bool = True) -> None:
        want = bool(on)
        if self.header.isChecked() != want:
            self.header.blockSignals(True)
            self.header.setChecked(want)
            self.header.blockSignals(False)
            self._show(want, animate=animate)
        elif self._open != want:
            self._show(want, animate=animate)

    def _on_anim_finished(self) -> None:
        self._content.setMinimumHeight(0)
        if self._open:
            self.body.setMaximumHeight(16777215)
        else:
            self.body.setMaximumHeight(0)
            self.body.hide()

    def _show(self, on: bool, *, animate: bool = True) -> None:
        from ui import motion

        self._open = bool(on)
        self.header.setAccessibleName(f"{self.title}, {'expanded' if self._open else 'collapsed'}")
        motion.animate_icon_swap(
            self.header,
            "chevron-down" if self._open else "chevron-right",
            role="muted",
            size=14,
            animate=animate,
        )
        was_running = self._height_anim.state() == self._height_anim.State.Running
        cur_h = (
            int(self.body.maximumHeight())
            if was_running
            else (self.body.height() if not self.body.isHidden() else 0)
        )
        self._height_anim.stop()
        dur = motion.duration_for("dur-base", exiting=not self._open) if animate else 0
        if dur <= 0 or not self.isVisible():
            self._content.setMinimumHeight(0)
            self.body.setMaximumHeight(16777215 if self._open else 0)
            self.body.setVisible(self._open)
            return
        full_h = max(0, self._content.sizeHint().height())
        self._content.setMinimumHeight(full_h)
        if self._open:
            self.body.show()
            target_h = full_h
            self.body.setMaximumHeight(cur_h)
        else:
            target_h = 0
            self.body.setMaximumHeight(max(0, cur_h))
        self._height_anim.setDuration(dur)
        self._height_anim.setEasingCurve(motion.ease_in_out())
        self._height_anim.setStartValue(cur_h)
        self._height_anim.setEndValue(target_h)
        self._height_anim.start()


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
        self.search_input = SearchField(self)
        self.search_input.setPlaceholderText("Filter settings by name or key…")
        self.search_input.setAccessibleName("Filter settings")
        self.search_input.setMinimumHeight(36)
        self.search_input.textChanged.connect(self._apply_search_filter)
        search_row.addWidget(self.search_input, 1)
        root.addLayout(search_row)

        split = QSplitter(Qt.Orientation.Horizontal, self)
        self.cat_list = QListWidget(split)
        self.cat_list.setObjectName("settingsNav")
        self.cat_list.setAccessibleName("Settings categories")
        self.cat_list.setFixedWidth(206)

        self.pages = QStackedWidget(split)
        self._tabs: dict[str, QTabWidget] = {}
        self._folds: dict[str, list[_Fold]] = {}
        self._tab_folds: dict[tuple[str, int], list[_Fold]] = {}
        self._row_place: dict[int, tuple[Optional[int], Optional[_Fold]]] = {}  # id(row) -> (tab, fold)
        self._placed_keys: list[str] = []
        self._search_opened: set[int] = set()
        self._page_index: dict[str, int] = {}
        categories = list(dict.fromkeys(spec.category for spec in SETTINGS_TABLE))
        for cat in categories:
            self._page_index[cat] = self.pages.count()
            if cat == "Keyboard":
                self.pages.addWidget(self._build_keyboard_page())
            else:
                self.pages.addWidget(self._build_category_page(cat))
        self._categories = categories
        self._fill_sidebar(categories)

        self.cat_list.currentRowChanged.connect(self._on_nav_row)
        first = self._row_of(categories[0]) if categories else -1
        if first >= 0:
            self.cat_list.setCurrentRow(first)  # not show_category: callers spy on that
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
        self._paint_sidebar()  # the theme may have changed since this dialog was cached
        from ui import motion

        motion.animate_dialog_open(self)

    def show_category(self, category: str) -> bool:
        """Open on one category (the ribbon's annotation Settings opens on "Annotation")."""
        row = self._row_of(category)
        if row < 0:
            return False
        self.cat_list.setCurrentRow(row)
        return True

    def current_category(self) -> str:
        item = self.cat_list.currentItem()
        return str(item.data(ROLE_CATEGORY) or "") if item is not None else ""

    def category_tabs(self, category: str) -> Optional[QTabWidget]:
        return self._tabs.get(category)

    def folds(self, category: str) -> list[_Fold]:
        return list(self._folds.get(category, ()))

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
            head = QListWidgetItem(title.upper())
            head.setFlags(Qt.ItemFlag.NoItemFlags)  # not selectable: arrow keys step over it
            head.setData(ROLE_CATEGORY, "")
            font = QFont(self.cat_list.font())
            font.setPointSizeF(max(7.0, font.pointSizeF() * 0.8))
            font.setBold(True)
            font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 108)
            head.setFont(font)
            self.cat_list.addItem(head)
            for cat in cats:
                item = QListWidgetItem(cat)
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

    def _build_category_page(self, category: str) -> QWidget:
        specs = [s for s in SETTINGS_TABLE if s.category == category and s.key not in _HIDDEN_KEYS]
        placement = _PLACEMENT.get(category)
        page = QWidget(self)
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(8)
        forms: dict[tuple[Optional[int], str], QFormLayout] = {}
        folds_here: dict[tuple[int, str], _Fold] = {}
        if placement:
            tabs = QTabWidget(page)
            tabs.setAccessibleName(f"{category} settings sections")
            tabs.setDocumentMode(True)
            self._tabs[category] = tabs
            tab_names = list(dict.fromkeys(t for t, _f in placement.values()))
            tab_forms: list[QFormLayout] = []
            tab_boxes: list[QVBoxLayout] = []
            for name in tab_names:
                scroll = QScrollArea(tabs)
                scroll.setWidgetResizable(True)
                scroll.setFrameShape(QFrame.Shape.NoFrame)
                scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # rows wrap, never scroll sideways
                content = QWidget(scroll)
                box = QVBoxLayout(content)
                box.setContentsMargins(4, 10, 4, 4)
                box.setSpacing(8)
                plain = QFormLayout()
                plain.setSpacing(10)
                box.addLayout(plain)
                scroll.setWidget(content)
                tabs.addTab(scroll, name)
                tab_forms.append(plain)
                tab_boxes.append(box)
            present = {spec.key for spec in specs}
            for key, (tab, fold) in placement.items():  # folds in the order the layout lists them
                if key not in present:
                    continue
                ti = tab_names.index(tab)
                if fold and (ti, fold) not in folds_here:
                    f = _Fold(fold, tab_boxes[ti].parentWidget())
                    tab_boxes[ti].addWidget(f)
                    folds_here[(ti, fold)] = f
                    self._folds.setdefault(category, []).append(f)
                    self._tab_folds.setdefault((category, ti), []).append(f)
                    f.header.clicked.connect(lambda on, c=category, i=ti, me=f: self._accordion(c, i, me, on))
            for box in tab_boxes:
                box.addStretch(1)
            pl.addWidget(tabs, 1)
        else:
            scroll = QScrollArea(page)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            content = QWidget(scroll)
            plain = QFormLayout(content)
            plain.setSpacing(10)
            scroll.setWidget(content)
            pl.addWidget(scroll, 1)

        for spec in specs:
            if placement:
                tab, fold = placement.get(spec.key, (tab_names[-1], ""))
                ti = tab_names.index(tab)
                fobj = folds_here.get((ti, fold)) if fold else None
                form = fobj.form if fobj is not None else tab_forms[ti]
            else:
                ti, fobj, form = None, None, plain
            content = form.parentWidget()
            ctrl = self._make_control(spec, content)
            row_wrap = QWidget(content)
            rl = QHBoxLayout(row_wrap)
            rl.setContentsMargins(0, 0, 0, 0)
            scope_badge = "[Project]" if spec.scope.value == "project" else ""
            lbl = QLabel(f"{spec.label} {scope_badge}".strip(), row_wrap)
            lbl.setWordWrap(True)  # a long name takes two lines rather than pushing the reset button off
            lbl.setMinimumWidth(90)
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
            self._row_place[id(row_wrap)] = (ti, fobj)
            self._placed_keys.append(spec.key)

        foot = QHBoxLayout()
        cat_btn = QPushButton(f"Reset {category} Settings…", page)
        cat_btn.setObjectName("ghostButton")
        cat_btn.setAutoDefault(False)  # Enter in a setting must never offer to reset the page
        cat_btn.clicked.connect(lambda _c=False, c=category: self.reset_category(c))
        foot.addWidget(cat_btn)
        foot.addStretch(1)
        pl.addLayout(foot)
        self._category_reset_buttons[category] = cat_btn
        return page

    def _accordion(self, category: str, tab: int, opened: _Fold, on: bool) -> None:
        """Opening one block folds the others in the same tab, so only one is in view."""
        if on and not self.search_input.text().strip():
            for f in self._tab_folds.get((category, tab), ()):
                if f is not opened:
                    f.set_open(False)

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
            elif isinstance(ctrl, AccentPicker):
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
            chk = Switch(parent)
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

        if spec.key == "appearance.accent":
            pick = AccentPicker(parent)
            pick.set_value(str(val))
            pick.setAccessibleName(spec.label)
            pick.chosen.connect(lambda name, k=spec.key: self._apply_val(k, name))
            return pick

        if spec.kind == "enum" and spec.choices:
            cb = QComboBox(parent)
            cb.setAccessibleName(spec.label)
            for ch in spec.choices:
                cb.addItem(str(ch), ch)
            idx = cb.findData(val)
            if idx >= 0:
                cb.setCurrentIndex(idx)
            # Narrow pages: the closed box may shrink; its open list still shows every choice in full.
            cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(8)
            cb.view().setMinimumWidth(cb.view().sizeHintForColumn(0) + 24)
            cb.currentIndexChanged.connect(
                lambda _i, combo=cb, k=spec.key: self._apply_val(k, combo.currentData())
            )
            return cb

        if spec.kind == "action":
            # The row already names the action; the button says what pressing it does.
            btn = QPushButton(_ACTION_VERBS.get(spec.key, "Run"), parent)
            btn.setAccessibleName(spec.label)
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
        self.kb_table.verticalHeader().setVisible(False)
        chrome.narrow_columns(self.kb_table)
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
        """Show only matching settings: every tab and fold that holds one, and only the
        categories that have one. Clearing the search puts everything back as it was."""
        q = query.strip().lower()
        hits: dict[str, set[Optional[int]]] = {}
        counts: dict[str, int] = {}
        fold_hit: set[int] = set()
        for cat, searchable, row_widget in self._row_widgets:
            match = not q or q in searchable
            row_widget.setVisible(match)
            if match:
                tab, fold = self._row_place.get(id(row_widget), (None, None))
                hits.setdefault(cat, set()).add(tab)
                counts[cat] = counts.get(cat, 0) + 1
                if fold is not None:
                    fold_hit.add(id(fold))
        if hasattr(self, "kb_table"):
            for row, cmd in enumerate(COMMAND_TABLE):
                text = f"{cmd.label} {cmd.id} {cmd.scope} {cmd.shortcut or ''}".lower()
                hidden = bool(q) and q not in text
                self.kb_table.setRowHidden(row, hidden)
                if not hidden:
                    hits.setdefault("Keyboard", set()).add(None)
                    counts["Keyboard"] = counts.get("Keyboard", 0) + 1
        for cat, folds in self._folds.items():
            for f in folds:
                if not q:
                    f.setVisible(True)
                    if id(f) in self._search_opened:
                        f.set_open(False, animate=False)
                elif id(f) in fold_hit:
                    f.setVisible(True)
                    if not f.is_open():
                        self._search_opened.add(id(f))
                        f.set_open(True, animate=False)
                else:
                    f.setVisible(False)
        if not q:
            self._search_opened.clear()
        for cat, tabs in self._tabs.items():
            cat_tabs = hits.get(cat, set())
            for i in range(tabs.count()):
                tabs.setTabVisible(i, not q or i in cat_tabs)
            if q and tabs.currentIndex() not in cat_tabs:
                first = next((i for i in range(tabs.count()) if i in cat_tabs), -1)
                if first >= 0:
                    tabs.setCurrentIndex(first)
        self._filter_sidebar(set(hits) if q else None, counts)

    def _filter_sidebar(self, keep: Optional[set[str]], counts: Optional[dict[str, int]] = None) -> None:
        """Hide categories with no match (keep=None shows all), and any heading left empty."""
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
            # the category with the most matches (the sidebar order breaks a tie)
            order = [self.cat_list.item(i).data(ROLE_CATEGORY) for i in range(self.cat_list.count())]
            best = max((c for c in order if c in keep), key=lambda c: (counts or {}).get(c, 0), default="")
            if best:
                self.show_category(best)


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
