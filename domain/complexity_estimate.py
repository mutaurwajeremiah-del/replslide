"""Expected Big O from reading the code: a classroom estimate, not a proof. Pure, no Qt.

Rules a lecturer would use at the board:

* a loop over the input is n; loops inside loops multiply; a loop with constant bounds is 1;
* a loop whose control variable halves or doubles (binary search) is log n;
* a call costs what the called function costs (so a call inside a loop multiplies);
* recursion: one call on n-1 is n, two calls on n-1 is 2^n, one call on half is log n
  (times the work per call), two calls on halves with linear work is n log n (merge sort);
* ``sorted`` / ``.sort`` / ``qsort`` are n log n.

Extra space counts memory beyond the input: arrays sized by n (including slices and lists
built in a loop) and the recursion stack. Storage that only holds the program's input
(reading stdin into a list) is not extra.
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Callable, Iterable, Optional


# -- cost algebra -----------------------------------------------------------------


@dataclass(frozen=True, order=True)
class Cost:
    """n^poly · (log n)^log, or 2^n when ``exp``. Ordered by growth."""

    exp: bool = False
    poly: int = 0
    log: int = 0

    def __mul__(self, other: "Cost") -> "Cost":
        return Cost(self.exp or other.exp, self.poly + other.poly, self.log + other.log)

    @property
    def label(self) -> str:
        if self.exp:
            return "O(2ⁿ)"
        sup = {2: "²", 3: "³", 4: "⁴", 5: "⁵"}
        parts = []
        if self.poly == 1:
            parts.append("n")
        elif self.poly > 1:
            parts.append("n" + sup.get(self.poly, f"^{self.poly}"))
        if self.log == 1:
            parts.append("log n")
        elif self.log > 1:
            parts.append(f"log{sup.get(self.log, f'^{self.log}')} n")
        return "O(" + (" ".join(parts) if parts else "1") + ")"


ONE = Cost()
LOG = Cost(log=1)
N = Cost(poly=1)
NLOGN = Cost(poly=1, log=1)
EXP = Cost(exp=True)


def _max(costs: Iterable[Cost]) -> Cost:
    return max(costs, default=ONE)


@dataclass(frozen=True)
class Estimate:
    time: Cost
    space: Cost  # extra space (beyond the input)
    reasons: tuple[str, ...] = ()
    language: str = ""
    unknown: bool = False
    unknown_reason: str = ""

    @property
    def summary(self) -> str:
        if self.unknown:
            return f"? ({self.unknown_reason})" if self.unknown_reason else "? (undecided from static code)"
        return f"{self.time.label} time · {self.space.label} extra space"

    def model_name(self) -> str:
        """The Complexity Studio model this matches ("n log n", "n²" ...), or ''."""
        if self.unknown or self.time.exp:
            return ""
        return self.time.label[2:-1]


@dataclass
class _Recursion:
    calls: int = 0
    halves: bool = False


@dataclass
class _Facts:
    reasons: list[str] = field(default_factory=list)

    def note(self, text: str) -> None:
        if text not in self.reasons and len(self.reasons) < 6:
            self.reasons.append(text)


def _solve_recursion(work: Cost, rec: _Recursion) -> tuple[Cost, Cost, str]:
    """Time and stack depth of a recursive function (a small Master theorem)."""
    if rec.halves:
        depth = LOG
        if rec.calls <= 1:
            if work.poly == 0 and not work.exp:
                return work * LOG, depth, "recursion on half the input (like binary search)"
            return work, depth, "recursion on half the input"
        if rec.calls == 2:
            if work.poly == 0 and not work.exp:
                return N, depth, "two recursive calls on halves"
            if work.poly == 1:
                return work * LOG, depth, "two recursive calls on halves plus linear work (divide and conquer)"
            return work, depth, "two recursive calls on halves"
        return Cost(poly=max(work.poly, 2), log=work.log), depth, f"{rec.calls} recursive calls on halves"
    depth = N
    if rec.calls >= 2:
        return EXP, depth, f"{rec.calls} recursive calls on n-1 (the calls branch)"
    return work * N, depth, "recursion on n-1"


# -- Python -----------------------------------------------------------------------

_PY_NLOGN = {"sorted"}
_PY_LINEAR_CALLS = {"sum", "max", "min", "list", "set", "tuple", "dict", "any", "all", "reversed", "heapify"}
_PY_NLOGN_METHODS = {"sort"}
_PY_LOG_FUNCS = {"bisect_left", "bisect_right", "bisect", "insort", "insort_left", "insort_right", "heappush", "heappop"}
_PY_LINEAR_METHODS = {"index", "count", "remove", "insert", "copy", "extend", "join", "split", "reverse"}
_PY_DYNAMIC_CALLS = {"eval", "exec", "__import__"}
_INPUT_HINTS = ("input(", "stdin", ".read(", "readline", "readlines", "argv")


_INPUT_NAMES = frozenset({"input", "stdin", "argv"})
_INPUT_ATTRS = frozenset({"stdin", "read", "readline", "readlines", "argv"})


def _reads_input(node: ast.AST) -> bool:
    """Same test as looking for _INPUT_HINTS in the source text, without unparsing it
    (ast.unparse of every assignment made a 34 kB data file take 0.4 s on the UI thread)."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id in _INPUT_NAMES:
            return True
        if isinstance(sub, ast.Attribute) and sub.attr in _INPUT_ATTRS:
            return True
    return False


def _src(node: ast.AST) -> str:
    try:
        return ast.unparse(node)
    except Exception:  # pragma: no cover - unparse is total for parsed trees
        return ""


def _halving_text(text: str) -> bool:
    t = text.replace(" ", "")
    return any(k in t for k in ("//2", "/2", ">>1", "mid", "*2", "<<1", "//=2", "/=2", ">>=1", "*=2"))


def _is_constant_range(node: ast.For) -> bool:
    it = node.iter
    if isinstance(it, ast.Call) and isinstance(it.func, ast.Name) and it.func.id == "range":
        return all(isinstance(a, ast.Constant) for a in it.args)
    return isinstance(it, (ast.Tuple, ast.List, ast.Set)) and len(getattr(it, "elts", [])) <= 16


class _PyAnalyzer:
    def __init__(self, tree: ast.Module) -> None:
        self.tree = tree
        self.funcs: dict[str, ast.AST] = {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.funcs.setdefault(node.name, node)
        self.facts = _Facts()
        self.unknown_reason: str = ""
        self.input_names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and _reads_input(node.value):
                self.input_names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        self._time: dict[str, Cost] = {}
        self._space: dict[str, Cost] = {}
        self._busy: set[str] = set()

    # time ------------------------------------------------------------------
    def _call_name(self, call: ast.Call) -> tuple[Optional[str], Optional[str]]:
        f = call.func
        if isinstance(f, ast.Name):
            return f.id, None
        if isinstance(f, ast.Attribute):
            return None, f.attr
        return None, None

    def _expr_time(self, node: ast.AST, current: Optional[str], rec: Optional[_Recursion]) -> Cost:
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            loop = ONE
            head_costs = [ONE]
            for g in node.generators:
                head_costs.append(self._expr_time(g.iter, current, rec))
                for cond in g.ifs:
                    head_costs.append(self._expr_time(cond, current, rec))
                if not (
                    isinstance(g.iter, ast.Call)
                    and isinstance(g.iter.func, ast.Name)
                    and g.iter.func.id == "range"
                    and all(isinstance(a, ast.Constant) for a in g.iter.args)
                ):
                    loop = loop * N
            if isinstance(node, ast.DictComp):
                body_cost = _max([
                    self._expr_time(node.key, current, rec),
                    self._expr_time(node.value, current, rec),
                ])
            else:
                body_cost = self._expr_time(node.elt, current, rec)
            return _max([*head_costs, loop * body_cost])
        costs = [ONE]
        if isinstance(node, ast.Call):
            name, method = self._call_name(node)
            if name is not None and name == current and rec is not None:
                rec.calls += 1
                if any(_halving_text(_src(a)) for a in list(node.args) + [k.value for k in node.keywords]):
                    rec.halves = True
            elif name in self.funcs and name != current:
                costs.append(self.function_time(name))
            elif name in _PY_NLOGN or method in _PY_NLOGN_METHODS:
                costs.append(NLOGN)
                self.facts.note("sorting is n log n")
            elif name in _PY_LOG_FUNCS or method in _PY_LOG_FUNCS:
                costs.append(LOG)
                self.facts.note(f"{name or method} is log n")
            elif name in _PY_DYNAMIC_CALLS:
                self.unknown_reason = f"dynamic {name}() makes complexity undecidable statically"
            elif name in _PY_LINEAR_CALLS and len(node.args) == 1:
                costs.append(N)  # max(a) scans a; max(a, b) compares two values
            elif method in _PY_LINEAR_METHODS:
                costs.append(N)
            for arg in node.args:
                costs.append(self._expr_time(arg, current, rec))
            for kw in node.keywords:
                costs.append(self._expr_time(kw.value, current, rec))
            costs.append(self._expr_time(node.func, current, rec))
            return _max(costs)
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
            costs.append(N)  # a slice copies
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                costs.append(self._expr_time(child, current, rec))
        return _max(costs)

    def _block_time(self, stmts, current: Optional[str], rec: Optional[_Recursion]) -> Cost:
        return _max(self._stmt_time(s, current, rec) for s in stmts)

    def _stmt_time(self, s: ast.stmt, current: Optional[str], rec: Optional[_Recursion]) -> Cost:
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom)):
            return ONE
        if isinstance(s, (ast.For, ast.AsyncFor)):
            inner = self._block_time(s.body + s.orelse, current, rec)
            head = self._expr_time(s.iter, current, rec)
            if _is_constant_range(s):
                factor = ONE
            else:
                factor = N
            return _max([head, factor * inner])
        if isinstance(s, ast.While):
            inner = self._block_time(s.body + s.orelse, current, rec)
            test_names = {n.id for n in ast.walk(s.test) if isinstance(n, ast.Name)}
            halving = False
            for sub in ast.walk(ast.Module(body=s.body, type_ignores=[])):
                if isinstance(sub, ast.AugAssign) and isinstance(sub.target, ast.Name) and sub.target.id in test_names:
                    if isinstance(sub.op, (ast.FloorDiv, ast.Div, ast.RShift, ast.Mult, ast.LShift)):
                        halving = True
                if isinstance(sub, ast.Assign):
                    targets = {t.id for t in sub.targets if isinstance(t, ast.Name)}
                    if targets & test_names and _halving_text(_src(sub.value)):
                        halving = True
            if halving:
                self.facts.note("a loop that halves its range is log n")
            elif isinstance(s.test, ast.Constant) and bool(s.test.value) is True:
                has_halving_inner = any(
                    _halving_text(_src(sub)) for sub in ast.walk(ast.Module(body=s.body, type_ignores=[]))
                )
                if not has_halving_inner:
                    self.unknown_reason = "while True loop iterations depend on runtime data"
            return (LOG if halving else N) * inner
        children = []
        for name in ("body", "orelse", "finalbody", "handlers"):
            part = getattr(s, name, None)
            if isinstance(part, list) and part and isinstance(part[0], (ast.stmt, ast.excepthandler)):
                for item in part:
                    if isinstance(item, ast.excepthandler):
                        children.append(self._block_time(item.body, current, rec))
                    else:
                        children.append(self._stmt_time(item, current, rec))
        exprs = [v for v in ast.iter_child_nodes(s) if isinstance(v, ast.expr)]
        return _max(children + [self._expr_time(e, current, rec) for e in exprs])

    def function_time(self, name: str) -> Cost:
        if name in self._time:
            return self._time[name]
        if name in self._busy:  # mutual recursion: count the call once
            return N
        self._busy.add(name)
        fn = self.funcs[name]
        rec = _Recursion()
        work = self._block_time(fn.body, name, rec)
        if rec.calls:
            time, depth, why = _solve_recursion(work, rec)
            self.facts.note(f"{name}: {why}")
            self._space[name] = depth
        else:
            time = work
        self._busy.discard(name)
        self._time[name] = time
        return time

    # space -----------------------------------------------------------------
    def _alloc(self, node: ast.AST, loop: Cost) -> Cost:
        """Extra space a statement or expression allocates, ``loop`` = enclosing repetition."""
        costs = [ONE]
        text = _src(node)
        if any(h in text for h in _INPUT_HINTS):
            return ONE  # holds the program's input: not extra
        for sub in ast.walk(node):
            if isinstance(sub, (ast.ListComp, ast.SetComp, ast.DictComp)):
                elt = getattr(sub, "elt", None) or getattr(sub, "value", None)
                inner = Cost(poly=1) if elt is not None and self._builds_list(elt) else ONE
                costs.append(Cost(poly=len(sub.generators)) * inner)
            elif isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.Mult) and isinstance(sub.left, (ast.List, ast.Tuple)):
                if not isinstance(sub.right, ast.Constant):
                    costs.append(N)
            elif isinstance(sub, ast.Subscript) and isinstance(sub.slice, ast.Slice):
                if not (isinstance(sub.value, ast.Name) and sub.value.id in self.input_names):
                    costs.append(N)  # a slice of the input is still the input
            elif isinstance(sub, ast.Call):
                name, method = self._call_name(sub)
                if name in {"list", "sorted", "set", "dict", "tuple"} and sub.args:
                    costs.append(N)
                elif method in {"append", "add", "extend", "insert"}:
                    costs.append(loop)
                elif method == "copy":
                    costs.append(N)
        return _max(costs)

    @staticmethod
    def _builds_list(node: ast.AST) -> bool:
        return isinstance(node, (ast.ListComp, ast.List)) or (
            isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult) and isinstance(node.left, ast.List)
        )

    def _block_space(self, stmts, loop: Cost) -> Cost:
        costs = [ONE]
        for s in stmts:
            if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(s, (ast.For, ast.AsyncFor, ast.While)):
                factor = ONE if isinstance(s, ast.For) and _is_constant_range(s) else N
                costs.append(self._block_space(s.body + s.orelse, loop * factor))
                continue
            nested = []
            for name in ("body", "orelse", "finalbody"):
                part = getattr(s, name, None)
                if isinstance(part, list) and part and isinstance(part[0], ast.stmt):
                    nested.append(self._block_space(part, loop))
            costs.extend(nested)
            for e in ast.iter_child_nodes(s):
                if isinstance(e, ast.expr):
                    costs.append(self._alloc(e, loop))
        return _max(costs)

    def program(self) -> tuple[Cost, Cost]:
        module = [s for s in self.tree.body]
        time = self._block_time(module, None, None)
        # Calls from outside a function itself (module body or another function); exclude self-recursion.
        called_outside: set[str] = set()
        for s in module:
            if not isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for n in ast.walk(s):
                    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
                        called_outside.add(n.func.id)
        for fname, fn in self.funcs.items():
            for n in ast.walk(fn):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id != fname:
                    called_outside.add(n.func.id)
        for name in self.funcs:  # root / library functions (not called from outside): include cost
            if name not in called_outside:
                time = _max([time, self.function_time(name)])
        space = self._block_space(module, ONE)
        for name, fn in self.funcs.items():
            self.function_time(name)
            space = _max([space, self._block_space(fn.body, ONE), self._space.get(name, ONE)])
        return time, space


def estimate_python(source: str) -> Optional[Estimate]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return None
    a = _PyAnalyzer(tree)
    time, space = a.program()
    _explain_loops(a.facts, time)
    return Estimate(
        time,
        space,
        tuple(a.facts.reasons),
        "Python",
        unknown=bool(a.unknown_reason),
        unknown_reason=a.unknown_reason,
    )


# -- C ----------------------------------------------------------------------------

_C_KEYWORDS = {"if", "for", "while", "switch", "return", "sizeof", "do", "else", "case", "catch"}
_FUNC_RE = re.compile(
    r"\b([A-Za-z_]\w*)\s*\(([^;{}()]*(?:\([^()]*\)[^;{}()]*)*)\)(?:\s*(?:const|noexcept|override|final))*\s*\{"
)
_INPUT_C = ("scanf", "fread", "getchar", "fgets", "getline", "argv", "cin")


def _strip_c(source: str) -> str:
    out = re.sub(r"/\*.*?\*/", " ", source, flags=re.S)
    out = re.sub(r"//[^\n]*", " ", out)
    out = re.sub(r'"(?:\\.|[^"\\])*"', '""', out)
    out = re.sub(r"'(?:\\.|[^'\\])*'", "''", out)
    out = re.sub(r"^\s*#[^\n]*", " ", out, flags=re.M)
    out = re.sub(r"\btemplate\s*<[^>]*>", " ", out)
    return out


def _match(text: str, i: int, open_c: str, close_c: str) -> int:
    """Index just past the bracket that closes the one at ``i``."""
    depth = 0
    for j in range(i, len(text)):
        if text[j] == open_c:
            depth += 1
        elif text[j] == close_c:
            depth -= 1
            if depth == 0:
                return j + 1
    return len(text)


def _statement_end(text: str, i: int) -> int:
    """End of the statement starting at ``i`` (a block or up to its ``;``)."""
    while i < len(text) and text[i].isspace():
        i += 1
    if i < len(text) and text[i] == "{":
        return _match(text, i, "{", "}")
    m = re.match(r"(for|while|if)\b\s*\(", text[i:])
    if m:
        head_end = _match(text, i + m.end() - 1, "(", ")")
        end = _statement_end(text, head_end)
        rest = text[end:]
        if m.group(1) == "if":
            e = re.match(r"\s*else\b", rest)
            if e:
                return _statement_end(text, end + e.end())
        return end
    j = text.find(";", i)
    return len(text) if j < 0 else j + 1


_HALVING_C = re.compile(r"(/=\s*2\b|>>=\s*1\b|\*=\s*2\b|<<=\s*1\b|=\s*[^;]*\bmid\b|/\s*2\b|>>\s*1\b)")
_CONST_FOR = re.compile(r"^[^;]*;\s*\w+\s*[<>]=?\s*\d+\s*;")


class _CAnalyzer:
    def __init__(self, source: str) -> None:
        self.text = _strip_c(source)
        self.funcs: dict[str, str] = {}
        self.params: dict[str, str] = {}
        for m in _FUNC_RE.finditer(self.text):
            name = m.group(1)
            if name in _C_KEYWORDS:
                continue
            start = m.end() - 1
            body = self.text[start + 1:_match(self.text, start, "{", "}") - 1]
            self.funcs.setdefault(name, body)
            self.params.setdefault(name, m.group(2))
        self.facts = _Facts()
        self.unknown_reason: str = ""
        self._time: dict[str, Cost] = {}
        self._depth: dict[str, Cost] = {}
        self._busy: set[str] = set()
        if re.search(r"\(\s*\*\s*\w+\s*\)\s*\(", self.text):
            self.unknown_reason = "indirect function-pointer calls make complexity undecidable statically"

    def _calls(self, text: str, current: Optional[str], rec: Optional[_Recursion]) -> Cost:
        costs = [ONE]
        for m in re.finditer(r"\b([A-Za-z_]\w*)\s*\(", text):
            name = m.group(1)
            if name in _C_KEYWORDS:
                continue
            args = text[m.end() - 1:_match(text, m.end() - 1, "(", ")")]
            if name == current and rec is not None:
                rec.calls += 1
                if _HALVING_C.search(args) or re.search(r"\bmid\b", args):
                    rec.halves = True
            elif name in self.funcs and name != current:
                costs.append(self.function_time(name))
            elif name in {"qsort", "sort", "stable_sort", "partial_sort"}:
                costs.append(NLOGN)
                self.facts.note(f"{name} is n log n")
            elif name in {"lower_bound", "upper_bound", "binary_search", "equal_range"}:
                costs.append(LOG)
                self.facts.note(f"{name} is log n")
            elif name in {"memcpy", "memmove", "memset", "strlen", "strcpy", "strcmp", "reverse", "fill", "accumulate"}:
                costs.append(N)
        if rec is not None and not rec.halves and re.search(r"\b\w+\s*=\s*[^;]*(?:/\s*2\b|>>\s*1\b)", text):
            rec.halves = True
        return _max(costs)

    def block_time(self, text: str, current: Optional[str], rec: Optional[_Recursion]) -> Cost:
        costs = [ONE]
        i = 0
        plain = []
        while i < len(text):
            m = re.search(r"\b(for|while|do)\b", text[i:])
            if not m:
                plain.append(text[i:])
                break
            start = i + m.start()
            plain.append(text[i:start])
            kw = m.group(1)
            if kw == "do":
                body_end = _statement_end(text, start + 2)
                body = text[start + 2:body_end]
                w = re.match(r"\s*while\s*\(", text[body_end:])
                head = ""
                end = body_end
                if w:
                    head_start = body_end + w.end() - 1
                    head_end = _match(text, head_start, "(", ")")
                    head = text[head_start + 1:head_end - 1]
                    end = head_end
                factor = LOG if _HALVING_C.search(head + body) else N
                costs.append(factor * self.block_time(body, current, rec))
                i = end
                continue
            paren = text.find("(", start)
            head_end = _match(text, paren, "(", ")")
            head = text[paren + 1:head_end - 1]
            body_end = _statement_end(text, head_end)
            body = text[head_end:body_end]
            if kw == "for":
                parts = head.split(";")
                step = parts[2] if len(parts) > 2 else ""
                if _HALVING_C.search(step):
                    factor = LOG
                    self.facts.note("a loop whose counter halves or doubles is log n")
                elif _CONST_FOR.match(head + ";"):
                    factor = ONE
                else:
                    factor = N
            else:
                factor = LOG if _HALVING_C.search(body) else N
                if factor == LOG:
                    self.facts.note("a loop that halves its range is log n")
                elif re.fullmatch(r"\s*(?:1|true)\s*", head) and factor == N:
                    if any(tok in body for tok in ("scanf", "cin", "fgets", "getchar", "getline")):
                        self.unknown_reason = "input-driven while(true) loop has unbounded iterations"
            inner = _max([self.block_time(body, current, rec), self._calls(head, current, rec)])
            costs.append(factor * inner)
            i = body_end
        costs.append(self._calls(" ".join(plain), current, rec))
        return _max(costs)

    def function_time(self, name: str) -> Cost:
        if name in self._time:
            return self._time[name]
        if name in self._busy:
            return N
        self._busy.add(name)
        rec = _Recursion()
        work = self.block_time(self.funcs[name], name, rec)
        if rec.calls:
            time, depth, why = _solve_recursion(work, rec)
            self.facts.note(f"{name}: {why}")
            self._depth[name] = depth
        else:
            time = work
        self._busy.discard(name)
        self._time[name] = time
        return time

    def _space_of(self, name: str) -> Cost:
        body = self.funcs[name]
        costs = [self._depth.get(name, ONE)]
        for m in re.finditer(r"\b(malloc|calloc|realloc)\s*\(", body):
            args = body[m.end() - 1:_match(body, m.end() - 1, "(", ")")]
            sized = re.sub(r"sizeof\s*\([^()]*\)|sizeof\s+\w+|\b\d+\b", "", args)
            if not re.search(r"[A-Za-z_]\w*", sized):
                continue
            owner = re.search(r"(\w+)\s*=\s*(?:\([^()]*\)\s*)?$", body[:m.start()])
            if owner and self._filled_from_input(body, owner.group(1)):
                continue  # an array the input is read into is the input, not extra space
            costs.append(N)
        if re.search(r"\b(?:int|long|double|float|char|short|unsigned)\s+\w+\s*\[\s*[A-Za-z_]\w*\s*\]", body):
            costs.append(N)  # a variable-length array
        for m in re.finditer(r"\bnew\s+\w+(?:\s*<[^>]*>)?\s*\[\s*[A-Za-z_]\w*[^]]*\]", body):
            owner = re.search(r"(\w+)\s*=\s*$", body[:m.start()])
            if owner and self._filled_from_input(body, owner.group(1)):
                continue
            costs.append(N)
        for m in re.finditer(r"\b(?:std::)?vector\s*<[^>]+>\s+(\w+)\s*(?:\([^)]*[A-Za-z_]\w*[^)]*\)|;|=)", body):
            var = m.group(1)
            if self._filled_from_input(body, var):
                continue
            if "(" in m.group(0) or re.search(rf"\b{re.escape(var)}\.(?:push_back|emplace_back|resize|assign)\b", body):
                costs.append(N)
        return _max(costs)

    @staticmethod
    def _filled_from_input(body: str, var: str) -> bool:
        for m in re.finditer(r"\b(?:scanf|fscanf|fread|fgets|getline)\s*\(", body):
            args = body[m.end() - 1:_match(body, m.end() - 1, "(", ")")]
            if re.search(rf"\b{re.escape(var)}\b", args):
                return True
        if re.search(rf"\b(?:std::)?cin\s*>>[^\n;]*\b{re.escape(var)}\b", body):
            return True
        return False

    def program(self) -> tuple[Cost, Cost]:
        for name in self.funcs:
            self.function_time(name)
        if "main" in self.funcs:
            time = self._time["main"]
            reachable = self._reachable("main")
        else:
            time = _max(self._time.values())
            reachable = set(self.funcs)
        space = _max(self._space_of(n) for n in reachable)
        return time, space

    def _reachable(self, root: str) -> set[str]:
        seen = {root}
        todo = [root]
        while todo:
            body = self.funcs[todo.pop()]
            for m in re.finditer(r"\b([A-Za-z_]\w*)\s*\(", body):
                n = m.group(1)
                if n in self.funcs and n not in seen:
                    seen.add(n)
                    todo.append(n)
        return seen


def estimate_c(source: str) -> Optional[Estimate]:
    a = _CAnalyzer(source)
    if not a.funcs:
        if _strip_c(source).strip():
            return Estimate(ONE, ONE, ("no functions recognised cleanly",), "C", unknown=True, unknown_reason="could not isolate C/C++ functions")
        return None
    time, space = a.program()
    _explain_loops(a.facts, time)
    return Estimate(
        time,
        space,
        tuple(a.facts.reasons),
        "C",
        unknown=bool(a.unknown_reason),
        unknown_reason=a.unknown_reason,
    )


def _explain_loops(facts: _Facts, time: Cost) -> None:
    if not time.exp and time.poly >= 2 and not any("recurs" in r for r in facts.reasons):
        facts.note(f"{time.poly} loops over the input, one inside the other")
    elif time == N and not facts.reasons:
        facts.note("one pass over the input")
    elif time == ONE and not facts.reasons:
        facts.note("no loop depends on the input size")


_ESTIMATORS: dict[str, Callable[[str], Optional[Estimate]]] = {
    ".py": estimate_python,
    ".pyw": estimate_python,
    ".c": estimate_c,
    ".h": estimate_c,
    ".cpp": estimate_c,
    ".cc": estimate_c,
}


MAX_SOURCE_CHARS = 100_000


def estimate_file(path: str, source: str) -> Optional[Estimate]:
    """Estimate for a Python or C/C++ source file; None for other files or unreadable code."""
    fn = _ESTIMATORS.get(PurePath(path).suffix.lower())
    if fn is None:
        return None
    if len(source) > MAX_SOURCE_CHARS:
        # Lesson code is small; a data dump or generated file is not worth freezing the
        # window for (a 5 MB file took over 80 s here before this limit).
        return None
    try:
        return fn(source)
    except RecursionError:
        return None
