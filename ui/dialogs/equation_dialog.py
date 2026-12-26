"""Structured equation editor & symbol palette (P2-21). Model: domain/equation.py.

Keyboard-first: type to insert, ``/`` fraction, ``^`` / ``_`` scripts, ``(`` brackets,
``\\name`` + space for commands, arrows and Tab to move between slots. The palette does
the same with the mouse. Insert returns LaTeX (inline ``$…$`` or display ``$$…$$``).
"""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QWidget,
)

from domain.equation import ARROWS, GLYPHS, GREEK, RELATIONS, EquationEditor
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.formula_parts import FormulaView, place_pills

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


def _symbols(commands) -> tuple:
    return tuple((GLYPHS[c], c, c) for c in commands)


_PER_ROW = 12
#: Each page's keys: what is on it, its hint, and what it types.
_PAGES = (
    ("Common", tuple((label, tip, kind) for label, kind, tip in _STRUCT_BUTTONS) + _symbols((
        "\\pm", "\\times", "\\div", "\\alpha", "\\beta", "\\gamma", "\\delta", "\\theta", "\\lambda", "\\mu", "\\pi", "\\sigma",
        "\\phi", "\\omega", "\\infty"))),
    ("Greek", _symbols(GREEK)),
    ("Relations", _symbols(RELATIONS)),
    ("Arrows", _symbols(ARROWS)),
)


class _EquationInput(FormulaView):
    """Focusable surface that sends keys to the model."""

    def __init__(self, dialog: "EquationDialog", renderer: Optional[Callable]) -> None:
        super().__init__(dialog, renderer=renderer)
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


class EquationDialog(DialogShell):
    def __init__(
        self,
        parent: Optional[QWidget] = None,
        *,
        renderer: Optional[Callable] = None,
        display: bool = False,
    ) -> None:
        super().__init__("Equation", parent=parent)
        self.resize(600, 408)
        self.editor = EquationEditor()

        pills = QHBoxLayout()
        pills.setSpacing(4)
        group = QButtonGroup(self)
        self.page_buttons: list[QPushButton] = []
        self.pages = QStackedWidget(self)
        self.pages.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.keys: list[QToolButton] = []
        for name, keys in _PAGES:
            pill = QPushButton(name, self)
            pill.setObjectName("ghostButton")
            pill.setCheckable(True)
            pill.setAutoDefault(False)
            pill.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # typing stays in the equation
            pill.clicked.connect(lambda _c=False, i=len(self.page_buttons): self.pages.setCurrentIndex(i))
            group.addButton(pill)
            self.page_buttons.append(pill)
            pills.addWidget(pill)
            self.pages.addWidget(self._page(keys))
        self.page_buttons[0].setChecked(True)
        pills.addStretch(1)
        self.body.addLayout(pills)
        self.body.addWidget(self.pages)

        self.input = _EquationInput(self, renderer)
        self.lbl_render = self.input.picture
        self.lbl_latex = QLabel("", self.input)
        self.lbl_latex.setObjectName("captionLabel")
        self.lbl_latex.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_latex.setTextFormat(Qt.TextFormat.PlainText)  # LaTeX like a<b is not HTML
        self.lbl_latex.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_latex.setWordWrap(True)
        self.input.box.addWidget(self.lbl_latex)
        self.body.addWidget(self.input, 1)

        hint = QLabel("Type / for a fraction, ^ for a power, _ for an index, or \\alpha for α.", self)
        hint.setObjectName("softText")
        hint.setToolTip("Arrow keys and Tab move between the parts, Backspace deletes, Enter inserts")
        hint.setWordWrap(True)
        self.body.addWidget(hint)

        self.rad_inline, self.rad_display = place_pills(self, self.buttons, display=display)
        self.add_button("Cancel", "ghostButton").clicked.connect(self.reject)
        self.btn_insert = self.add_button("Insert", "primaryButton")
        self.btn_insert.clicked.connect(self.accept)
        self.input.setFocus()
        self.refresh()

    def _page(self, keys) -> QWidget:
        page = QWidget(self.pages)
        grid = QGridLayout(page)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(4)
        for i, (label, tip, kind) in enumerate(keys):
            fn = (lambda c=kind: self._symbol(c)) if tip == kind else (lambda k=kind: self._structure(k))
            grid.addWidget(self._button(label, tip, fn), i // _PER_ROW, i % _PER_ROW)
        grid.setColumnStretch(_PER_ROW, 1)
        grid.setRowStretch(2, 1)
        return page

    def _button(self, text: str, tip: str, fn) -> QToolButton:
        b = QToolButton(self)
        b.setObjectName("symbolKey")
        b.setText(text)
        b.setToolTip(tip)
        b.setAccessibleName(tip)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # typing focus stays on the equation
        b.clicked.connect(lambda _c=False: fn())
        self.keys.append(b)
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
        tex = self.editor.latex(placeholder="\\boxdot")  # matplotlib mathtext has no \\square
        self.input.show_formula(tex if self.editor.latex() else "", self.editor.latex(placeholder="□"))
        self.btn_insert.setEnabled(bool(self.latex()))
