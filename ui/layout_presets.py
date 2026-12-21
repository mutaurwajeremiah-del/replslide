"""Workspace layout presets and 'Set up for:' workspace profile picker (B2)."""
from __future__ import annotations

import time
from typing import Callable, Optional, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QInputDialog, QLabel, QMenu, QToolButton, QWidget

from contracts.enums import WorkbenchMode
from domain.layout_presets import LAYOUT_PRESETS, split_sizes
from domain.workspace_profiles import (
    BUILTIN_PROFILES,
    WorkspaceProfile,
    all_profiles,
    deserialize_custom_profiles,
    profile_by_id,
    sanitize_profile_id,
    serialize_custom_profiles,
)
from ui import chrome
from ui.labels import shell as shell_labels


def build_layout_preset_button(parent: QWidget, run_command: Callable[[str], object]) -> QToolButton:
    btn = chrome.tool_button(parent, text="Presets", icon="layout-grid", tip="Layout presets: set the Lab / Stage split in one click")
    btn.setAccessibleName("Layout presets")
    menu = QMenu(btn)
    for p in LAYOUT_PRESETS:
        pct = int(round(p.workbench_share * 100))
        act = menu.addAction(f"{p.label}  ·  code {pct} %")
        act.setToolTip(p.hint)
        act.setData(p.id)
        act.triggered.connect(lambda _c=False, pid=p.id: run_command(f"view.layout_{pid}"))
    btn.setMenu(menu)
    btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    return btn


class WorkspaceProfilePicker(QFrame):
    """'Set up for:' picker applying workbench + layout + panels without touching Students see."""

    profile_selected = Signal(str)
    save_requested = Signal()
    delete_requested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("workspacePicker")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self.lbl_title = QLabel(shell_labels.WORKSPACE_PICKER_LABEL, self)
        self.lbl_title.setObjectName("mutedLabel")
        lay.addWidget(self.lbl_title)

        self.btn_picker = QToolButton(self)
        self.btn_picker.setObjectName("outlineButton")
        self.btn_picker.setText("Choose…")
        self.btn_picker.setMinimumHeight(24)
        self.btn_picker.setAccessibleName(f"{shell_labels.WORKSPACE_PICKER_LABEL} workspace arrangement")
        self.btn_picker.setToolTip("Set up workbench, layout, and panels in one click (never changes Students see)")
        self.btn_picker.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_picker.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        chrome.bind_icon(self.btn_picker, "layout-grid", size=14)
        self.menu = QMenu(self.btn_picker)
        self.menu.setObjectName("ribbonMenu")
        self.btn_picker.setMenu(self.menu)
        lay.addWidget(self.btn_picker)

        self._profiles: list[WorkspaceProfile] = list(BUILTIN_PROFILES)
        self._active_id: str = ""
        self._rebuild_menu()

    def set_profiles(self, profiles: Sequence[WorkspaceProfile], active_id: str = "") -> None:
        self._profiles = list(profiles)
        self._active_id = active_id
        active = next((p for p in self._profiles if p.id == active_id), None)
        self.btn_picker.setText(active.label if active is not None else "Choose…")
        self._rebuild_menu()

    def set_active_id(self, profile_id: str) -> None:
        self._active_id = profile_id
        active = next((p for p in self._profiles if p.id == profile_id), None)
        self.btn_picker.setText(active.label if active is not None else "Choose…")
        self._rebuild_menu()

    def _rebuild_menu(self) -> None:
        self.menu.clear()
        builtins = [p for p in self._profiles if not p.custom]
        customs = [p for p in self._profiles if p.custom]
        for p in builtins:
            act = self.menu.addAction(p.label)
            act.setCheckable(True)
            act.setChecked(p.id == self._active_id)
            act.setData(p.id)
            act.triggered.connect(lambda _c=False, pid=p.id: self.profile_selected.emit(pid))
        if customs:
            self.menu.addSeparator()
            for p in customs:
                act = self.menu.addAction(p.label)
                act.setCheckable(True)
                act.setChecked(p.id == self._active_id)
                act.setData(p.id)
                act.triggered.connect(lambda _c=False, pid=p.id: self.profile_selected.emit(pid))
        self.menu.addSeparator()
        act_save = self.menu.addAction("Save current arrangement…")
        act_save.setData("__save__")
        act_save.triggered.connect(lambda _c=False: self.save_requested.emit())
        if customs:
            del_menu = self.menu.addMenu("Delete saved arrangement")
            del_menu.setObjectName("ribbonMenu")
            for p in customs:
                d_act = del_menu.addAction(p.label)
                d_act.setData(p.id)
                d_act.triggered.connect(lambda _c=False, pid=p.id: self.delete_requested.emit(pid))


_WB_MODE_MAP: dict[str, WorkbenchMode] = {
    "code": WorkbenchMode.CODE,
    "notes": WorkbenchMode.NOTES,
    "board": WorkbenchMode.BOARD,
    "image": WorkbenchMode.IMAGE,
}


def apply_workspace_profile(window, profile: WorkspaceProfile) -> float:
    """Apply workbench + layout + panels for ``profile`` without touching Students see.

    Returns the elapsed time in milliseconds.
    """
    from ui import motion

    t0 = time.perf_counter()
    prev_pix = None
    if window.h_splitter.isVisible() and motion.duration_for("t-fast") > 0:
        prev_pix = window.h_splitter.grab()
    was_updates = window.updatesEnabled()
    window.setUpdatesEnabled(False)
    try:
        # 1. Workbench mode
        target_mode = _WB_MODE_MAP.get(profile.workbench, WorkbenchMode.CODE)
        if window.workbench.mode is not target_mode:
            window.workbench.set_mode(target_mode)

        # 2. Layout & split share
        if profile.layout == "lab_only":
            window._maximise_pane("workbench")
        elif profile.layout == "stage_only":
            window._maximise_pane("stage")
        else:
            window._saved_h_sizes = None
            if window.workbench.isHidden():
                window.workbench.show()
            if window.stage.isHidden():
                window.stage.show()
            total = max(800, sum(window.h_splitter.sizes()) or window.width() - 6)
            window.h_splitter.setSizes(list(split_sizes(total, profile.workbench_share)))
            window._sync_layout_buttons()

        # 3. Project Explorer sidebar
        esb = window.workbench.explorer_sidebar
        if bool(esb.isVisible()) != bool(profile.explorer_visible):
            esb.setVisible(bool(profile.explorer_visible))
            if profile.explorer_visible:
                esb.set_files(window._project_rel_files(), window.controller.tabs.active or "")

        # 4. Bottom panel
        bp = window.bottom_panel
        if bool(bp.isVisible()) and bool(bp.is_collapsed) != bool(profile.bottom_panel_collapsed):
            bp.set_collapsed(bool(profile.bottom_panel_collapsed))
        elif bool(bp.is_collapsed) != bool(profile.bottom_panel_collapsed):
            bp.set_collapsed(bool(profile.bottom_panel_collapsed))
        if not profile.bottom_panel_collapsed and hasattr(window, "_apply_bottom_panel_size"):
            window._apply_bottom_panel_size(profile.bottom_panel_size)

        # 5. Speaker notes drawer
        if bool(window.stage.btn_notes.isChecked()) != bool(profile.speaker_notes):
            window.stage.btn_notes.setChecked(bool(profile.speaker_notes))
    finally:
        window.setUpdatesEnabled(was_updates)

    elapsed = (time.perf_counter() - t0) * 1000.0
    if prev_pix is not None and elapsed < 110.0:
        motion.crossfade_widget(window.h_splitter, prev_pix, token="t-fast")
    return elapsed


def capture_current_profile(window, profile_id: str, label: str) -> WorkspaceProfile:
    """Snapshot the window's current workbench, layout, and panel state into a custom profile."""
    wb = window.workbench
    st = window.stage
    if st.isHidden() and not wb.isHidden():
        layout = "lab_only"
        share = 1.0
    elif wb.isHidden() and not st.isHidden():
        layout = "stage_only"
        share = 0.0
    else:
        layout = "split"
        sizes = window.h_splitter.sizes()
        total = sum(sizes)
        share = max(0.2, min(0.85, sizes[0] / total)) if total > 0 else 0.50

    bp_size = "compact"
    for key, btn in getattr(window.bottom_panel, "_size_buttons", {}).items():
        if btn.isChecked():
            bp_size = key
            break

    return WorkspaceProfile(
        id=profile_id,
        label=label,
        workbench=wb.mode.value,
        layout=layout,
        workbench_share=round(share, 3),
        explorer_visible=not wb.explorer_sidebar.isHidden(),
        bottom_panel_collapsed=bool(window.bottom_panel.is_collapsed),
        bottom_panel_size=bp_size,
        speaker_notes=bool(st.btn_notes.isChecked()),
        custom=True,
    )


class WorkspaceProfileCoordinator:
    """Connects WorkspaceProfilePicker to MainWindow and SettingsStore (B2)."""

    def __init__(self, window, picker: WorkspaceProfilePicker) -> None:
        self.window = window
        self.picker = picker
        picker.profile_selected.connect(self.apply_by_id)
        picker.save_requested.connect(self.prompt_and_save)
        picker.delete_requested.connect(self.delete_custom)
        self.sync_from_settings()

    def sync_from_settings(self) -> None:
        s = self.window.controller.settings
        profiles = all_profiles(s.get("view.custom_workspace_profiles"))
        active_id = str(s.get("view.active_workspace_profile") or "")
        self.picker.set_profiles(profiles, active_id)

    def apply_by_id(self, profile_id: str) -> float:
        s = self.window.controller.settings
        p = profile_by_id(profile_id, s.get("view.custom_workspace_profiles"))
        if p is None:
            return 0.0
        ms = apply_workspace_profile(self.window, p)
        s.set("view.active_workspace_profile", p.id)
        self.picker.set_active_id(p.id)
        return ms

    def save_current(self, name: str) -> Optional[WorkspaceProfile]:
        clean = name.strip()
        if not clean:
            return None
        s = self.window.controller.settings
        customs = deserialize_custom_profiles(s.get("view.custom_workspace_profiles"))
        pid = sanitize_profile_id(clean)
        prof = capture_current_profile(self.window, pid, clean)
        customs = [c for c in customs if c.id != pid]
        customs.append(prof)
        s.set("view.custom_workspace_profiles", serialize_custom_profiles(customs))
        s.set("view.active_workspace_profile", prof.id)
        self.sync_from_settings()
        return prof

    def prompt_and_save(self) -> Optional[WorkspaceProfile]:
        name, ok = QInputDialog.getText(
            self.window,
            "Save Workspace Arrangement",
            "Name for this arrangement:",
        )
        if not ok or not name.strip():
            return None
        prof = self.save_current(name)
        if prof is not None:
            self.window.toast.show_toast(f"Saved arrangement: {prof.label}")
        return prof

    def delete_custom(self, profile_id: str) -> None:
        s = self.window.controller.settings
        customs = [
            c for c in deserialize_custom_profiles(s.get("view.custom_workspace_profiles"))
            if c.id != profile_id
        ]
        s.set("view.custom_workspace_profiles", serialize_custom_profiles(customs))
        if str(s.get("view.active_workspace_profile") or "") == profile_id:
            s.set("view.active_workspace_profile", "")
        self.sync_from_settings()

