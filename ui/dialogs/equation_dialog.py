"""Structured equation editor & symbol palette (P2-21). Model: domain/equation.py.

Keyboard-first: type to insert, ``/`` fraction, ``^`` / ``_`` scripts, ``(`` brackets,
``\\name`` + space for commands, arrows and Tab to move between slots. The palette does
the same with the mouse. Insert returns LaTeX (inline ``$…$`` or display ``$$…$$``).
"""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from domain.equation import GLYPHS, GREEK, OPERATORS, EquationEditor

_KEY_NAMES = {
    Qt.Key.Key_Left: "Left", Qt.Key.Key_Right: "Right", Qt.Key.Key_Tab: "Tab", Qt.Key.Key_Backtab: "Backtab",
    Qt.Key.Key_Home: "Home", Qt.Key.Key_End: "End", Qt.Key.Key_Backspace: "Backspace",
    Qt.Key.Key_Space: "Space",
}
_STRUCT_BUTTONS = (
    ("a⁄b", "frac", "Fraction ( / )"), ("√", "sqrt", "Square root (\\sqrt)"), ("xⁿ", "sup", "Superscript ( ^ )"),
    ("xₙ", "sub", "Subscript ( _ )"), ("Σ", "\\sum", "Sum with limits"), ("∏", "\\prod", "Product with limits"),
    ("∫", "\\int", "Integral with limits"), ("lim", "\\lim", "Limit"), ("( )", "paren", "Brackets ( ( )"),
)


class _EquationInput(QFrame):
    """Focusable surface that sends keys to the model."""

    def __init__(self, dialog: "EquationDialog") -> None:
        super().__init__(dialog)
        self.setObjectName("cardSurface")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Equation. Type to build it; arrows and Tab move between parts.")
        self._dialog = dialog

    def focusNextPrevChild(self, _next: bool) -> bool:  # noqa: N802 - keep Tab for slot jumps
        return False

    def keyPressEvent(self, event) -> None:  # noqa: N802
        name = _KEY_NAMES.get(Qt.Key(event.key()), "")
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers():
            self._dialog.editor.key("Enter")  # completes a half-typed command first
            self._dialog.refresh()
            self._dialog.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self._dialog.reject()
            return
        chord = event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
                                     | Qt.KeyboardModifier.MetaModifier)
        if chord:  # Ctrl+C etc. are shortcuts, not characters for the equation
            super().keyPressEvent(event)
            return
        if self._dialog.editor.key(name, event.text() if not name or name == "Space" else ""):
            self._dialog.refresh()
            event.accept()
            return
        super().keyPressEvent(event)


class EquationDialog(QDialog):
    def __init__(
        self,
        parent: Optional[QWidget] = None,
        *,
        renderer: Optional[Callable] = None,
        display: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Insert Equation")
        self.resize(640, 420)
        self.editor = EquationEditor()
        self._renderer = renderer  # P1-5 math renderer when available (offline)
        lay = QVBoxLayout(self)

        grid = QGridLayout()
        grid.setSpacing(4)
        col = 0
        for label, kind, tip in _STRUCT_BUTTONS:
            grid.addWidget(self._button(label, tip, lambda k=kind: self._structure(k)), 0, col)
            col += 1
        for i, cmd in enumerate(GREEK + OPERATORS):
            grid.addWidget(self._button(GLYPHS[cmd], cmd, lambda c=cmd: self._symbol(c)), 1 + i // 12, i % 12)
        lay.addLayout(grid)

        self.input = _EquationInput(self)
        il = QVBoxLayout(self.input)
        self.lbl_render = QLabel("", self.input)
        self.lbl_render.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_render.setMinimumHeight(70)
        il.addWidget(self.lbl_render)
        self.lbl_latex = QLabel("", self.input)
        self.lbl_latex.setObjectName("captionLabel")
        self.lbl_latex.setTextFormat(Qt.TextFormat.PlainText)  # LaTeX like a<b is not HTML
        self.lbl_latex.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_latex.setWordWrap(True)
        il.addWidget(self.lbl_latex)
        lay.addWidget(self.input, 1)

        hint = QLabel("Type to build: / fraction · ^ power · _ index · ( brackets · \\alpha + Space for commands · "
                      "← → and Tab move · Backspace deletes · Enter inserts", self)
        hint.setObjectName("captionLabel")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        row = QHBoxLayout()
        self.rad_inline = QRadioButton("Inline  $…$", self)
        self.rad_display = QRadioButton("On its own line  $$…$$", self)
        (self.rad_display if display else self.rad_inline).setChecked(True)
        row.addWidget(self.rad_inline)
        row.addWidget(self.rad_display)
        row.addStretch(1)
        lay.addLayout(row)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        ok = btns.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText("Insert")
        ok.setObjectName("primaryButton")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        self.input.setFocus()
        self.refresh()

    def _button(self, text: str, tip: str, fn) -> QToolButton:
        b = QToolButton(self)
        b.setText(text)
        b.setToolTip(tip)
        b.setAccessibleName(tip)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # typing focus stays on the equation
        b.setMinimumSize(34, 30)
        b.clicked.connect(lambda _c=False: fn())
        return b

    def _structure(self, kind: str) -> None:
        self.editor.insert_structure(kind)
        self.refresh()

    def _symbol(self, cmd: str) -> None:
        self.editor.insert_char(cmd)
        self.refresh()

    def latex(self) -> str:
        return self.editor.latex()

    def wrapped(self) -> str:
        tex = self.latex()
        if not tex:
            return ""
        return f"$${tex}$$" if self.rad_display.isChecked() else f"${tex}$"

    def refresh(self) -> None:
        shown = self.editor.latex(show_cursor=True, placeholder="□")
        pending = self.editor.pending_command
        if pending is not None:
            shown += f"   (typing \\{pending} — press Space)"
        self.lbl_latex.setText(shown or "▮")
        self.lbl_render.setPixmap(QPixmap())
        self.lbl_render.setText("")
        tex = self.editor.latex(placeholder="\\boxdot")  # matplotlib mathtext has no \\square
        if tex and self.editor.latex() and self._renderer is not None:
            try:
                res = self._renderer(tex, display=True, color=self.palette().color(self.foregroundRole()).name(), size_px=22)
                if getattr(res, "png", None):
                    self.lbl_render.setPixmap(QPixmap.fromImage(QImage.fromData(res.png)))
                    return
                self.lbl_render.setText(getattr(res, "error", ""))
            except Exception as exc:  # preview must never break editing
                self.lbl_render.setText(str(exc))
