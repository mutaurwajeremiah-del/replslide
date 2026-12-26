"""Structured equation editor model (P2-21). Pure, keyboard-driven, outputs LaTeX.

The equation is a tree of rows. Composite items (fraction, root, scripts, big operators,
brackets) own one or more slot rows. The cursor is a path of (item index, slot index)
steps from the root row plus a position inside the current row.

Keys (handled by ``EquationEditor.key``): characters insert; ``/`` fraction, ``^``
superscript, ``_`` subscript, ``(`` brackets; ``\\name`` + space inserts a command
(``\\alpha``, ``\\sum``, ``\\sqrt``…); Left/Right move through slots; Tab jumps to the
next slot; Backspace deletes (an empty structure is removed in one press).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional, Union


@dataclass
class Row:
    items: list["Node"] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not self.items


@dataclass
class Char:
    latex: str  # "x", "2", "+", "\\alpha"


@dataclass
class Frac:
    num: Row = field(default_factory=Row)
    den: Row = field(default_factory=Row)

    def slots(self) -> list[Row]:
        return [self.num, self.den]


@dataclass
class Sqrt:
    body: Row = field(default_factory=Row)

    def slots(self) -> list[Row]:
        return [self.body]


@dataclass
class Script:
    sup: Optional[Row] = None
    sub: Optional[Row] = None

    def slots(self) -> list[Row]:
        return [r for r in (self.sub, self.sup) if r is not None]


@dataclass
class BigOp:
    op: str  # \sum \prod \int \lim
    lower: Row = field(default_factory=Row)
    upper: Row = field(default_factory=Row)

    def slots(self) -> list[Row]:
        return [self.lower] if self.op == "\\lim" else [self.lower, self.upper]


@dataclass
class Paren:
    body: Row = field(default_factory=Row)
    left: str = "("
    right: str = ")"

    def slots(self) -> list[Row]:
        return [self.body]


Node = Union[Char, Frac, Sqrt, Script, BigOp, Paren]
_ENDS_WITH_COMMAND = re.compile(r"\\[A-Za-z]+$")
COMPOSITES = (Frac, Sqrt, Script, BigOp, Paren)

#: Palette groups (label shown, LaTeX inserted). No circle marks.
GREEK = ("\\alpha", "\\beta", "\\gamma", "\\delta", "\\epsilon", "\\theta", "\\lambda", "\\mu",
         "\\pi", "\\sigma", "\\phi", "\\omega", "\\Delta", "\\Sigma", "\\Omega")
OPERATORS = ("\\pm", "\\times", "\\div", "\\cdot", "\\leq", "\\geq", "\\neq", "\\approx", "\\infty",
             "\\to", "\\Rightarrow", "\\in", "\\forall", "\\exists", "\\partial", "\\nabla")
GLYPHS = {
    "\\alpha": "α", "\\beta": "β", "\\gamma": "γ", "\\delta": "δ", "\\epsilon": "ε", "\\theta": "θ",
    "\\lambda": "λ", "\\mu": "μ", "\\pi": "π", "\\sigma": "σ", "\\phi": "φ", "\\omega": "ω",
    "\\Delta": "Δ", "\\Sigma": "Σ", "\\Omega": "Ω", "\\pm": "±", "\\times": "×", "\\div": "÷",
    "\\cdot": "·", "\\leq": "≤", "\\geq": "≥", "\\neq": "≠", "\\approx": "≈", "\\infty": "∞",
    "\\to": "→", "\\Rightarrow": "⇒", "\\in": "∈", "\\forall": "∀", "\\exists": "∃",
    "\\partial": "∂", "\\nabla": "∇", "\\leftarrow": "←", "\\leftrightarrow": "↔", "\\Leftarrow": "⇐",
    "\\Leftrightarrow": "⇔", "\\mapsto": "↦", "\\uparrow": "↑", "\\downarrow": "↓", "\\subset": "⊂",
    "\\subseteq": "⊆", "\\notin": "∉", "\\equiv": "≡", "\\propto": "∝",
}
RELATIONS = ("\\leq", "\\geq", "\\neq", "\\approx", "\\equiv", "\\propto", "\\in", "\\notin", "\\subset", "\\subseteq",
             "\\forall", "\\exists", "\\cdot", "\\partial", "\\nabla")
ARROWS = ("\\to", "\\leftarrow", "\\leftrightarrow", "\\Rightarrow", "\\Leftarrow", "\\Leftrightarrow", "\\mapsto", "\\uparrow",
          "\\downarrow")
_UNICODE_TO_LATEX = {v: k for k, v in GLYPHS.items()}
_LATEX_SPECIALS = {"$": "\\$", "{": "\\{", "}": "\\}", "%": "\\%", "#": "\\#", "&": "\\&"}
STRUCTURES = ("frac", "sqrt", "sup", "sub", "\\sum", "\\prod", "\\int", "\\lim", "paren")


_READABLE = {**GLYPHS, "\\sum": "∑", "\\prod": "∏", "\\int": "∫", "\\lim": "lim", "\\ldots": "…", "\\cdots": "⋯",
             "\\le": "≤", "\\ge": "≥", "\\ne": "≠",
             **{f"\\{name}": name for name in ("sin", "cos", "tan", "log", "ln", "exp", "min", "max")}}
_SUPER = dict(zip("0123456789+-=()abcdefghijklmnoprstuvwxyz", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻ"))
_SUB = dict(zip("0123456789+-=()aehijklmnoprstuvx", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ"))
_FRAC = re.compile(r"\\[dt]?frac\{([^{}]*)\}\{([^{}]*)\}")
_ROOT = re.compile(r"\\sqrt\{([^{}]*)\}")
_SCRIPT = re.compile(r"([\^_])(?:\{([^{}]*)\}|([^\s{}\\\\]))")


def _together(text: str) -> str:
    """In brackets unless it is a single name or number: "2n" under a line is not "2"."""
    return text if len(text) <= 1 or re.fullmatch(r"\d+(\.\d+)?", text) else f"({text})"


def _is_factor(ch: str) -> bool:
    return bool(ch) and (ch.isalnum() or ch in "(√∑∏∫\\")


def _in_line(m: re.Match, text: str) -> str:
    """``text`` in place of a fraction or root, in brackets where it would run into what stands beside it."""
    before, after = m.string[: m.start()].rstrip()[-1:], m.string[m.end():].lstrip()[:1]
    joined = after in ("^", "_")
    if text.startswith("√"):
        joined = joined or _is_factor(after) and not text.endswith(")")
    else:
        joined = joined or _is_factor(after) or before.isalnum() or before in (")", "}")
    return f"({text})" if joined else text


def _script(m: re.Match) -> str:
    text, marks = m.group(2) if m.group(2) is not None else m.group(3), _SUPER if m.group(1) == "^" else _SUB
    if "+" in text and any(ch.isalpha() for ch in text) or any(ch not in marks for ch in text):
        return m.group(1).replace("^", "\x01").replace("_", "\x02") + _together(text)
    return "".join(marks[ch] for ch in text)


def readable(latex: str) -> str:
    """Simple LaTeX as one line of ordinary maths ("x²+y²"), for lists. Anything unusual stays LaTeX."""
    text = re.sub(r"\\(left|right|displaystyle)(?![A-Za-z])|\\!", "", latex.strip())
    text = re.sub(r"\\[,;]", " ", text).strip()
    text = re.sub(r"\\[A-Za-z]+", lambda m: _READABLE.get(m.group(), m.group()), text)
    before = ""
    while before != text:  # from the inside out
        before = text
        text = _FRAC.sub(lambda m: _in_line(m, f"{_together(m.group(1))}/{_together(m.group(2))}"), text)
        text = _ROOT.sub(lambda m: _in_line(m, f"√{_together(m.group(1))}"), text)
        text = _SCRIPT.sub(_script, text)
    text = text.replace("\x01", "^").replace("\x02", "_")
    return latex.strip() if any(ch in text for ch in "\\{}") else text


def _slots(node: Node) -> list[Row]:
    return node.slots() if isinstance(node, COMPOSITES) else []


class EquationEditor:
    def __init__(self) -> None:
        self.root = Row()
        self.path: list[tuple[int, int]] = []  # (item index in parent row, slot index)
        self.pos = 0
        self._command: Optional[str] = None  # text after a backslash, while typing

    # ------------------------------------------------------------------ navigation helpers

    def _row_at(self, path: list[tuple[int, int]]) -> Row:
        row = self.root
        for idx, slot in path:
            row = _slots(row.items[idx])[slot]
        return row

    @property
    def row(self) -> Row:
        return self._row_at(self.path)

    def _enter(self, idx: int, slot: int, at_end: bool = False) -> None:
        self.path.append((idx, slot))
        self.pos = len(self.row.items) if at_end else 0

    def _exit_after(self) -> None:
        idx, _slot = self.path.pop()
        self.pos = idx + 1

    def _exit_before(self) -> None:
        idx, _slot = self.path.pop()
        self.pos = idx

    # ------------------------------------------------------------------ movement

    def right(self) -> None:
        row = self.row
        if self.pos < len(row.items):
            node = row.items[self.pos]
            if _slots(node):
                self._enter(self.pos, 0)
            else:
                self.pos += 1
            return
        if not self.path:
            return
        idx, slot = self.path[-1]
        parent = self._row_at(self.path[:-1])
        if slot + 1 < len(_slots(parent.items[idx])):
            self.path[-1] = (idx, slot + 1)
            self.pos = 0
        else:
            self._exit_after()

    def left(self) -> None:
        row = self.row
        if self.pos > 0:
            node = row.items[self.pos - 1]
            if _slots(node):
                self._enter(self.pos - 1, len(_slots(node)) - 1, at_end=True)
            else:
                self.pos -= 1
            return
        if not self.path:
            return
        idx, slot = self.path[-1]
        if slot > 0:
            self.path[-1] = (idx, slot - 1)
            self.pos = len(self.row.items)
        else:
            self._exit_before()

    def tab(self) -> None:
        """Next slot of the current structure, or out past it."""
        if not self.path:
            self.pos = len(self.row.items)
            return
        idx, slot = self.path[-1]
        parent = self._row_at(self.path[:-1])
        if slot + 1 < len(_slots(parent.items[idx])):
            self.path[-1] = (idx, slot + 1)
            self.pos = 0
        else:
            self._exit_after()

    def backtab(self) -> None:
        """Previous slot of the current structure, or out in front of it (Shift+Tab)."""
        if not self.path:
            self.pos = 0
            return
        idx, slot = self.path[-1]
        if slot > 0:
            self.path[-1] = (idx, slot - 1)
            self.pos = len(self.row.items)
        else:
            self._exit_before()

    def home(self) -> None:
        self.pos = 0

    def end(self) -> None:
        self.pos = len(self.row.items)

    # ------------------------------------------------------------------ editing

    def insert_char(self, latex: str) -> None:
        self.row.items.insert(self.pos, Char(_UNICODE_TO_LATEX.get(latex, latex)))
        self.pos += 1

    def insert_structure(self, kind: str) -> None:
        row = self.row
        if kind in ("sup", "sub"):
            # Attach to an existing script right before the cursor when it has room.
            prev = row.items[self.pos - 1] if self.pos > 0 else None
            if isinstance(prev, Script) and getattr(prev, kind) is None:
                setattr(prev, kind, Row())
                self._enter(self.pos - 1, prev.slots().index(getattr(prev, kind)))
                return
            node: Node = Script(sup=Row()) if kind == "sup" else Script(sub=Row())
        elif kind == "frac":
            node = Frac()
            # Like most equation editors: a single preceding character becomes the numerator.
            if self.pos > 0 and isinstance(row.items[self.pos - 1], Char) and row.items[self.pos - 1].latex.isalnum():
                node.num.items.append(row.items.pop(self.pos - 1))
                self.pos -= 1
                row.items.insert(self.pos, node)
                self._enter(self.pos, 1)
                return
        elif kind == "sqrt":
            node = Sqrt()
        elif kind == "paren":
            node = Paren()
        elif kind in ("\\sum", "\\prod", "\\int", "\\lim"):
            node = BigOp(kind)
        else:
            raise ValueError(f"unknown structure '{kind}'")
        row.items.insert(self.pos, node)
        self._enter(self.pos, 0)

    def backspace(self) -> None:
        row = self.row
        if self.pos > 0:
            node = row.items[self.pos - 1]
            if _slots(node) and not all(s.is_empty() for s in _slots(node)):
                self._enter(self.pos - 1, len(_slots(node)) - 1, at_end=True)
                return
            del row.items[self.pos - 1]
            self.pos -= 1
            return
        if not self.path:
            return
        idx, slot = self.path[-1]
        parent = self._row_at(self.path[:-1])
        node = parent.items[idx]
        if isinstance(node, Script) and len(node.slots()) == 2 and node.slots()[slot].is_empty():
            # x_{}^{2}: drop just the empty sub/superscript, keep its filled sibling.
            if node.slots()[slot] is node.sub:
                node.sub = None
            else:
                node.sup = None
            self._exit_before()
            return
        self._exit_before()
        if all(s.is_empty() for s in _slots(node)):
            del parent.items[idx]

    def clear(self) -> None:
        self.__init__()

    # ------------------------------------------------------------------ keyboard

    def key(self, key: str, text: str = "") -> bool:
        """Handle one key. ``key`` names: Left Right Tab Backtab Home End Backspace Enter, else ``text``."""
        if text and any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
            text = ""  # Ctrl chords and other control characters never become LaTeX
        if key == "Enter":
            # Finish a pending \command (the dialog accepts afterwards).
            if self._command is not None:
                name = "\\" + self._command
                self._command = None
                self._apply_command(name)
            return False
        if self._command is not None:
            if text and text.isalpha():
                self._command += text
                return True
            if key == "Backspace":  # edit the command name, or cancel an empty one
                self._command = self._command[:-1] if self._command else None
                return True
            name = "\\" + self._command
            self._command = None
            self._apply_command(name)
            if key in ("Space",) or text == " ":
                return True
        nav = {"Left": self.left, "Right": self.right, "Tab": self.tab, "Backtab": self.backtab,
               "Home": self.home, "End": self.end, "Backspace": self.backspace}
        if key in nav:
            nav[key]()
            return True
        if not text:
            return False
        if text == "\\":
            self._command = ""
            return True
        if text == "/":
            self.insert_structure("frac")
        elif text == "^":
            self.insert_structure("sup")
        elif text == "_":
            self.insert_structure("sub")
        elif text == "(":
            self.insert_structure("paren")
        elif text == ")" and self.path and isinstance(self._parent_node(), Paren):
            self._exit_after()
        elif text == " ":
            return True  # spaces are layout in LaTeX maths
        else:
            for ch in text:
                # LaTeX specials typed as text are literal characters, never syntax (a bare
                # $ would also end the Notes math delimiters around the equation).
                self.insert_char(_LATEX_SPECIALS.get(ch, ch))
        return True

    @property
    def pending_command(self) -> Optional[str]:
        return self._command

    def _parent_node(self) -> Optional[Node]:
        if not self.path:
            return None
        idx, _ = self.path[-1]
        return self._row_at(self.path[:-1]).items[idx]

    def _apply_command(self, name: str) -> None:
        if name in ("\\frac",):
            self.insert_structure("frac")
        elif name in ("\\sqrt",):
            self.insert_structure("sqrt")
        elif name in ("\\sum", "\\prod", "\\int", "\\lim"):
            self.insert_structure(name)
        elif name != "\\":
            self.insert_char(name)

    # ------------------------------------------------------------------ LaTeX

    def latex(self, *, show_cursor: bool = False, placeholder: str = "") -> str:
        """LaTeX for the whole equation. ``show_cursor`` marks the caret with ``▮``; empty
        slots render as ``placeholder`` (e.g. ``\\square`` in previews)."""
        cursor = (tuple(self.path), self.pos) if show_cursor else None
        return _row_latex(self.root, (), cursor, placeholder).strip()


def _row_latex(row: Row, path: tuple, cursor, placeholder: str) -> str:
    out: list[str] = []
    for i, node in enumerate(row.items):
        if cursor is not None and cursor == (path, i):
            out.append("▮")
        out.append(_node_latex(node, path + ((i,),), cursor, placeholder))
    if cursor is not None and cursor == (path, len(row.items)):
        out.append("▮")
    text = ""
    for piece in out:
        if piece[:1].isalpha() and _ENDS_WITH_COMMAND.search(text):
            text += " "  # \alpha x, not \alphax
        text += piece
    if not text and placeholder:
        return placeholder
    return text


def _child_path(node_path: tuple, slot: int) -> tuple:
    (idx,) = node_path[-1]
    return node_path[:-1] + ((idx, slot),)


def _node_latex(node: Node, node_path: tuple, cursor, ph: str) -> str:
    def s(row: Row, slot: int) -> str:
        return "{" + _row_latex(row, _child_path(node_path, slot), cursor, ph) + "}"

    if isinstance(node, Char):
        return node.latex
    if isinstance(node, Frac):
        return "\\frac" + s(node.num, 0) + s(node.den, 1)
    if isinstance(node, Sqrt):
        return "\\sqrt" + s(node.body, 0)
    if isinstance(node, Script):
        out = ""
        slots = node.slots()
        if node.sub is not None:
            out += "_" + s(node.sub, slots.index(node.sub))
        if node.sup is not None:
            out += "^" + s(node.sup, slots.index(node.sup))
        return out
    if isinstance(node, BigOp):
        out = node.op + "_" + s(node.lower, 0)
        if node.op != "\\lim":
            out += "^" + s(node.upper, 1)
        return out + " "
    if isinstance(node, Paren):
        return "\\left" + node.left + _row_latex(node.body, _child_path(node_path, 0), cursor, ph) + "\\right" + node.right
    raise TypeError(node)
