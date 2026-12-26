"""Shared chrome helpers: theme-aware button icons, segmented controls, pane headers, chips.

Icons are bound once (``bind_icon``) and re-tinted for the active theme by
``retint_icons`` whenever the palette changes, so every button picks up the
right muted / accent / disabled colour without per-widget theme code.
"""
from __future__ import annotations

import html
import weakref
from typing import Iterable, Optional, Sequence

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtGui import Qt as QtText
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QTreeView,
    QWidget,
)

from theme.icons import IconProvider

# role -> (normal colour key, checked colour key, hover colour key)
_ROLES: dict[str, tuple[str, str, str]] = {
    "muted": ("text-muted", "text", "text"),
    "text": ("text", "text", "text"),
    "accent": ("accent", "accent", "accent-hover"),
    "on-accent": ("on-accent", "on-accent", "on-accent"),
    "success": ("success", "success", "success"),
    "error": ("error", "error", "error"),
    "warning": ("warning", "warning", "warning"),
    "live": ("live", "live", "live"),
    # File kinds in the Files panel, the same whether the row is chosen or not.
    "file-c": ("ed-keyword", "ed-keyword", "ed-keyword"),
    "file-python": ("warning", "warning", "warning"),
    "file-java": ("ed-control", "ed-control", "ed-control"),
    "file-js": ("ed-function", "ed-function", "ed-function"),
    "file-slides": ("error", "error", "error"),
    "file-notes": ("success", "success", "success"),
    "file-picture": ("live", "live", "live"),
}

_BOUND: "weakref.WeakKeyDictionary[QAbstractButton, tuple[str, str, int]]" = weakref.WeakKeyDictionary()
_LAST: dict[str, object] = {}
_ICON_CACHE: dict[tuple[int, str, str, int, int, str, str, str, str], QIcon] = {}
_TEXT_GAP = 4  # Qt leaves 4 px between icon and text, which reads as touching; this doubles it


def _make_icon(provider: IconProvider, name: str, role: str, colors: dict[str, str], size: int, gap: int = 0) -> QIcon:
    normal_key, on_key, hover_key = _ROLES.get(role, _ROLES["muted"])
    get = lambda k: colors.get(k) or colors.get("text", "")  # noqa: E731
    c_norm = get(normal_key)
    c_on = get(on_key)
    c_hover = get(hover_key)
    c_dis = get("text-disabled")
    cache_key = (id(provider), name, role, size, gap, c_norm, c_on, c_hover, c_dis)
    cached = _ICON_CACHE.get(cache_key)
    if cached is not None:
        return cached
    icon = QIcon()

    def draw(color: str, dpr: float) -> QPixmap:
        return _pad_right(provider.pixmap(name, color, size, dpr), gap, dpr)

    for dpr in (1.0, 2.0):
        icon.addPixmap(draw(c_norm, dpr), QIcon.Mode.Normal, QIcon.State.Off)
        icon.addPixmap(draw(c_on, dpr), QIcon.Mode.Normal, QIcon.State.On)
        icon.addPixmap(draw(c_hover, dpr), QIcon.Mode.Active, QIcon.State.Off)
        icon.addPixmap(draw(c_on, dpr), QIcon.Mode.Active, QIcon.State.On)
        icon.addPixmap(draw(c_on, dpr), QIcon.Mode.Selected, QIcon.State.Off)  # else Qt tints it with the accent
        icon.addPixmap(draw(c_dis, dpr), QIcon.Mode.Disabled, QIcon.State.Off)
        icon.addPixmap(draw(c_dis, dpr), QIcon.Mode.Disabled, QIcon.State.On)
    _ICON_CACHE[cache_key] = icon
    return icon


def _pad_right(pixmap: QPixmap, gap: int, dpr: float) -> QPixmap:
    """The same picture with ``gap`` px of nothing on its right."""
    if gap <= 0:
        return pixmap
    wide = QPixmap(pixmap.width() + round(gap * dpr), pixmap.height())
    wide.setDevicePixelRatio(pixmap.devicePixelRatio())
    wide.fill(Qt.GlobalColor.transparent)
    painter = QPainter(wide)
    painter.drawPixmap(0, 0, pixmap)
    painter.end()
    return wide


def _text_gap(button: QAbstractButton) -> int:
    """Room to add before the text: only where the text sits beside the icon."""
    if not button.text():
        return 0
    if isinstance(button, QToolButton) and button.toolButtonStyle() != Qt.ToolButtonStyle.ToolButtonTextBesideIcon:
        return 0
    return _TEXT_GAP


def refresh_icon(button: QAbstractButton) -> None:
    """Redraw a bound icon after the button's text or text position changed."""
    entry = _BOUND.get(button)
    if entry is not None:
        bind_icon(button, entry[0], role=entry[1], size=entry[2])


def narrow_columns(view: QAbstractItemView, smallest: int = 40) -> None:
    """Let columns be narrow. Qt's smallest column is the font's widest letter: 180 px in ours."""
    header = view.header() if isinstance(view, QTreeView) else view.horizontalHeader()  # type: ignore[attr-defined]
    header.setMinimumSectionSize(smallest)


def icon(name: str, *, role: str = "muted", size: int = 16) -> QIcon:
    """A one-off themed icon (tab icons and the like); empty when no provider is set yet."""
    provider = current_icon_provider()
    if provider is None:
        return QIcon()
    return _make_icon(provider, name, role, current_colors(), size)


def bind_icon(button: QAbstractButton, name: str, *, role: str = "muted", size: int = 16) -> QAbstractButton:
    """Remember which icon a button shows; it is painted now (if a theme is known) and on every retint."""
    _BOUND[button] = (name, role, size)
    gap = _text_gap(button)
    button.setIconSize(QSize(size + gap, size))
    provider = _LAST.get("provider")
    colors = _LAST.get("colors")
    if isinstance(provider, IconProvider) and isinstance(colors, dict):
        button.setIcon(_make_icon(provider, name, role, colors, size, gap))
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
            gap = _text_gap(button)
            button.setIconSize(QSize(size + gap, size))
            button.setIcon(_make_icon(provider, name, role, colors, size, gap))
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
        refresh_icon(button)
        if not button.text():
            button.setObjectName("iconButton")
    button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    return button


def segmented(parent: QWidget, buttons: Sequence[QAbstractButton], *, spacing: int = 0) -> QFrame:
    """Wrap buttons into a pill-shaped segmented control frame."""
    frame = QFrame(parent)
    frame.setObjectName("segmented")
    lay = QHBoxLayout(frame)
    lay.setContentsMargins(3, 3, 3, 3)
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


def plain_tip(text: str) -> str:
    """Words for a tooltip, letter by letter: Qt would read a name such as "<img ...>" as a page."""
    return f"<qt>{html.escape(text)}</qt>" if QtText.mightBeRichText(text) else text


def chip(parent: QWidget, text: str, kind: str = "chip") -> QLabel:
    """Small rounded status pill. kind: chip | chipAccent | chipSuccess | chipWarning | chipError | chipLive."""
    lbl = QLabel(text, parent)
    lbl.setObjectName(kind)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return lbl


def set_object_name(w: QWidget, name: str) -> None:
    """Give a widget another style from the stylesheet, at once."""
    if w.objectName() != name:
        w.setObjectName(name)
        w.style().unpolish(w)
        w.style().polish(w)


def set_chip_kind(lbl: QLabel, kind: str) -> None:
    set_object_name(lbl, kind)


def repolish(widgets: Iterable[QWidget]) -> None:
    for w in widgets:
        w.style().unpolish(w)
        w.style().polish(w)


class PaneHeader(QFrame):
    """36 px "SECTION / Title" header strip used above the workbench and stage."""

    def __init__(self, title: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("paneHeader")
        self.setFixedHeight(48)
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(16, 0, 10, 0)
        self.row.setSpacing(10)
        self.lbl_title = QLabel(title, self)
        self.lbl_title.setObjectName("crumbTitle")
        self.lbl_title.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.lbl_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_title.setMinimumWidth(40)
        self.row.addWidget(self.lbl_title, 1000)
        self.row.addStretch(1)  # room the title does not need, so what follows it stays beside it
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
        self.lbl_title.setMaximumWidth(max(40, self.lbl_title.fontMetrics().horizontalAdvance(self._full_title) + 4))
        self.row.activate()
        width = max(40, self.lbl_title.width())
        text = self.lbl_title.fontMetrics().elidedText(self._full_title, Qt.TextElideMode.ElideMiddle, width)
        self.lbl_title.setText(text)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._elide()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._elide()
