"""Shared chrome helpers: theme-aware button icons, segmented controls, pane headers, chips.

Icons are bound once (``bind_icon``) and re-tinted for the active theme by
``retint_icons`` whenever the palette changes, so every button picks up the
right muted / accent / disabled colour without per-widget theme code.
"""
from __future__ import annotations

import weakref
from typing import Iterable, Optional, Sequence

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QWidget,
)

from theme.icons import IconProvider

# role -> (normal colour key, checked colour key, hover colour key)
_ROLES: dict[str, tuple[str, str, str]] = {
    "muted": ("text-muted", "accent", "text"),
    "text": ("text", "accent", "text"),
    "accent": ("accent", "accent", "accent-hover"),
    "on-accent": ("on-accent", "on-accent", "on-accent"),
    "success": ("success", "success", "success"),
    "error": ("error", "error", "error"),
    "warning": ("warning", "warning", "warning"),
    "live": ("live", "live", "live"),
}

_BOUND: "weakref.WeakKeyDictionary[QAbstractButton, tuple[str, str, int]]" = weakref.WeakKeyDictionary()
_LAST: dict[str, object] = {}
_ICON_CACHE: dict[tuple[int, str, str, int, str, str, str, str], QIcon] = {}


def _make_icon(provider: IconProvider, name: str, role: str, colors: dict[str, str], size: int) -> QIcon:
    normal_key, on_key, hover_key = _ROLES.get(role, _ROLES["muted"])
    get = lambda k: colors.get(k) or colors.get("text", "")  # noqa: E731
    c_norm = get(normal_key)
    c_on = get(on_key)
    c_hover = get(hover_key)
    c_dis = get("text-disabled")
    cache_key = (id(provider), name, role, size, c_norm, c_on, c_hover, c_dis)
    cached = _ICON_CACHE.get(cache_key)
    if cached is not None:
        return cached
    icon = QIcon()
    for dpr in (1.0, 2.0):
        icon.addPixmap(provider.pixmap(name, c_norm, size, dpr), QIcon.Mode.Normal, QIcon.State.Off)
        icon.addPixmap(provider.pixmap(name, c_on, size, dpr), QIcon.Mode.Normal, QIcon.State.On)
        icon.addPixmap(provider.pixmap(name, c_hover, size, dpr), QIcon.Mode.Active, QIcon.State.Off)
        icon.addPixmap(provider.pixmap(name, c_on, size, dpr), QIcon.Mode.Active, QIcon.State.On)
        icon.addPixmap(provider.pixmap(name, c_dis, size, dpr), QIcon.Mode.Disabled, QIcon.State.Off)
        icon.addPixmap(provider.pixmap(name, c_dis, size, dpr), QIcon.Mode.Disabled, QIcon.State.On)
    _ICON_CACHE[cache_key] = icon
    return icon


def icon(name: str, *, role: str = "muted", size: int = 16) -> QIcon:
    """A one-off themed icon (tab icons and the like); empty when no provider is set yet."""
    provider = current_icon_provider()
    if provider is None:
        return QIcon()
    return _make_icon(provider, name, role, current_colors(), size)


def bind_icon(button: QAbstractButton, name: str, *, role: str = "muted", size: int = 16) -> QAbstractButton:
    """Remember which icon a button shows; it is painted now (if a theme is known) and on every retint."""
    _BOUND[button] = (name, role, size)
    button.setIconSize(QSize(size, size))
    provider = _LAST.get("provider")
    colors = _LAST.get("colors")
    if isinstance(provider, IconProvider) and isinstance(colors, dict):
        button.setIcon(_make_icon(provider, name, role, colors, size))
    return button


def set_icon_role(button: QAbstractButton, role: str) -> None:
    """Change the colour role of an already-bound icon (e.g. Run -> Stop)."""
    entry = _BOUND.get(button)
    if entry is not None:
        bind_icon(button, entry[0], role=role, size=entry[2])


def set_icon_name(button: QAbstractButton, name: str, role: Optional[str] = None) -> None:
    """Swap the glyph of an already-bound icon, keeping its colour role unless given."""
    entry = _BOUND.get(button)
    bind_icon(button, name, role=role or (entry[1] if entry else "muted"), size=entry[2] if entry else 16)


def retint_icons(provider: Optional[IconProvider], colors: dict[str, str]) -> None:
    """Re-render every bound icon for the active palette."""
    if provider is None:
        return
    if provider is _LAST.get("provider") and dict(colors) == _LAST.get("colors"):
        return
    _LAST["provider"] = provider
    _LAST["colors"] = dict(colors)
    for button, (name, role, size) in list(_BOUND.items()):
        try:
            button.setIcon(_make_icon(provider, name, role, colors, size))
        except RuntimeError:  # C++ object already deleted
            continue


def monospace_font(point_size: float = 0.0):
    """The code font (Cascadia/Consolas/…) falling back to the system fixed-pitch font."""
    from PySide6.QtGui import QFont, QFontDatabase

    installed = {f.casefold(): f for f in QFontDatabase.families()}
    for fam in ("Cascadia Mono", "Cascadia Code", "JetBrains Mono", "Consolas", "DejaVu Sans Mono"):
        if fam.casefold() in installed:
            font = QFont(installed[fam.casefold()])
            break
    else:
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    if point_size > 0:
        font.setPointSizeF(point_size)
    font.setStyleHint(QFont.StyleHint.Monospace)
    return font


def current_icon_provider() -> Optional[IconProvider]:
    provider = _LAST.get("provider")
    return provider if isinstance(provider, IconProvider) else None


def current_colors() -> dict[str, str]:
    colors = _LAST.get("colors")
    return dict(colors) if isinstance(colors, dict) else {}


def tool_button(
    parent: QWidget,
    *,
    text: str = "",
    icon: Optional[str] = None,
    tip: str = "",
    checkable: bool = False,
    icon_only: bool = False,
    role: str = "muted",
    object_name: Optional[str] = None,
    size: int = 16,
) -> QToolButton:
    """Create a flat toolbar button with an icon and optional label."""
    btn = QToolButton(parent)
    if text:
        btn.setText(text)
    if tip:
        btn.setToolTip(tip)
        btn.setAccessibleName(tip.split(" (")[0])
    btn.setCheckable(checkable)
    btn.setAutoRaise(True)
    btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    if icon:
        bind_icon(btn, icon, role=role, size=size)
        from ui.widgets.shared_chrome import install_press_feedback

        install_press_feedback(btn)
    if icon_only or not text:
        btn.setObjectName(object_name or "iconButton")
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
    else:
        if object_name:
            btn.setObjectName(object_name)
        btn.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon if icon else Qt.ToolButtonStyle.ToolButtonTextOnly
        )
    return btn


def decorate(button: QAbstractButton, icon: str, *, role: str = "muted", size: int = 16) -> QAbstractButton:
    """Give an existing button an icon (and text-beside-icon style for tool buttons)."""
    bind_icon(button, icon, role=role, size=size)
    from ui.widgets.shared_chrome import install_press_feedback

    install_press_feedback(button)
    if isinstance(button, QToolButton):
        button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon if button.text() else Qt.ToolButtonStyle.ToolButtonIconOnly
        )
        if not button.text():
            button.setObjectName("iconButton")
    button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    return button


def segmented(parent: QWidget, buttons: Sequence[QAbstractButton], *, spacing: int = 2) -> QFrame:
    """Wrap buttons into a pill-shaped segmented control frame."""
    frame = QFrame(parent)
    frame.setObjectName("segmented")
    lay = QHBoxLayout(frame)
    lay.setContentsMargins(2, 2, 2, 2)
    lay.setSpacing(spacing)
    for b in buttons:
        b.setParent(frame)
        lay.addWidget(b)
    frame.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return frame


def divider(parent: QWidget) -> QFrame:
    line = QFrame(parent)
    line.setObjectName("commandDivider")
    line.setFixedWidth(1)
    return line


def chip(parent: QWidget, text: str, kind: str = "chip") -> QLabel:
    """Small rounded status pill. kind: chip | chipAccent | chipSuccess | chipWarning | chipError | chipLive."""
    lbl = QLabel(text, parent)
    lbl.setObjectName(kind)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return lbl


def set_chip_kind(lbl: QLabel, kind: str) -> None:
    if lbl.objectName() != kind:
        lbl.setObjectName(kind)
        lbl.style().unpolish(lbl)
        lbl.style().polish(lbl)


def repolish(widgets: Iterable[QWidget]) -> None:
    for w in widgets:
        w.style().unpolish(w)
        w.style().polish(w)


class PaneHeader(QFrame):
    """36 px "SECTION / Title" header strip used above the workbench and stage."""

    def __init__(self, section: str, title: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("paneHeader")
        self.setFixedHeight(36)
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(12, 0, 6, 0)
        self.row.setSpacing(8)
        self.lbl_section = QLabel(section.upper(), self)
        self.lbl_section.setObjectName("crumbSection")
        self.lbl_sep = QLabel("/", self)
        self.lbl_sep.setObjectName("crumbSep")
        self.lbl_title = QLabel(title, self)
        self.lbl_title.setObjectName("crumbTitle")
        self.lbl_title.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.lbl_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_title.setMinimumWidth(40)
        self.row.addWidget(self.lbl_section)
        self.row.addWidget(self.lbl_sep)
        self.row.addWidget(self.lbl_title, 1)
        self._full_title = title

    def set_title(self, title: str) -> None:
        self._full_title = title
        self.lbl_title.setToolTip(title)
        self._elide()

    def add_widget(self, widget: QWidget, stretch: int = 0) -> None:
        self.row.addWidget(widget, stretch)

    def insert_after_title(self, widget: QWidget) -> None:
        idx = self.row.indexOf(self.lbl_title)
        self.row.insertWidget(idx + 1, widget)

    def _elide(self) -> None:
        width = max(40, self.lbl_title.width())
        text = self.lbl_title.fontMetrics().elidedText(self._full_title, Qt.TextElideMode.ElideMiddle, width)
        self.lbl_title.setText(text)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._elide()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._elide()
