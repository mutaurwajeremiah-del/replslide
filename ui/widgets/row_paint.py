"""The rounded shade behind a row that can be pressed, and its ring when the keyboard is on it."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton

from ui import chrome


def paint_row(button: QAbstractButton, *, radius: int = 12) -> None:
    colors = chrome.current_colors()
    p = QPainter(button)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    box = QRectF(button.rect())
    r = min(radius, box.height() / 2)
    shade = "accent-subtle" if button.isChecked() else "surface-hover" if button.underMouse() and button.isEnabled() else ""
    if shade:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(colors.get(shade) or "gray"))
        p.drawRoundedRect(box, r, r)
    if button.hasFocus():
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(colors.get("accent") or "gray"), 2))
        p.drawRoundedRect(box.adjusted(1, 1, -1, -1), r - 1, r - 1)
    p.end()


def key_names(shortcut: str) -> tuple[str, ...]:
    """The keys of "Ctrl+Shift+S" or "Ctrl++", one by one."""
    keys: list[str] = []
    for chord in shortcut.split(", "):
        plus = chord.endswith("++")
        keys += [k for k in chord.split("+") if k] + (["+"] if plus else [])
    return tuple(keys)


def draw_keys(p: QPainter, keys: tuple[str, ...], right: int, middle: float, *, size: int = 11, chosen: bool = False) -> int:
    """Key caps that end at ``right``. Gives back where the first one starts."""
    colors, font = chrome.current_colors(), QFont(p.font())
    font.setPixelSize(size)
    metrics, tall = QFontMetrics(font), size * 2
    p.setFont(font)
    for key in reversed(keys):
        wide = metrics.horizontalAdvance(key) + 16
        cap = QRectF(right - wide, middle - tall / 2, wide, tall)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(colors.get("control" if chosen else "surface-elevated") or "gray"))
        p.drawRoundedRect(cap, 8, 8)
        p.setPen(QColor(colors.get("text") or "gray"))
        p.drawText(cap, Qt.AlignmentFlag.AlignCenter, key)
        right -= wide + 4
    return right
