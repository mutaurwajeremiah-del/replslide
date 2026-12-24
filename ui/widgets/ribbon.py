"""v2.0 workspace chrome (spec 2.4): command row, ribbon card, File / Run / Help dropdowns.

Every control names a COMMAND_TABLE id from ``application.ribbon_map`` and calls the single
``invoke(cmd_id)`` callback the window gives it (``MainWindow.execute_command``). Enabled state,
disabled reasons and checked state are pushed in by ``WorkspaceChrome.sync`` from the same
command-state map that drives the keyboard router, so there is one code path per action.
"""

from __future__ import annotations

from pathlib import Path
import re
from typing import Callable, Mapping, Optional, Sequence

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from application import ribbon_map as rm
from application.projector_names import plain_name
from contracts.commands import COMMAND_BY_ID
from ui import chrome
from ui.labels import shell as shell_labels
from ui.widgets.shared_chrome import PopoverItem, RibbonCardShell, StudioPopover, motion_duration, token_qcolor

Invoke = Callable[[str], object]


def format_toolchain_chip(env: object, active_file: str = "") -> tuple[str, bool]:
    """Return ``(chip_text, ok)`` for the active C/C++ compiler or Python interpreter."""
    cc = getattr(env, "c_compiler", None)
    py = getattr(env, "python", None)
    c_ok = bool(cc and getattr(cc, "found", False))
    py_ok = bool(py and getattr(py, "found", False))

    c_label = ""
    if c_ok:
        raw_name = str(getattr(cc, "name", "") or "C compiler").strip()
        disp_name = {"gcc": "GCC", "clang": "Clang", "msvc": "MSVC"}.get(raw_name.lower(), raw_name)
        m = re.search(r"(\d+\.\d+)", str(getattr(cc, "version", "") or ""))
        ver = m.group(1) if m else ""
        c_label = " ".join(part for part in (disp_name, ver) if part)

    py_label = ""
    if py_ok:
        m = re.search(r"(\d+\.\d+)", str(getattr(py, "version", "") or ""))
        ver = m.group(1) if m else ""
        py_label = " ".join(part for part in ("Python", ver) if part)

    suffix = Path(active_file).suffix.lower() if active_file else ""
    if suffix == ".py":
        return (py_label, True) if py_ok else (shell_labels.NO_COMPILER_LABEL, False)
    if suffix == ".java":
        jdk = getattr(env, "jdk", None)
        if jdk and (getattr(jdk, "found", False) or getattr(jdk, "available", False)):
            m = re.search(r"(\d+)", str(getattr(jdk, "version", "") or ""))
            ver = m.group(1) if m else ""
            return (f"JDK {ver}".strip(), True)
        return (shell_labels.CHECKING_JDK_LABEL if jdk is None else shell_labels.NO_JDK_LABEL, False)
    if suffix in (".js", ".mjs", ".cjs"):
        node = getattr(env, "node", None)
        if node and (getattr(node, "found", False) or getattr(node, "available", False)):
            m = re.search(r"(\d+)", str(getattr(node, "version", "") or ""))
            ver = m.group(1) if m else ""
            return (f"Node {ver}".strip(), True)
        return (shell_labels.CHECKING_NODE_LABEL if node is None else shell_labels.NO_NODE_LABEL, False)
    if suffix in (".cpp", ".cc", ".cxx", ".hpp"):
        return (f"{c_label} · C++", True) if c_ok else (shell_labels.NO_COMPILER_LABEL, False)
    if suffix in (".c", ".h"):
        return (f"{c_label} · C", True) if c_ok else (shell_labels.NO_COMPILER_LABEL, False)

    if c_ok:
        return (f"{c_label} · C", True)
    if py_ok:
        return (py_label, True)
    return (shell_labels.NO_COMPILER_LABEL, False)


def format_projector_chip(descriptors: Sequence[object]) -> tuple[str, bool]:
    """Return ``(chip_text, connected)`` describing whether an external display is connected."""
    for desc in descriptors:
        if not getattr(desc, "is_primary", False):
            name = plain_name(str(getattr(desc, "name", "") or "External display").strip())
            return (f"Projector: {name}, connected", True)
    return (shell_labels.NO_PROJECTOR_LABEL, False)


def command_tooltip(cmd_id: str, label: str, shortcut: str, *, enabled: bool = True, reason: str = "") -> str:
    """Tooltip text: the label with its shortcut, or the reason a disabled control is greyed out."""
    base = f"{label} ({shortcut})" if shortcut else label
    if cmd_id in shell_labels.COMMAND_HELP:
        what = shell_labels.COMMAND_HELP[cmd_id]
        base = f"{base}\n{what[0].upper()}{what[1:]}"
    if not enabled and reason:
        return f"{base} — {reason}"
    return base


class RibbonButton(QToolButton):
    """One ribbon control bound to a command id (or a dropdown of command ids)."""

    def __init__(self, item: rm.RibbonItem, invoke: Invoke, parent: QWidget, *, shortcut: str = "") -> None:
        super().__init__(parent)
        self.item = item
        self.command_id = item.command_id
        self._invoke = invoke
        self._shortcut = shortcut
        self._label = item.label or (COMMAND_BY_ID[item.command_id].label if item.command_id in COMMAND_BY_ID else item.command_id)
        self._reason = ""
        self._last_tooltip: str = ""
        self.setText(self._label.replace("&", "&&"))
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(self._label)
        self.setCheckable(item.checkable)
        self.setProperty("ribbonSize", item.size)
        self.setObjectName("ribbonButtonLarge" if item.size == "large" else "ribbonButton")
        if item.icon:
            chrome.bind_icon(self, item.icon, role="muted", size=22 if item.size == "large" else 16)
        self._menu: Optional[QMenu] = None
        if item.children:
            self._menu = QMenu(self)
            self._menu.setObjectName("ribbonMenu")
            for child in item.children:
                spec = COMMAND_BY_ID.get(child.command_id)
                act = self._menu.addAction(child.label or (spec.label if spec else child.command_id))
                act.setData(child.command_id)
                act.triggered.connect(lambda _c=False, cid=child.command_id: self._invoke(cid))
            self.setMenu(self._menu)
            self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        else:
            self.clicked.connect(self._on_clicked)
        self.set_display("large" if item.size == "large" else item.size)
        self._refresh_tooltip()
        from ui.widgets.shared_chrome import install_press_feedback

        install_press_feedback(self)

    def _on_clicked(self) -> None:
        if self.isCheckable():
            # The real state comes back through sync(); don't let the click flip it on its own.
            self.setChecked(not self.isChecked())
        self._invoke(self.command_id)
        host = self.window().findChild(WorkspaceChrome)
        if host is not None and not self.item.checkable:
            host.close_overlay()

    def set_display(self, mode: str) -> None:
        """mode: 'large' (icon over label), 'small' (icon + label) or 'icon' (icon only)."""
        styles = {
            "large": Qt.ToolButtonStyle.ToolButtonTextUnderIcon,
            "small": Qt.ToolButtonStyle.ToolButtonTextBesideIcon,
            "icon": Qt.ToolButtonStyle.ToolButtonIconOnly,
        }
        if not self.item.icon:
            mode = "small"
        if self.property("display") == mode:
            return
        self.setToolButtonStyle(styles.get(mode, styles["small"]))
        self.setProperty("display", mode)
        if mode == "large":
            self.setMaximumWidth(16777215)
            self.setMaximumHeight(16777215)
            self.setMinimumSize(44, 44)
        elif mode == "icon":
            self.setFixedSize(24, 24)
        else:
            self.setMaximumWidth(16777215)
            self.setMinimumSize(24, 24)
            self.setFixedHeight(24)
        if self.item.icon:
            chrome.bind_icon(self, self.item.icon, role="muted", size=22 if mode == "large" else 16)
        self.setAccessibleName(self._label)
        self._refresh_tooltip()
        self.style().unpolish(self)
        self.style().polish(self)

    def set_shortcut_text(self, shortcut: str) -> None:
        self._shortcut = shortcut
        self._refresh_tooltip()

    def apply_state(self, *, enabled: bool, reason: str = "", checked: Optional[bool] = None) -> None:
        changed = (self.isEnabled() != enabled) or (self._reason != reason)
        if self.isEnabled() != enabled:
            self.setEnabled(enabled)
        self._reason = reason
        if checked is not None and self.isCheckable() and self.isChecked() != checked:
            self.blockSignals(True)
            self.setChecked(checked)
            self.blockSignals(False)
        if changed:
            self._refresh_tooltip()

    def _refresh_tooltip(self) -> None:
        tip = command_tooltip(self.command_id, self._label, self._shortcut, enabled=self.isEnabled(), reason=self._reason)
        if tip != self._last_tooltip:
            self.setToolTip(tip)
            self._last_tooltip = tip


class RibbonGroupWidget(QFrame):
    """A captioned group: large buttons side by side, small ones stacked three to a column."""

    def __init__(self, group: rm.RibbonGroup, invoke: Invoke, shortcuts: Mapping[str, str], parent: QWidget) -> None:
        super().__init__(parent)
        self.group = group
        self.setObjectName("ribbonGroup")
        self.setProperty("contextual", bool(group.contextual))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 2, 4, 0)
        lay.setSpacing(0)
        self.body = QWidget(self)
        self.grid = QGridLayout(self.body)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(3)
        self.grid.setVerticalSpacing(3)
        lay.addWidget(self.body, 1)
        self.caption = QLabel(group.caption, self)
        self.caption.setObjectName("ribbonGroupCaption")
        self.caption.setProperty("contextual", bool(group.contextual))
        self.caption.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom)
        lay.addWidget(self.caption)
        self.buttons: list[RibbonButton] = [
            RibbonButton(it, invoke, self.body, shortcut=shortcuts.get(it.command_id, "")) for it in group.items
        ]
        self._group_icon = {
            "annotation": "pen-tool", "spotlight": "spotlight", "whiteboard": "pen-tool",
            "notes": "notebook", "code": "code",
        }.get(group.contextual or "", "") or next((it.icon for it in group.items if it.icon), "chevron-down")
        # Office's last resort: the whole group folds into one button that drops its controls.
        self.collapse_btn = QToolButton(self)
        self.collapse_btn.setObjectName("ribbonButtonLarge")
        self.collapse_btn.setAutoRaise(True)
        self.collapse_btn.setMinimumSize(44, 44)
        self.collapse_btn.setText(group.caption)
        self.collapse_btn.setToolTip(f"Show the {group.caption} group")
        self.collapse_btn.setAccessibleName(f"{group.caption} group")
        self.collapse_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        chrome.bind_icon(self.collapse_btn, self._group_icon, role="muted", size=22)
        self.collapse_btn.clicked.connect(self._open_collapsed)
        self.collapse_btn.hide()
        lay.insertWidget(0, self.collapse_btn, 1)
        self._popup: Optional[QFrame] = None
        self._collapsed = False
        self._single = False
        self._compact = 0
        self._hosted: list[QWidget] = []
        self._buttons_replaced = False
        self._active_in_page = not bool(group.contextual)
        self._relayout()

    def host(self, widget: QWidget, *, replace_buttons: bool = False) -> None:
        """Put a pane's own controls (annotation, whiteboard, notes, code tools) in this group."""
        widget.setParent(self.body)
        # Hosted bodies keep their natural width: the fit pass drops labels elsewhere instead
        # of squeezing these controls until their text is cut.
        widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self._hosted.append(widget)
        if replace_buttons:
            self._buttons_replaced = True
            for b in self.buttons:
                b.hide()
        self._laid_out = False
        self._relayout()

    @property
    def hosted(self) -> list[QWidget]:
        return list(self._hosted)

    def set_caption(self, text: str) -> None:
        self.caption.setText(text)
        self.collapse_btn.setText(text)
        self.collapse_btn.setToolTip(f"Show the {text} group")
        self.collapse_btn.setAccessibleName(f"{text} group")

    def populate_more_menu(self, menu: QMenu) -> None:
        """Add all commands and hosted actions in this group into a submenu under ``menu``."""
        sub = menu.addMenu(self.caption.text())
        sub.setObjectName("ribbonMenu")
        if not self._buttons_replaced:
            for b in self.buttons:
                if b._menu is not None:
                    child_sub = sub.addMenu(b._label)
                    child_sub.setObjectName("ribbonMenu")
                    for act in b._menu.actions():
                        cloned = child_sub.addAction(act.text())
                        cloned.setEnabled(act.isEnabled())
                        cloned.setCheckable(act.isCheckable())
                        cloned.setChecked(act.isChecked())
                        cloned.setToolTip(act.toolTip())
                        cloned.triggered.connect(act.trigger)
                else:
                    act = sub.addAction(b._label)
                    if not b.icon().isNull():
                        act.setIcon(b.icon())
                    act.setEnabled(b.isEnabled())
                    act.setCheckable(b.isCheckable())
                    act.setChecked(b.isChecked())
                    act.setToolTip(b.toolTip())
                    act.setData(b.command_id)
                    act.triggered.connect(b.click)
        for hw in self._hosted:
            for btn in hw.findChildren(QToolButton) + hw.findChildren(QPushButton):
                if btn.isHidden():
                    continue
                lbl = (btn.text() or btn.accessibleName() or btn.toolTip() or "Action").replace("&&", "&")
                act = sub.addAction(lbl)
                if not btn.icon().isNull():
                    act.setIcon(btn.icon())
                act.setEnabled(btn.isEnabled())
                act.setCheckable(btn.isCheckable())
                act.setChecked(btn.isChecked())
                act.setToolTip(btn.toolTip())
                act.triggered.connect(btn.click)

    # -- collapsed (folded) group -------------------------------------------------------------

    @property
    def collapsed(self) -> bool:
        return self._collapsed

    def set_collapsed(self, collapsed: bool) -> None:
        if collapsed == self._collapsed:
            return
        self._collapsed = collapsed
        if not collapsed and self._popup is not None:
            self._popup.close()
        self.body.setVisible(not collapsed)
        self.collapse_btn.setVisible(collapsed)
        self.caption.setVisible(not collapsed and not self._single)
        self.updateGeometry()

    def _open_collapsed(self) -> None:
        popup = QFrame(self, Qt.WindowType.Popup)
        popup.setObjectName("ribbonGroupPopup")
        pl = QVBoxLayout(popup)
        pl.setContentsMargins(8, 8, 8, 4)
        pl.setSpacing(2)
        pl.addWidget(self.body)
        cap = QLabel(self.caption.text(), popup)
        cap.setObjectName("ribbonGroupCaption")
        cap.setProperty("contextual", bool(self.group.contextual))
        cap.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        pl.addWidget(cap)
        self.body.show()
        self._popup = popup
        popup.installEventFilter(self)
        popup.adjustSize()
        pos = self.collapse_btn.mapToGlobal(QPoint(0, self.collapse_btn.height()))
        popup.move(pos)
        screen = self.collapse_btn.screen()
        if screen is not None:
            geo = screen.availableGeometry()
            pos.setX(max(geo.left(), min(pos.x(), geo.right() - popup.width())))
        popup.move(pos)
        popup.show()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self._popup and event.type() == QEvent.Type.Hide:
            # Give the controls back to the group (still folded until there's room again).
            self.layout().insertWidget(1, self.body, 1)
            self.body.setVisible(not self._collapsed)
            self._popup = None
            obj.deleteLater()
        return super().eventFilter(obj, event)

    def set_single_line(self, single: bool) -> None:
        if single == self._single and hasattr(self, "_laid_out"):
            return
        self._laid_out = True
        self._single = single
        self.caption.setVisible(not single and not self._collapsed)
        self._relayout()

    def set_compact(self, level: int) -> None:
        """0 = full labels; 1 = small buttons icon-only; 2 = large buttons drop to small icons too."""
        if level == self._compact:
            return
        self._compact = level
        self._relayout()

    def _relayout(self) -> None:
        while self.grid.count():
            self.grid.takeAt(0)
        col = 0
        row = 0
        for b in ([] if self._buttons_replaced else self.buttons):
            large = b.item.size == "large"
            if self._single:
                b.set_display("icon" if (self._compact >= 1 and not large) or self._compact >= 2 else "small")
                self.grid.addWidget(b, 0, col)
                col += 1
                continue
            if large:
                if row:
                    col += 1
                    row = 0
                b.set_display("icon" if self._compact >= 2 else "large")
                self.grid.addWidget(b, 0, col, 3, 1)
                col += 1
                continue
            b.set_display("icon" if self._compact >= 1 or b.item.size == "icon" else "small")
            self.grid.addWidget(b, row, col)
            row += 1
            if row == 3:
                row = 0
                col += 1
        if row:
            col += 1
        for w in self._hosted:
            compact = getattr(w, "set_compact_labels", None)
            if callable(compact):
                compact(self._compact >= 1)
            self.grid.addWidget(w, 0, col, 1 if self._single else 3, 1, Qt.AlignmentFlag.AlignVCenter)
            col += 1
        self.grid.invalidate()
        self.layout().invalidate()
        self.body.updateGeometry()


class RibbonTabPage(QWidget):
    """One tab's groups in a row; contextual groups sit at the right end and show only in their mode."""

    def __init__(self, tab: rm.RibbonTab, invoke: Invoke, shortcuts: Mapping[str, str], parent: QWidget) -> None:
        super().__init__(parent)
        self.tab = tab
        self.setObjectName("ribbonTabPage")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 4, 28, 2)
        lay.setSpacing(4)
        self.groups: dict[str, RibbonGroupWidget] = {}
        self._dividers: dict[str, QFrame] = {}
        self._norm_dividers: list[tuple[str, QFrame]] = []
        normal = [g for g in tab.groups if not g.contextual]
        contextual = [g for g in tab.groups if g.contextual]
        for i, g in enumerate(normal):
            if i:
                d = self._divider()
                self._norm_dividers.append((g.id, d))
                lay.addWidget(d)
            self.groups[g.id] = RibbonGroupWidget(g, invoke, shortcuts, self)
            lay.addWidget(self.groups[g.id])
        lay.addStretch(1)
        for g in contextual:
            d = self._divider()
            self._dividers[g.id] = d
            lay.addWidget(d)
            w = RibbonGroupWidget(g, invoke, shortcuts, self)
            self.groups[g.id] = w
            lay.addWidget(w)
            w.hide()
            d.hide()
        self.btn_more = QToolButton(self)
        self.btn_more.setObjectName("ribbonMoreButton")
        self.btn_more.setText("More")
        self.btn_more.setAutoRaise(True)
        self.btn_more.setMinimumSize(44, 44)
        self.btn_more.setAccessibleName("More commands")
        self.btn_more.setToolTip("More ribbon commands")
        self.btn_more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        chrome.bind_icon(self.btn_more, "chevron-down", role="muted", size=20)
        self._more_menu = QMenu(self.btn_more)
        self._more_menu.setObjectName("ribbonMenu")
        self._more_popover: Optional[StudioPopover] = None
        self.btn_more.clicked.connect(self.show_more_popover)
        self.btn_more.hide()
        lay.addWidget(self.btn_more, 0, Qt.AlignmentFlag.AlignVCenter)
        self._overflowed_groups: list[RibbonGroupWidget] = []
        self._single = False
        self._last_fit_key: Optional[tuple] = None
        self._roving_widget: Optional[QWidget] = None
        self._sync_toolbar_nav()

    def _actions_to_popover_items(self, menu: QMenu) -> list[Optional[PopoverItem]]:
        items: list[Optional[PopoverItem]] = []
        for act in menu.actions():
            if act.isSeparator():
                items.append(None)
                continue
            sub = act.menu()
            label = act.text().replace("&&", "&")
            if sub is not None:
                items.append(
                    PopoverItem(
                        label,
                        enabled=act.isEnabled(),
                        submenu_items=self._actions_to_popover_items(sub),
                    )
                )
            else:
                items.append(
                    PopoverItem(
                        label,
                        description=act.toolTip(),
                        enabled=act.isEnabled(),
                        checkable=act.isCheckable(),
                        checked=act.isChecked(),
                        on_trigger=act.trigger,
                    )
                )
        return items

    def show_more_popover(self) -> StudioPopover:
        if self._more_popover is not None:
            self._more_popover.close_popover(restore_focus=False, animate=False)
            self._more_popover.deleteLater()
        pop = StudioPopover(self.window(), anchor=self.btn_more, min_width=220, max_width=340)
        pop.setObjectName("ribbonMorePopover")
        pop.set_items(self._actions_to_popover_items(self._more_menu))
        pop.popup_beside(self.btn_more, side="below")
        self._more_popover = pop
        return pop

    def invalidate_fit_cache(self) -> None:
        self._last_fit_key = None
        self._sync_toolbar_nav()

    def focusable_controls(self) -> list[QWidget]:
        """Visible enabled interactive controls inside this ribbon toolbar page."""
        out: list[QWidget] = []
        for g in self.groups.values():
            if not g._active_in_page or g.isHidden():
                continue
            if g.collapsed:
                if g.collapse_btn.isVisible() and g.collapse_btn.isEnabled():
                    out.append(g.collapse_btn)
                continue
            if not g._buttons_replaced:
                for b in g.buttons:
                    if b.isVisible() and b.isEnabled():
                        out.append(b)
            for hw in g._hosted:
                if hw.isHidden():
                    continue
                for child in hw.findChildren(QWidget):
                    if isinstance(child, (QToolButton, QPushButton)) and child.isVisible() and child.isEnabled():
                        out.append(child)
        if not self.btn_more.isHidden() and self.btn_more.isEnabled():
            out.append(self.btn_more)
        return out

    def _sync_toolbar_nav(self) -> None:
        """Maintain W3C APG roving tabindex: exactly one visible control accepts Tab."""
        controls = self.focusable_controls()
        if not controls:
            return
        if self._roving_widget not in controls:
            self._roving_widget = controls[0]
        for w in controls:
            policy = Qt.FocusPolicy.TabFocus if w is self._roving_widget else Qt.FocusPolicy.ClickFocus
            if w.focusPolicy() != policy:
                w.setFocusPolicy(policy)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        """W3C APG toolbar arrow navigation: Left/Right/Home/End move inside; Tab leaves."""
        key = event.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Home, Qt.Key.Key_End):
            controls = self.focusable_controls()
            fw = QApplication.focusWidget()
            if fw in controls:
                if key == Qt.Key.Key_Home:
                    target = controls[0]
                elif key == Qt.Key.Key_End:
                    target = controls[-1]
                else:
                    step = 1 if key in (Qt.Key.Key_Right, Qt.Key.Key_Down) else -1
                    target = controls[(controls.index(fw) + step) % len(controls)]
                self._roving_widget = target
                self._sync_toolbar_nav()
                target.setFocus(Qt.FocusReason.TabFocusReason)
                event.accept()
                return
        super().keyPressEvent(event)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.FontChange,
            QEvent.Type.StyleChange,
            QEvent.Type.ApplicationFontChange,
            QEvent.Type.PaletteChange,
        ):
            self._last_fit_key = None

    def _divider(self) -> QFrame:
        d = QFrame(self)
        d.setObjectName("ribbonDivider")
        d.setFixedWidth(1)
        d.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        return d

    def buttons(self) -> list[RibbonButton]:
        return [b for g in self.groups.values() for b in g.buttons]

    def set_contextual(self, active: Mapping[str, str]) -> None:
        """``active`` maps a mode key to the caption to show (e.g. 'annotation' -> 'Annotation · Stage')."""
        for gid, w in self.groups.items():
            mode = w.group.contextual
            if not mode:
                continue
            on = mode in active
            w._active_in_page = on
            w.setVisible(on)
            self._dividers[gid].setVisible(on)
            if on:
                if w.group.id.startswith("ctx_whiteboard"):
                    w.set_caption(w.group.caption)
                else:
                    w.set_caption(active[mode] or w.group.caption)
        self.fit(force=True)

    def set_single_line(self, single: bool) -> None:
        self._single = single
        self.btn_more.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon if single else Qt.ToolButtonStyle.ToolButtonTextUnderIcon
        )
        if single:
            self.btn_more.setMinimumSize(24, 24)
            self.btn_more.setFixedHeight(24)
        else:
            self.btn_more.setMaximumHeight(16777215)
            self.btn_more.setMinimumSize(44, 44)
        for g in self.groups.values():
            g.set_single_line(single)
        self.fit()

    def _sync_dividers(self) -> None:
        first_seen = False
        for g in self.groups.values():
            if not g.group.contextual and not g.isHidden():
                first_seen = True
                break
        shown_first = False
        for gid, d in self._norm_dividers:
            g = self.groups[gid]
            vis = not g.isHidden() and first_seen
            if not shown_first:
                # Find whether an earlier normal group is visible before this divider
                prev_vis = False
                for og in self.groups.values():
                    if og.group.id == gid:
                        break
                    if not og.group.contextual and not og.isHidden():
                        prev_vis = True
                        break
                d.setVisible(vis and prev_vis)
                if d.isVisible():
                    shown_first = True
            else:
                d.setVisible(vis)
        for gid, d in self._dividers.items():
            d.setVisible(not self.groups[gid].isHidden())

    def fit(self, *, force: bool = False) -> None:
        """Shrink lowest-priority groups first: large -> small/icon -> collapsed -> More menu."""
        host = self.parentWidget()
        avail = host.width() if host is not None else self.width()  # stacked pages may lag behind
        if avail <= 200:
            win = self.window()
            if win is not None and win.width() > 200:
                avail = max(avail, win.width() - 32)
        if avail <= 0:
            return
        fit_key = (
            avail,
            self._single,
            tuple(
                (
                    gid,
                    g._active_in_page,
                    g.caption.text(),
                    tuple((id(w), not w.isHidden()) for w in g.hosted),
                )
                for gid, g in self.groups.items()
            ),
        )
        if not force and fit_key == self._last_fit_key:
            return
        self._last_fit_key = fit_key

        groups = [g for g in self.groups.values() if g._active_in_page]
        self._overflowed_groups = []
        self._more_menu.clear()
        self.btn_more.hide()
        for g in groups:
            g.setVisible(True)
            g.set_compact(0)
            g.set_collapsed(False)
        self._sync_dividers()
        if self.needed_width() <= avail:
            self._sync_toolbar_nav()
            return

        # Lowest priority collapses first; ties break right-to-left.
        shrink_order = [
            g for _idx, g in sorted(
                enumerate(groups),
                key=lambda pair: (pair[1].group.priority, -pair[0]),
            )
        ]

        # Stage 1 & 2: small buttons -> icon-only, then large buttons -> small icon-only.
        for level in (1, 2):
            for g in shrink_order:
                g.set_compact(level)
                if self.needed_width() <= avail:
                    self._sync_toolbar_nav()
                    return

        # Stage 3: fold lowest-priority groups into single collapse buttons.
        for g in shrink_order:
            g.set_collapsed(True)
            if self.needed_width() <= avail:
                self._sync_toolbar_nav()
                return

        # Stage 4: move lowest-priority collapsed groups into the "More" overflow menu.
        self.btn_more.show()
        for g in shrink_order:
            if self.needed_width() <= avail:
                break
            g.setVisible(False)
            self._overflowed_groups.append(g)
            self._sync_dividers()
        if self._overflowed_groups:
            by_order = [g for g in groups if g in self._overflowed_groups]
            for g in by_order:
                g.populate_more_menu(self._more_menu)
        else:
            self.btn_more.hide()
        self._sync_toolbar_nav()

    def needed_width(self) -> int:
        """Sum the visible groups' fresh size hints (the row layout caches stale ones)."""
        lay = self.layout()
        m = lay.contentsMargins()
        shown = [g for g in self.groups.values() if not g.isHidden()]
        dividers = sum(1 for d in self.findChildren(QFrame, "ribbonDivider") if not d.isHidden())
        widths = sum(g.sizeHint().width() for g in shown)
        more_w = self.btn_more.sizeHint().width() if not self.btn_more.isHidden() else 0
        count = len(shown) + dividers + (1 if more_w else 0)
        return widths + more_w + dividers + lay.spacing() * count + m.left() + m.right()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.fit()


def regrid_strip(strip: QWidget, *, rows: int = 2, parent: Optional[QWidget] = None) -> QWidget:
    """Move a horizontal tool strip's widgets into a compact grid for a ribbon group.

    The widgets keep their objects, signals and attribute names; only their parent changes.
    Dividers and stretches are dropped; the order reads left to right, row by row.
    """
    lay = strip.layout()
    widgets: list[tuple[QWidget, bool]] = []
    while lay is not None and lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w is None:
            continue
        if w.objectName() in ("divider", "vDivider") or (isinstance(w, QFrame) and w.frameShape() == QFrame.Shape.VLine):
            w.hide()
            continue
        if isinstance(w, QFrame) and w.maximumWidth() <= 2:
            w.hide()
            continue
        widgets.append((w, w.isHidden()))
    host = QWidget(parent)
    host.setObjectName("ribbonHostedStrip")
    grid = QGridLayout(host)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(2)
    grid.setVerticalSpacing(2)
    per_row = max(1, -(-len(widgets) // max(1, rows)))
    for i, (w, was_hidden) in enumerate(widgets):
        w.setParent(host)
        w.setVisible(not was_hidden)
        grid.addWidget(w, i // per_row, i % per_row)
    strip.hide()
    return host


class _TabLabel(QToolButton):
    double_clicked = Signal()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self.double_clicked.emit()
        event.accept()


class CommandRow(QFrame):
    """File · Run ▾ · Home | Edit & View | Presentation | Tools · project name · Present · ?"""

    tab_clicked = Signal(str)
    tab_double_clicked = Signal(str)

    def __init__(self, invoke: Invoke, parent: QWidget, *, height: int = 50) -> None:
        super().__init__(parent)
        self.setObjectName("commandRow")
        self.setFixedHeight(height)
        self._invoke = invoke
        btn_h = max(36, height - 10)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 5, 8, 5)
        lay.setSpacing(3)

        self.btn_file = QToolButton(self)
        self.btn_file.setObjectName("commandRowFile")
        self.btn_file.setText("File")
        self.btn_file.setFixedHeight(btn_h)
        self.btn_file.setAccessibleName("File menu")
        self.btn_file.setToolTip("File")
        lay.addWidget(self.btn_file, 0, Qt.AlignmentFlag.AlignVCenter)

        run_box = QFrame(self)
        run_box.setObjectName("runSplit")
        run_box.setFixedHeight(btn_h)
        rl = QHBoxLayout(run_box)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        self._run_shortcut = "Ctrl+F5"
        self._present_shortcut = "F5"
        self._presenting = False
        self.btn_run = QToolButton(run_box)
        self.btn_run.setObjectName("runSplitMain")
        self.btn_run.setText(f"{shell_labels.RUN_PROGRAM_LABEL} ({self._run_shortcut})")
        self.btn_run.setFixedHeight(btn_h - 2)
        self.btn_run.setAccessibleName(shell_labels.RUN_PROGRAM_LABEL)
        self.btn_run.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        chrome.bind_icon(self.btn_run, "play", role="success", size=14)
        self._run_active = False
        self.btn_run.clicked.connect(lambda: self._invoke("run.stop" if self._run_active else "run.run"))
        self.btn_run_menu = QToolButton(run_box)
        self.btn_run_menu.setObjectName("runSplitChevron")
        self.btn_run_menu.setFixedHeight(btn_h - 2)
        self.btn_run_menu.setMinimumWidth(26)
        self.btn_run_menu.setAccessibleName("Run options")
        self.btn_run_menu.setToolTip("Run options")
        chrome.bind_icon(self.btn_run_menu, "chevron-down", size=12)
        rl.addWidget(self.btn_run, 0, Qt.AlignmentFlag.AlignVCenter)
        rl.addWidget(self.btn_run_menu, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(run_box, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addSpacing(8)

        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.tab_buttons: dict[str, _TabLabel] = {}
        for tab in rm.TABS:
            b = _TabLabel(self)
            b.setObjectName("ribbonTab")
            b.setText(tab.label.replace("&", "&&"))
            b.setFixedHeight(btn_h)
            b.setCheckable(True)
            b.setAccessibleName(f"{tab.label} ribbon tab")
            b.setToolTip(f"{tab.label} (double-click to pin or collapse the ribbon · Ctrl+F1)")
            b.clicked.connect(lambda _c=False, t=tab.id: self.tab_clicked.emit(t))
            b.double_clicked.connect(lambda t=tab.id: self.tab_double_clicked.emit(t))
            self.tab_group.addButton(b)
            self.tab_buttons[tab.id] = b
            lay.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addStretch(1)

        self.lbl_project = QLabel("", self)
        self.lbl_project.setObjectName("commandRowProject")
        self.lbl_project.hide()  # Project name is displayed beside LAB / Code

        self.btn_command_palette = QToolButton(self)
        self.btn_command_palette.setObjectName("outlineButton")
        self._palette_full_text = "Search files, commands, slides and tools… (Alt+Q)"
        self.btn_command_palette.setText(self._palette_full_text)
        self.btn_command_palette.setFixedHeight(btn_h)
        self.btn_command_palette.setMinimumWidth(98)
        self.btn_command_palette.setMaximumWidth(340)
        self.btn_command_palette.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_command_palette.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        chrome.bind_icon(self.btn_command_palette, "search", size=13)
        self.btn_command_palette.setAccessibleName("Open Command Palette")
        self.btn_command_palette.setToolTip("Search files, commands, slides and tools… (Alt+Q)")
        self.btn_command_palette.clicked.connect(lambda: self._invoke("view.command_palette"))
        lay.addWidget(self.btn_command_palette, 1, Qt.AlignmentFlag.AlignVCenter)
        lay.addStretch(0)

        self.btn_present = QPushButton(f"{shell_labels.PRESENT_LESSON_LABEL} ({self._present_shortcut})", self)
        self.btn_present.setObjectName("primaryButton")
        self.btn_present.setFixedHeight(btn_h)
        self.btn_present.setToolTip("Start slide show from the current slide (F5) · End with Esc")
        self.btn_present.setAccessibleName(shell_labels.PRESENT_LESSON_LABEL)
        self.btn_present.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        chrome.decorate(self.btn_present, "presentation", role="on-accent")
        lay.addWidget(self.btn_present, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addSpacing(4)

        self.btn_help = QToolButton(self)
        self.btn_help.setObjectName("commandRowHelp")
        self.btn_help.setFixedSize(btn_h, btn_h)
        self.btn_help.setAccessibleName("Help menu")
        self.btn_help.setToolTip("Help")
        chrome.bind_icon(self.btn_help, "help-circle", size=16)
        lay.addWidget(self.btn_help, 0, Qt.AlignmentFlag.AlignVCenter)
        from ui.widgets.shared_chrome import install_press_feedback

        for _b in (self.btn_file, self.btn_run, self.btn_run_menu, self.btn_present, self.btn_help):
            install_press_feedback(_b)

    def set_run_label(self, shortcut: str) -> None:
        self._run_shortcut = shortcut.strip()
        text = f"{shell_labels.RUN_PROGRAM_LABEL} ({self._run_shortcut})" if self._run_shortcut else shell_labels.RUN_PROGRAM_LABEL
        self.btn_run.setText(text)
        self.btn_run.setAccessibleName(shell_labels.RUN_PROGRAM_LABEL)

    def set_run_active(self, running: bool) -> None:
        from ui import motion

        prev = getattr(self, "_run_active", False)
        now = bool(running)
        if now == prev:
            return
        self._run_active = now
        motion.animate_icon_swap(
            self.btn_run,
            "square" if now else "play",
            role="error" if now else "success",
            size=14,
        )

    def set_present_label(self, running: bool, shortcut: Optional[str] = None) -> None:
        self._presenting = bool(running)
        if shortcut is not None:
            self._present_shortcut = shortcut.strip()
        if self._presenting:
            self.btn_present.setText("End Show")
            self.btn_present.setAccessibleName("End slide show")
        else:
            text = (
                f"{shell_labels.PRESENT_LESSON_LABEL} ({self._present_shortcut})"
                if self._present_shortcut
                else shell_labels.PRESENT_LESSON_LABEL
            )
            self.btn_present.setText(text)
            self.btn_present.setAccessibleName(shell_labels.PRESENT_LESSON_LABEL)

    def focusable_order(self) -> list[QWidget]:
        return [
            self.btn_file,
            self.btn_run,
            *self.tab_buttons.values(),
            self.btn_command_palette,
            self.btn_present,
            self.btn_help,
        ]

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_palette_text()

    def _fit_palette_text(self) -> None:
        """The longest wording that fits; Qt would cut a long one in the middle ("co…ands")."""
        btn = self.btn_command_palette
        fm = btn.fontMetrics()
        around = btn.sizeHint().width() - fm.horizontalAdvance(btn.text())  # icon, gap and padding
        avail = btn.width() - around
        texts = (self._palette_full_text, "Search files and commands (Alt+Q)", "Search (Alt+Q)", "Search")
        fitting = next((t for t in texts if fm.horizontalAdvance(t) <= avail), texts[-1])
        if btn.text() != fitting:
            btn.setText(fitting)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        """Left/Right move between the command row's controls once F10 has put focus here."""
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            order = self.focusable_order()
            fw = QApplication.focusWidget()
            if fw in order:
                step = 1 if event.key() == Qt.Key.Key_Right else -1
                order[(order.index(fw) + step) % len(order)].setFocus(Qt.FocusReason.TabFocusReason)
                event.accept()
                return
        super().keyPressEvent(event)


class _OpaqueRibbonStack(QStackedWidget):
    """Opaque interior stack so switching ribbon tabs in overlay mode does not repaint the window underneath."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(event.rect(), token_qcolor("surface-elevated", chrome.current_colors()))
        painter.end()


class WorkspaceChrome(QWidget):
    """Command row + floating ribbon card, with Office's ribbon display options."""

    display_changed = Signal(str, str)  # layout ("classic"/"single"), show ("always"/"tabs_only"/"auto")
    shown_tab_changed = Signal(str)

    def __init__(
        self,
        invoke: Invoke,
        parent: QWidget,
        *,
        shortcuts: Optional[Mapping[str, str]] = None,
        sizes: Optional[Mapping[str, int]] = None,
        overlay_host: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("workspaceChrome")
        sizes = dict(sizes or {})
        self._invoke = invoke
        self._shortcuts = dict(shortcuts or {})
        self._threshold = int(sizes.get("ribbon_auto_min_height", 860))
        self._overlay_host = overlay_host or parent
        self._layout_mode = rm.LAYOUT_CLASSIC
        self._show_mode = rm.SHOW_AUTO
        self._content_height = 10_000
        self._pinned = True
        self._overlay_open = False
        self._current_tab = "home"
        self._recent_provider: Callable[[], Sequence[tuple[str, Callable[[], None]]]] = lambda: ()
        self._toolchain_provider: Callable[[], str] = lambda: ""
        self._toolchain_tooltip_provider: Callable[[], str] = lambda: ""
        self._trash_handler: Callable[[], None] = lambda: None
        self._trash_enabled = False
        self._trash_reason = ""
        self._theme_handler: Callable[[], None] = lambda: None
        self._enablement: dict[str, tuple[bool, str]] = {}
        self._app_filter = False
        self._anim: Optional[QVariantAnimation] = None
        self.popover: Optional[StudioPopover] = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.command_row = CommandRow(invoke, self, height=int(sizes.get("command_row", 50)))
        lay.addWidget(self.command_row)

        self.utility_row = QFrame(self)
        self.utility_row.setObjectName("utilityRow")
        self.utility_row.setFixedHeight(30)
        ul = QHBoxLayout(self.utility_row)
        ul.setContentsMargins(10, 2, 10, 2)
        ul.setSpacing(8)
        self._utility_left = QHBoxLayout()
        self._utility_left.setContentsMargins(0, 0, 0, 0)
        self._utility_left.setSpacing(6)
        self._utility_right = QHBoxLayout()
        self._utility_right.setContentsMargins(0, 0, 0, 0)
        self._utility_right.setSpacing(8)
        ul.addLayout(self._utility_left)
        ul.addStretch(1)
        ul.addLayout(self._utility_right)
        self.utility_row.hide()
        lay.addWidget(self.utility_row)

        self.btn_toolchain_chip = QToolButton(self.utility_row)
        self.btn_toolchain_chip.setObjectName("chip")
        self.btn_toolchain_chip.setAutoRaise(True)
        self.btn_toolchain_chip.setFixedHeight(24)
        self.btn_toolchain_chip.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_toolchain_chip.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.btn_toolchain_chip.setText(shell_labels.NO_COMPILER_LABEL)
        self.btn_toolchain_chip.setAccessibleName("Active compiler or interpreter")
        self.btn_toolchain_chip.setToolTip("Select C/C++ compiler or Python interpreter")
        chrome.bind_icon(self.btn_toolchain_chip, "cpu", size=12)
        self.btn_toolchain_chip.clicked.connect(lambda: self._invoke("run.select_toolchain"))
        self.mount_utility_right(self.btn_toolchain_chip)

        self.lbl_projector_chip = QLabel(shell_labels.NO_PROJECTOR_LABEL, self.utility_row)
        self.lbl_projector_chip.setObjectName("chip")
        self.lbl_projector_chip.setFixedHeight(24)
        self.lbl_projector_chip.setAccessibleName("Projector connection status")
        self.lbl_projector_chip.setToolTip("External display / projector status")
        self.mount_utility_right(self.lbl_projector_chip)

        self.card_holder = QWidget(self)
        self.card_holder.setObjectName("ribbonCardHolder")
        hl = QVBoxLayout(self.card_holder)
        hl.setContentsMargins(8, 0, 8, 6)
        hl.setSpacing(0)
        self.card = RibbonCardShell(
            self.card_holder,
            classic_height=int(sizes.get("ribbon_classic", 92)),
            single_height=int(sizes.get("ribbon_single", 40)),
        )
        cl = QVBoxLayout(self.card)
        cl.setContentsMargins(8, 2, 8, 2)
        cl.setSpacing(0)
        self.stack = _OpaqueRibbonStack(self.card)
        cl.addWidget(self.stack)
        self.pages: dict[str, RibbonTabPage] = {}
        for tab in rm.TABS:
            page = RibbonTabPage(tab, invoke, self._shortcuts, self.stack)
            self.pages[tab.id] = page
            self.stack.addWidget(page)

        self.classroom_pause_predict_slot = QWidget(self.pages["classroom"].groups["interactive"].body)
        self.classroom_pause_predict_slot.setObjectName("classroomPausePredictSlot")
        pp_lay = QHBoxLayout(self.classroom_pause_predict_slot)
        pp_lay.setContentsMargins(0, 0, 0, 0)
        pp_lay.setSpacing(2)
        self._pause_predict_placeholder = QToolButton(self.classroom_pause_predict_slot)
        self._pause_predict_placeholder.setObjectName("ribbonButtonLarge")
        self._pause_predict_placeholder.setAutoRaise(True)
        self._pause_predict_placeholder.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self._pause_predict_placeholder.setText(shell_labels.PAUSE_AND_PREDICT_LABEL.replace("&", "&&"))
        self._pause_predict_placeholder.setAccessibleName(shell_labels.PAUSE_AND_PREDICT_LABEL)
        self._pause_predict_placeholder.setToolTip("Pause & Predict — added by Lane A")
        self._pause_predict_placeholder.setEnabled(False)
        chrome.bind_icon(self._pause_predict_placeholder, "timer", role="muted", size=20)
        pp_lay.addWidget(self._pause_predict_placeholder)
        self.host_in_group("classroom", "interactive", self.classroom_pause_predict_slot)

        hl.addWidget(self.card)
        lay.addWidget(self.card_holder)

        self.btn_display = QToolButton(self.card)
        self.btn_display.setObjectName("ribbonDisplayChevron")
        self.btn_display.setAccessibleName("Ribbon display options")
        self.btn_display.setToolTip("Ribbon display options")
        self.btn_display.setAutoRaise(True)
        chrome.bind_icon(self.btn_display, "chevron-down", size=12)
        self.btn_display.setFixedSize(24, 24)
        self.btn_display.clicked.connect(self.show_display_options)
        self.card.installEventFilter(self)

        row = self.command_row
        row.tab_clicked.connect(self._on_tab_clicked)
        row.tab_double_clicked.connect(lambda _t: self.toggle_pinned())
        row.btn_file.clicked.connect(self.show_file_menu)
        row.btn_run_menu.clicked.connect(self.show_run_menu)
        row.btn_help.clicked.connect(self.show_help_menu)
        row.tab_buttons["home"].setChecked(True)
        self._apply()

    # -- wiring from the window ------------------------------------------------------------

    def set_providers(
        self,
        *,
        recents: Optional[Callable[[], Sequence[tuple[str, Callable[[], None]]]]] = None,
        toolchain: Optional[Callable[[], str]] = None,
        toolchain_tooltip: Optional[Callable[[], str]] = None,
        trash: Optional[Callable[[], None]] = None,
        theme: Optional[Callable[[], None]] = None,
    ) -> None:
        if recents is not None:
            self._recent_provider = recents
        if toolchain is not None:
            self._toolchain_provider = toolchain
        if toolchain_tooltip is not None:
            self._toolchain_tooltip_provider = toolchain_tooltip
        if trash is not None:
            self._trash_handler = trash
        if theme is not None:
            self._theme_handler = theme
        for b in self.all_buttons():
            if b.command_id == rm.SPECIAL_THEME:
                try:
                    b.clicked.disconnect()
                except (RuntimeError, TypeError):
                    pass
                b.clicked.connect(lambda: self._theme_handler())

    def set_shortcuts(self, shortcuts: Mapping[str, str]) -> None:
        self._shortcuts = dict(shortcuts)
        for b in self.all_buttons():
            b.set_shortcut_text(self._shortcuts.get(b.command_id, ""))
        run_sc = self._shortcuts.get("run.run", "Ctrl+F5")
        present_sc = self._shortcuts.get("present.start", "F5")
        if not getattr(self, "_key_tips_on", False):
            self.command_row.set_run_label(run_sc)
            self.command_row.set_present_label(self.command_row._presenting, present_sc)
        self.command_row.btn_run.setToolTip(
            command_tooltip("run.run", shell_labels.RUN_PROGRAM_LABEL, run_sc)
        )

    def set_toolchain_chip(self, text: str, ok: bool, tooltip: str = "") -> None:
        """Update the live compiler/interpreter status chip on the utility row."""
        obj = "chipSuccess" if ok else "chipWarning"
        if self.btn_toolchain_chip.text() != text:
            self.btn_toolchain_chip.setText(text)
        self.btn_toolchain_chip.setToolTip(tooltip or f"{text} — click to change compiler or interpreter")
        chrome.bind_icon(
            self.btn_toolchain_chip,
            "check" if ok else "alert-triangle",
            role="success" if ok else "warning",
            size=12,
        )
        if self.btn_toolchain_chip.objectName() != obj:
            self.btn_toolchain_chip.setObjectName(obj)
            self.btn_toolchain_chip.style().unpolish(self.btn_toolchain_chip)
            self.btn_toolchain_chip.style().polish(self.btn_toolchain_chip)
            self.btn_toolchain_chip.update()

    def set_projector_chip(self, text: str, connected: bool, tooltip: str = "") -> None:
        """Update the live projector connection chip on the utility row."""
        obj = "chipLive" if connected else "chip"
        if self.lbl_projector_chip.text() != text:
            self.lbl_projector_chip.setText(text)
        self.lbl_projector_chip.setToolTip(tooltip or text)
        if self.lbl_projector_chip.objectName() != obj:
            self.lbl_projector_chip.setObjectName(obj)
            self.lbl_projector_chip.style().unpolish(self.lbl_projector_chip)
            self.lbl_projector_chip.style().polish(self.lbl_projector_chip)
            self.lbl_projector_chip.update()

    def set_key_tips(self, on: bool) -> None:
        """Toggle Office-style Alt key-tip labels on command row buttons."""
        self._key_tips_on = bool(on)
        run_plain = (
            f"{shell_labels.RUN_PROGRAM_LABEL} ({self.command_row._run_shortcut})"
            if self.command_row._run_shortcut
            else shell_labels.RUN_PROGRAM_LABEL
        )
        present_plain = (
            "End Show"
            if self.command_row._presenting
            else (
                f"{shell_labels.PRESENT_LESSON_LABEL} ({self.command_row._present_shortcut})"
                if self.command_row._present_shortcut
                else shell_labels.PRESENT_LESSON_LABEL
            )
        )
        tips = (
            (self.command_row.btn_file, "File", "[F] File"),
            (self.command_row.btn_run, run_plain, "[R] Run"),
            (self.command_row.btn_present, present_plain, "[P] Present"),
            (self.command_row.btn_help, "", "H" if on else ""),
        )
        for btn, plain, active in tips:
            if btn is self.command_row.btn_help:
                btn.setText(active)
            else:
                btn.setText(active if on else plain)
        tab_hints = {
            "home": "H",
            "code": "C",
            "insert": "N",
            "slide_show": "S",
            "classroom": "L",
            "tools": "T",
        }
        for tid, b in self.command_row.tab_buttons.items():
            label = rm.tab_by_id(tid).label.replace("&", "&&")
            b.setText(f"[{tab_hints.get(tid, '')}] {label}" if on else label)

    def lend_utility_row(self, height: int) -> QWidget:
        """Empty the row under the tabs and make it ``height`` tall, for the show's small bar to
        sit on without covering a button; 0 puts the row back as it was."""
        lent = getattr(self, "_utility_lent", None)
        if height and lent is None:
            shown = [w for w in self.utility_row.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
                     if not w.isHidden()]
            self._utility_lent = (self.utility_row.isHidden(), self.utility_row.height(), shown)
            for w in shown:
                w.hide()
            self.utility_row.show()
        if height:
            self.utility_row.setFixedHeight(height)
        elif lent is not None:
            was_hidden, old, shown = lent
            self._utility_lent = None
            for w in shown:
                w.show()
            self.utility_row.setFixedHeight(old)
            self.utility_row.setVisible(not was_hidden)
        return self.utility_row

    def mount_utility_left(self, widget: QWidget) -> None:
        """Place a compact control on the left side of the workspace utility row."""
        widget.setParent(self.utility_row)
        self._utility_left.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
        self.utility_row.show()

    def mount_utility_right(self, widget: QWidget) -> None:
        """Place a compact chip/control on the right side of the workspace utility row."""
        widget.setParent(self.utility_row)
        self._utility_right.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
        self.utility_row.show()

    def host_in_group(self, tab_id: str, group_id: str, widget: QWidget, *, replace_buttons: bool = False) -> None:
        self.pages[tab_id].groups[group_id].host(widget, replace_buttons=replace_buttons)
        self.pages[tab_id].invalidate_fit_cache()

    def mount_pause_predict(self, widget: QWidget) -> None:
        """Mount Lane A's live Pause & Predict control inside Classroom -> Interactive."""
        lay = self.classroom_pause_predict_slot.layout()
        if lay is not None:
            while lay.count():
                item = lay.takeAt(0)
                old = item.widget()
                if old is not None and old is not widget:
                    old.hide()
                    old.setParent(None)
                    old.deleteLater()
            widget.setParent(self.classroom_pause_predict_slot)
            lay.addWidget(widget)
            widget.show()
        self.classroom_pause_predict_slot.show()
        self.pages["classroom"].groups["interactive"]._relayout()
        self.pages["classroom"].invalidate_fit_cache()
        self.refit()

    def invalidate_fit_cache(self) -> None:
        for page in self.pages.values():
            page.invalidate_fit_cache()

    def refit(self) -> None:
        """Re-run the label-dropping pass after hosted controls were shown or hidden."""
        page = self.stack.currentWidget()
        if isinstance(page, RibbonTabPage):
            page.fit()

    def group(self, tab_id: str, group_id: str) -> "RibbonGroupWidget":
        return self.pages[tab_id].groups[group_id]

    def all_buttons(self) -> list[RibbonButton]:
        return [b for p in self.pages.values() for b in p.buttons()]

    def buttons_for(self, cmd_id: str) -> list[RibbonButton]:
        return [b for b in self.all_buttons() if b.command_id == cmd_id]

    def sync(
        self,
        enablement: Mapping[str, tuple[bool, str]],
        checked: Mapping[str, bool],
        contextual: Mapping[str, str],
        *,
        trash: tuple[bool, str] = (False, ""),
    ) -> None:
        """Push command state into every control (one source: command_state via the window)."""
        self._enablement = dict(enablement)
        self._trash_enabled, self._trash_reason = trash
        for b in self.all_buttons():
            if b.command_id == rm.SPECIAL_THEME or not b.command_id:
                continue
            en, reason = enablement.get(b.command_id, (True, ""))
            b.apply_state(enabled=en, reason=reason, checked=checked.get(b.command_id))
        en, reason = enablement.get("run.run", (True, ""))
        self.command_row.btn_run.setEnabled(en)
        self.command_row.btn_run.setToolTip(
            command_tooltip(
                "run.run",
                shell_labels.RUN_PROGRAM_LABEL,
                self._shortcuts.get("run.run", ""),
                enabled=en,
                reason=reason,
            )
        )
        before = dict(getattr(self, "_contextual", {}))
        if dict(contextual) == before:
            return
        self._contextual = dict(contextual)
        for page in self.pages.values():
            page.set_contextual(contextual)
        newly = set(contextual) - set(before)
        if newly & {"annotation", "spotlight", "whiteboard"} and self._current_tab != "home":
            self.select_tab("home", reveal=False)

    def set_project_name(self, name: str) -> None:
        self.command_row.lbl_project.setText(name)
        self.command_row.lbl_project.setToolTip(name)

    # -- tabs and display options ------------------------------------------------------------

    @property
    def current_tab(self) -> str:
        return self._current_tab

    @property
    def layout_mode(self) -> str:
        return self._layout_mode

    @property
    def show_mode(self) -> str:
        return self._show_mode

    @property
    def is_pinned(self) -> bool:
        return self._pinned

    @property
    def overlay_open(self) -> bool:
        return self._overlay_open

    def select_tab(self, tab_id: str, *, reveal: bool = True) -> None:
        if tab_id not in self.pages:
            return
        self._current_tab = tab_id
        from ui import motion

        prev_pix = None
        target_page = self.pages[tab_id]
        if (
            self.stack.currentWidget() is not target_page
            and self.stack.isVisible()
            and motion.duration_for("t-fast") > 0
        ):
            prev_pix = self.stack.grab()
        self.stack.setCurrentWidget(target_page)
        if prev_pix is not None:
            motion.crossfade_widget(self.stack, prev_pix, token="t-fast")
        self.command_row.tab_buttons[tab_id].setChecked(True)
        self.pages[tab_id].fit()
        self.shown_tab_changed.emit(tab_id)
        if reveal and not self._pinned:
            self.open_overlay()

    def _on_tab_clicked(self, tab_id: str) -> None:
        if not self._pinned and self._overlay_open and tab_id == self._current_tab:
            self.close_overlay()
            return
        self.select_tab(tab_id)

    def set_display(self, layout_mode: str, show_mode: str, *, emit: bool = False) -> None:
        self._layout_mode = rm.LAYOUT_SINGLE if layout_mode == rm.LAYOUT_SINGLE else rm.LAYOUT_CLASSIC
        self._show_mode = show_mode if show_mode in (rm.SHOW_ALWAYS, rm.SHOW_TABS_ONLY, rm.SHOW_AUTO) else rm.SHOW_AUTO
        self._apply()
        if emit:
            self.display_changed.emit(self._layout_mode, self._show_mode)

    def set_content_height(self, height: int) -> None:
        self._content_height = int(height)
        if self._show_mode == rm.SHOW_AUTO:
            self._apply()

    def toggle_pinned(self) -> None:
        """Double-click a tab label or Ctrl+F1: pinned <-> tabs only (as in Office)."""
        from ui import motion

        self.set_display(self._layout_mode, rm.toggled_show_mode(self._pinned), emit=True)
        motion.animate_icon_swap(
            self.btn_display,
            "chevron-up" if self._pinned else "chevron-down",
            role="muted",
            size=12,
        )

    def _apply(self) -> None:
        single = self._layout_mode == rm.LAYOUT_SINGLE
        self.card.set_layout_mode(self._layout_mode)
        for page in self.pages.values():
            page.set_single_line(single)
        pinned = rm.ribbon_pinned(self._show_mode, self._content_height, self._threshold)
        if pinned != self._pinned or not hasattr(self, "_applied_once"):
            self._applied_once = True
            self._pinned = pinned
            if pinned:
                self.close_overlay(animate=False)
                self._dock_card()
                self.card_holder.show()
            else:
                self.card_holder.hide()
        self._place_chevron()

    def _dock_card(self) -> None:
        self.card.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
        if self.card.parentWidget() is not self.card_holder:
            self.card.setParent(self.card_holder)
            self.card_holder.layout().addWidget(self.card)
        self.card.setMinimumHeight(self.card.maximumHeight())
        self.card.show()

    def _place_chevron(self) -> None:
        self.btn_display.move(self.card.width() - self.btn_display.width() - 6, self.card.height() - self.btn_display.height() - 4)
        self.btn_display.raise_()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if not self._overlay_open and watched is not self.card:
            return False
        etype = event.type()
        if watched is self.card and (etype == QEvent.Type.Resize or etype == QEvent.Type.Show):
            self._place_chevron()
            return False
        if not self._overlay_open:
            return False
        if etype == QEvent.Type.MouseButtonPress and isinstance(event, QMouseEvent):
            gp = event.globalPosition().toPoint()
            inside = QRect(self.card.mapToGlobal(QPoint(0, 0)), self.card.size()).contains(gp) or QRect(
                self.command_row.mapToGlobal(QPoint(0, 0)), self.command_row.size()
            ).contains(gp)
            popup_open = QApplication.activePopupWidget() is not None or (
                self.popover is not None and self.popover.isVisible()
            )
            if not inside and not popup_open:
                self.close_overlay()
        elif etype == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if event.key() == Qt.Key.Key_Escape:
                self.close_overlay()
                return True
        return False

    # -- collapsed ribbon: reveal as an overlay (no reflow) -----------------------------------

    def open_overlay(self) -> None:
        if self._pinned or self._overlay_open:
            return
        host = self._overlay_host
        self._overlay_open = True
        self.card.setParent(host)
        top_left = self.command_row.mapTo(host, QPoint(0, self.command_row.height()))
        full_h = self.card.maximumHeight()
        x = top_left.x() + 8
        w = max(200, self.command_row.width() - 16)
        self.card.setGeometry(x, top_left.y(), w, full_h)
        self.card.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
        self.card.show()
        self.card.raise_()
        self._place_chevron()
        from ui import motion

        dur = motion.duration_for("dur-fast")
        if dur > 0:
            self.card.setMinimumHeight(0)
            self._anim = motion.retarget_variant(
                self,
                "ribbon_overlay",
                max(1, int(round(full_h * 0.95))),
                full_h,
                token="dur-fast",
                curve="out",
                on_value=lambda v: self.card.setFixedHeight(int(v)) if self._overlay_open else None,
                on_finished=lambda h=full_h: self._finish_overlay_open(h),
            )
        if not self._app_filter:
            QApplication.instance().installEventFilter(self)
            self._app_filter = True

    def _finish_overlay_open(self, full_h: int) -> None:
        # Never marked as fully painted: its rounded corners are not, and showed black.
        self.card.setFixedHeight(full_h)

    def _finish_overlay_close(self) -> None:
        if self._overlay_open:
            return
        self.card.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
        self.card.hide()
        self.card.set_layout_mode(self._layout_mode)
        self._dock_card()
        if not self._pinned:
            self.card.hide()

    def close_overlay(self, *, animate: bool = True) -> None:
        from ui import motion

        if not self._overlay_open:
            return
        self._overlay_open = False
        if self._app_filter:
            QApplication.instance().removeEventFilter(self)
            self._app_filter = False
        dur = motion.duration_for("dur-fast", exiting=True) if (animate and self.card.isVisible()) else 0
        if dur > 0:
            self.card.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
            cur_h = max(1, self.card.height())
            end_h = max(1, int(round(self.card.maximumHeight() * 0.92)))
            self._anim = motion.retarget_variant(
                self,
                "ribbon_overlay",
                cur_h,
                end_h,
                token="dur-fast",
                curve="out",
                exiting=True,
                on_value=lambda v: self.card.setFixedHeight(int(v)) if not self._overlay_open else None,
                on_finished=self._finish_overlay_close,
            )
            return
        if self._anim is not None:
            self._anim.stop()
        self._finish_overlay_close()

    # -- dropdowns ----------------------------------------------------------------------------

    def _popover(self, anchor: QWidget, *, min_width: int = 260, max_width: int = 420) -> StudioPopover:
        if self.popover is not None:
            self.popover.close_popover(restore_focus=False)
            self.popover.deleteLater()
        pop = StudioPopover(self.window(), anchor=anchor, min_width=min_width, max_width=max_width)
        pop.setObjectName("commandRowPopover")
        self.popover = pop
        return pop

    def _entry_items(self, entries: Sequence[rm.MenuEntry]) -> list[Optional[PopoverItem]]:
        out: list[Optional[PopoverItem]] = []
        for e in entries:
            if e.command_id == "-":
                out.append(None)
                continue
            if e.command_id == rm.SPECIAL_RECENTS:
                for title, fn in list(self._recent_provider())[:5]:
                    out.append(PopoverItem(title, on_trigger=fn, icon="history"))
                continue
            if e.command_id == rm.SPECIAL_TRASH_FILE:
                out.append(
                    PopoverItem(
                        e.label,
                        on_trigger=self._trash_handler,
                        icon=e.icon,
                        danger=True,
                        enabled=self._trash_enabled,
                        disabled_reason=self._trash_reason or "Open a source file that isn't read-only first.",
                    )
                )
                continue
            if e.children:
                out.append(PopoverItem(e.label, icon=e.icon or None, submenu_items=self._entry_items(e.children)))
                continue
            en, reason = self._enablement.get(e.command_id, (True, ""))
            spec = COMMAND_BY_ID.get(e.command_id)
            out.append(
                PopoverItem(
                    e.label or (spec.label if spec else e.command_id),
                    on_trigger=lambda cid=e.command_id: self._invoke(cid),
                    icon=e.icon or None,
                    shortcut=self._shortcuts.get(e.command_id, ""),
                    description=e.description,
                    enabled=en,
                    disabled_reason=reason,
                    command_id=e.command_id,
                    danger=e.danger,
                )
            )
        return out

    def show_file_menu(self) -> StudioPopover:
        pop = self._popover(self.command_row.btn_file, min_width=280)
        pop.set_items(self._entry_items(rm.FILE_MENU))
        pop.popup_beside(self.command_row.btn_file)
        return pop

    def show_run_menu(self) -> StudioPopover:
        pop = self._popover(self.command_row.btn_run_menu, min_width=320, max_width=420)
        status = self._toolchain_provider() or "No toolchain detected"
        full_status = self._toolchain_tooltip_provider() or status
        lbl = QLabel(status, pop.header_bar)
        lbl.setObjectName("runToolchainStatus")
        lbl.setToolTip(full_status)
        lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        pop.header_layout.addWidget(lbl, 1)
        pop.header_bar.show()
        self.lbl_toolchain = lbl
        pop.set_items(self._entry_items(rm.RUN_MENU))
        pop.popup_beside(self.command_row.btn_run)
        return pop

    def show_help_menu(self) -> StudioPopover:
        pop = self._popover(self.command_row.btn_help, min_width=260)
        pop.set_items(self._entry_items(rm.HELP_MENU))
        btn = self.command_row.btn_help
        pt = btn.mapToGlobal(QPoint(btn.width() - 260, btn.height() + 4))
        pop.popup_at(pt)
        return pop

    def show_display_options(self) -> StudioPopover:
        pop = self._popover(self.btn_display, min_width=260)

        def pick(layout_mode: Optional[str] = None, show_mode: Optional[str] = None) -> Callable[[], None]:
            return lambda: self.set_display(layout_mode or self._layout_mode, show_mode or self._show_mode, emit=True)

        pop.add_section_label("Ribbon layout")
        for title, mode in (("Classic ribbon", rm.LAYOUT_CLASSIC), ("Single line ribbon", rm.LAYOUT_SINGLE)):
            pop.add_item(PopoverItem(title, on_trigger=pick(layout_mode=mode), checkable=True, checked=self._layout_mode == mode))
        pop.add_separator()
        pop.add_section_label("Show ribbon")
        for title, mode, sc in (
            ("Always show", rm.SHOW_ALWAYS, ""),
            ("Show tabs only", rm.SHOW_TABS_ONLY, ""),
            ("Adjust automatically", rm.SHOW_AUTO, ""),
        ):
            pop.add_item(PopoverItem(title, on_trigger=pick(show_mode=mode), checkable=True, checked=self._show_mode == mode, shortcut=sc))
        g = self.btn_display.mapToGlobal(QPoint(self.btn_display.width() - 260, self.btn_display.height() + 4))
        pop.popup_at(g)
        return pop

    def focus_command_row(self) -> None:
        """F10: put keyboard focus on the command row (File first)."""
        self.command_row.btn_file.setFocus(Qt.FocusReason.ShortcutFocusReason)
