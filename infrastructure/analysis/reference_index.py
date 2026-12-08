from __future__ import annotations

# NOTE: Reference files are opened strictly read-only ("rb") and indexed via AST (Python) or lexical scan (C).
import ast
import hashlib
import keyword
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Mapping, Optional, Tuple

from contracts.errors import ValidationError

_IDENT_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
_C_INCLUDE_RE = re.compile(r'^\s*#\s*include\s*[<"]([^>"]+)[>"]')
_C_DEFINE_RE = re.compile(r"^\s*#\s*define\s+([A-Za-z_][A-Za-z0-9_]*)\b")
_C_CALL_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_C_FLOW_RE = re.compile(r"\b(for|while|if|switch|return)\b")
_PY_FLOW_RE = re.compile(r"\b(for|while|if|return|try|with)\b")

_C_CONTROL_KEYWORDS = frozenset(
    {
        "if",
        "for",
        "while",
        "switch",
        "return",
        "sizeof",
        "else",
        "do",
        "case",
        "default",
        "break",
        "continue",
        "goto",
        "_Alignof",
        "_Generic",
        "_Static_assert",
    }
)

_C_RESERVED = _C_CONTROL_KEYWORDS | frozenset(
    {
        "auto",
        "const",
        "enum",
        "extern",
        "inline",
        "register",
        "restrict",
        "static",
        "struct",
        "typedef",
        "union",
        "volatile",
        "void",
        "char",
        "short",
        "int",
        "long",
        "float",
        "double",
        "signed",
        "unsigned",
        "bool",
        "_Bool",
    }
)


@dataclass(frozen=True)
class Symbol:
    """Structural summary of a symbol discovered in a reference file."""

    name: str
    kind: str
    signature: str
    file: str
    line: int
    end_line: int
    scope: Optional[str] = None
    doc: str = ""
    snippet: str = ""
    params: Tuple[str, ...] = ()
    calls: Tuple[str, ...] = ()
    flow: Mapping[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class IndexedReference:
    """Immutable snapshot of an indexed reference file."""

    path: str
    language: str
    sha256: str
    size_bytes: int
    mtime_ns: int
    read_only: bool
    lexical_only: bool
    symbols: Tuple[Symbol, ...]
    imports: Tuple[str, ...]
    identifiers: frozenset[str]


def _make_snippet(
    lines: list[str], start_line: int, end_line: int, max_lines: int = 12
) -> str:
    """Extract a bounded line snippet (1-based inclusive)."""
    s_idx = max(0, start_line - 1)
    e_idx = min(len(lines), end_line, s_idx + max_lines)
    return "\n".join(lines[s_idx:e_idx])


def _format_py_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """Render a normalized Python function signature with '=...' for defaults."""
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    pos_args = list(node.args.posonlyargs) + list(node.args.args)
    num_defaults = len(node.args.defaults)
    default_start = len(pos_args) - num_defaults

    parts: list[str] = []
    for idx, arg in enumerate(pos_args):
        if idx >= default_start:
            parts.append(f"{arg.arg}=...")
        else:
            parts.append(arg.arg)

    if node.args.vararg is not None:
        parts.append(f"*{node.args.vararg.arg}")

    for arg, kw_def in zip(node.args.kwonlyargs, node.args.kw_defaults):
        if kw_def is not None:
            parts.append(f"{arg.arg}=...")
        else:
            parts.append(arg.arg)

    if node.args.kwarg is not None:
        parts.append(f"**{node.args.kwarg.arg}")

    return f"{prefix} {node.name}({', '.join(parts)})"


def _extract_py_body_nodes(statements: list[ast.stmt]) -> list[ast.AST]:
    """Collect AST nodes inside a function body without descending into nested definitions."""
    collected: list[ast.AST] = []
    queue: list[ast.AST] = list(statements)
    while queue:
        current = queue.pop(0)
        collected.append(current)
        for child in ast.iter_child_nodes(current):
            if isinstance(
                child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            ):
                continue
            queue.append(child)
    return collected


def _extract_py_function_symbol(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    lines: list[str],
    path: str,
    scope: Optional[str],
    max_snippet_lines: int = 12,
) -> Symbol:
    """Build a Symbol from an AST function or method definition."""
    kind = "method" if scope is not None else "function"
    signature = _format_py_signature(node)
    line = node.lineno
    end_line = getattr(node, "end_lineno", None) or line
    raw_doc = ast.get_docstring(node) or ""
    doc = raw_doc.splitlines()[0].strip() if raw_doc else ""

    pos_args = list(node.args.posonlyargs) + list(node.args.args)
    param_names = [a.arg for a in pos_args]
    if node.args.vararg is not None:
        param_names.append(node.args.vararg.arg)
    param_names.extend(a.arg for a in node.args.kwonlyargs)
    if node.args.kwarg is not None:
        param_names.append(node.args.kwarg.arg)

    calls: list[str] = []
    flow: Counter[str] = Counter()
    for body_node in _extract_py_body_nodes(node.body):
        if isinstance(body_node, ast.Call):
            if isinstance(body_node.func, ast.Name):
                call_name = body_node.func.id
            elif isinstance(body_node.func, ast.Attribute):
                call_name = body_node.func.attr
            else:
                call_name = ""
            if call_name and call_name not in calls:
                calls.append(call_name)
        elif isinstance(body_node, (ast.For, ast.AsyncFor)):
            flow["for"] += 1
        elif isinstance(body_node, ast.While):
            flow["while"] += 1
        elif isinstance(body_node, ast.If):
            flow["if"] += 1
        elif isinstance(body_node, ast.Return):
            flow["return"] += 1
        elif isinstance(body_node, ast.Try):
            flow["try"] += 1
        elif isinstance(body_node, (ast.With, ast.AsyncWith)):
            flow["with"] += 1

    return Symbol(
        name=node.name,
        kind=kind,
        signature=signature,
        file=path,
        line=line,
        end_line=end_line,
        scope=scope,
        doc=doc,
        snippet=_make_snippet(lines, line, end_line, max_snippet_lines),
        params=tuple(param_names),
        calls=tuple(calls),
        flow=flow,
    )


def _index_python_lexical(
    text: str, path: str, max_snippet_lines: int = 12
) -> tuple[list[Symbol], list[str], frozenset[str]]:
    """Fallback lexical scanner for Python files with syntax errors."""
    lines = text.splitlines()
    symbols: list[Symbol] = []
    imports: list[str] = []
    def_re = re.compile(
        r"^(\s*)(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)"
    )
    class_re = re.compile(r"^(\s*)class\s+([A-Za-z_][A-Za-z0-9_]*)\b")
    import_re = re.compile(
        r"^\s*(?:from\s+([A-Za-z0-9_.]+)\s+import\s+([A-Za-z0-9_.,\s*]+)|import\s+([A-Za-z0-9_.,\s]+))"
    )

    for idx, line_text in enumerate(lines):
        lineno = idx + 1
        imp_m = import_re.match(line_text)
        if imp_m:
            mod = imp_m.group(1) or imp_m.group(3) or ""
            for part in mod.split(","):
                cleaned = part.strip().split(" ")[0]
                if cleaned and cleaned not in imports:
                    imports.append(cleaned)
            continue

        cls_m = class_re.match(line_text)
        if cls_m:
            name = cls_m.group(2)
            sig = line_text.strip().rstrip(":")
            symbols.append(
                Symbol(
                    name=name,
                    kind="class",
                    signature=sig,
                    file=path,
                    line=lineno,
                    end_line=lineno,
                    snippet=_make_snippet(lines, lineno, lineno, max_snippet_lines),
                )
            )
            continue

        def_m = def_re.match(line_text)
        if def_m:
            indent_len = len(def_m.group(1))
            name = def_m.group(2)
            raw_params = def_m.group(3)
            params: list[str] = []
            for p in raw_params.split(","):
                p_clean = p.split("=")[0].strip().lstrip("*")
                if p_clean and p_clean.isidentifier():
                    params.append(p_clean)
            end_line = lineno
            for scan_idx in range(idx + 1, len(lines)):
                s_line = lines[scan_idx]
                if not s_line.strip() or s_line.lstrip().startswith("#"):
                    continue
                if len(s_line) - len(s_line.lstrip()) <= indent_len:
                    break
                end_line = scan_idx + 1
            body_text = "\n".join(lines[idx + 1 : end_line])
            flow: Counter[str] = Counter(_PY_FLOW_RE.findall(body_text))
            calls = [
                c
                for c in dict.fromkeys(_C_CALL_RE.findall(body_text))
                if not keyword.iskeyword(c)
            ]
            sig = f"def {name}({', '.join(params)})"
            symbols.append(
                Symbol(
                    name=name,
                    kind="function",
                    signature=sig,
                    file=path,
                    line=lineno,
                    end_line=end_line,
                    snippet=_make_snippet(lines, lineno, end_line, max_snippet_lines),
                    params=tuple(params),
                    calls=tuple(calls),
                    flow=flow,
                )
            )

    kw_set = frozenset(keyword.kwlist)
    identifiers = frozenset(
        tok for tok in _IDENT_RE.findall(text) if tok not in kw_set
    )
    return (symbols, imports, identifiers)


def index_python(
    text: str, path: str
) -> tuple[list[Symbol], list[str], frozenset[str]]:
    """Index a Python source file using ast, falling back to lexical scan on SyntaxError."""
    symbols, imports, identifiers, _ = _index_python_with_mode(text, path)
    return (symbols, imports, identifiers)


def _index_python_with_mode(
    text: str, path: str, max_snippet_lines: int = 12
) -> tuple[list[Symbol], list[str], frozenset[str], bool]:
    """Return (symbols, imports, identifiers, lexical_only) for Python source."""
    try:
        tree = ast.parse(text, filename=path)
    except SyntaxError:
        syms, imps, idents = _index_python_lexical(text, path, max_snippet_lines)
        return (syms, imps, idents, True)

    lines = text.splitlines()
    symbols: list[Symbol] = []
    imports: list[str] = []
    identifiers: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            identifiers.add(node.id)
        elif isinstance(node, ast.arg):
            identifiers.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            identifiers.add(node.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in imports:
                    imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            for alias in node.names:
                entry = f"{mod}.{alias.name}" if mod else alias.name
                if entry not in imports:
                    imports.append(entry)

    for top_node in tree.body:
        if isinstance(top_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append(
                _extract_py_function_symbol(
                    top_node, lines, path, scope=None, max_snippet_lines=max_snippet_lines
                )
            )
        elif isinstance(top_node, ast.ClassDef):
            line = top_node.lineno
            end_line = getattr(top_node, "end_lineno", None) or line
            raw_doc = ast.get_docstring(top_node) or ""
            doc = raw_doc.splitlines()[0].strip() if raw_doc else ""
            bases = [
                ast.unparse(b) if hasattr(ast, "unparse") else ""
                for b in top_node.bases
            ]
            bases_str = f"({', '.join(b for b in bases if b)})" if bases else ""
            symbols.append(
                Symbol(
                    name=top_node.name,
                    kind="class",
                    signature=f"class {top_node.name}{bases_str}",
                    file=path,
                    line=line,
                    end_line=end_line,
                    scope=None,
                    doc=doc,
                    snippet=_make_snippet(lines, line, end_line, max_snippet_lines),
                )
            )
            for item in top_node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    symbols.append(
                        _extract_py_function_symbol(
                            item,
                            lines,
                            path,
                            scope=top_node.name,
                            max_snippet_lines=max_snippet_lines,
                        )
                    )
        elif isinstance(top_node, (ast.Assign, ast.AnnAssign)):
            targets: list[ast.expr] = []
            if isinstance(top_node, ast.Assign):
                targets = list(top_node.targets)
            elif isinstance(top_node.target, ast.Name):
                targets = [top_node.target]
            for tgt in targets:
                if isinstance(tgt, ast.Name):
                    line = top_node.lineno
                    end_line = getattr(top_node, "end_lineno", None) or line
                    sig = lines[line - 1].strip() if 1 <= line <= len(lines) else tgt.id
                    symbols.append(
                        Symbol(
                            name=tgt.id,
                            kind="variable",
                            signature=sig,
                            file=path,
                            line=line,
                            end_line=end_line,
                            scope=None,
                            snippet=_make_snippet(
                                lines, line, end_line, max_snippet_lines
                            ),
                        )
                    )

    return (symbols, imports, frozenset(identifiers), False)


def _blank_c_comments_and_strings(text: str) -> str:
    """Replace C comments and string/character literals with spaces while preserving line numbers."""
    chars = list(text)
    n = len(chars)
    i = 0

    while i < n:
        if chars[i] == "/" and i + 1 < n and chars[i + 1] == "/":
            while i < n and chars[i] != "\n":
                chars[i] = " "
                i += 1
            continue

        if chars[i] == "/" and i + 1 < n and chars[i + 1] == "*":
            chars[i] = " "
            chars[i + 1] = " "
            i += 2
            while i < n:
                if chars[i] == "*" and i + 1 < n and chars[i + 1] == "/":
                    chars[i] = " "
                    chars[i + 1] = " "
                    i += 2
                    break
                if chars[i] != "\n":
                    chars[i] = " "
                i += 1
            continue

        if chars[i] in ('"', "'"):
            quote = chars[i]
            chars[i] = " "
            i += 1
            while i < n:
                ch = chars[i]
                if ch == "\\":
                    chars[i] = " "
                    if i + 1 < n and chars[i + 1] != "\n":
                        chars[i + 1] = " "
                    i += 2
                    continue
                if ch == quote:
                    chars[i] = " "
                    i += 1
                    break
                if ch != "\n":
                    chars[i] = " "
                i += 1
            continue

        i += 1

    return "".join(chars)


def _parse_c_params(params_text: str) -> Tuple[str, ...]:
    """Extract parameter names as the last identifier in each comma-separated parameter."""
    stripped = params_text.strip()
    if not stripped or stripped == "void":
        return ()
    names: list[str] = []
    for part in stripped.split(","):
        idents = _IDENT_RE.findall(part)
        if idents:
            names.append(idents[-1])
    return tuple(names)


def _parse_c_function_header(header: str) -> Optional[tuple[str, str, Tuple[str, ...]]]:
    """Parse '<return_type> <name>(<params>)' returning (name, normalized_sig, param_names)."""
    norm = " ".join(header.split())
    if not norm.endswith(")"):
        return None

    depth = 0
    open_paren = -1
    for idx in range(len(norm) - 1, -1, -1):
        if norm[idx] == ")":
            depth += 1
        elif norm[idx] == "(":
            depth -= 1
            if depth == 0:
                open_paren = idx
                break
    if open_paren <= 0:
        return None

    prefix = norm[:open_paren].strip()
    params_str = norm[open_paren + 1 : -1].strip()
    prefix_idents = _IDENT_RE.findall(prefix)
    if len(prefix_idents) < 2:
        return None

    func_name = prefix_idents[-1]
    if func_name in _C_CONTROL_KEYWORDS or prefix.startswith("typedef "):
        return None

    params = _parse_c_params(params_str)
    return (func_name, norm, params)


def index_c(
    text: str, path: str, *, max_snippet_lines: int = 12
) -> tuple[list[Symbol], list[str], frozenset[str]]:
    """Conservatively index C source code via comment/string stripping and brace matching."""
    orig_lines = text.splitlines()
    cleaned = _blank_c_comments_and_strings(text)
    cleaned_lines = cleaned.splitlines(keepends=True)

    symbols: list[Symbol] = []
    imports: list[str] = []

    no_preproc_lines: list[str] = []
    idx = 0
    while idx < len(orig_lines):
        raw_line = orig_lines[idx]
        clean_line = cleaned_lines[idx] if idx < len(cleaned_lines) else ""
        lineno = idx + 1

        inc_m = _C_INCLUDE_RE.match(raw_line)
        if inc_m:
            header_name = inc_m.group(1).strip()
            if header_name not in imports:
                imports.append(header_name)

        def_m = _C_DEFINE_RE.match(clean_line)
        if def_m:
            macro_name = def_m.group(1)
            end_lineno = lineno
            while end_lineno <= len(orig_lines) and orig_lines[
                end_lineno - 1
            ].rstrip().endswith("\\"):
                end_lineno += 1
            end_lineno = min(end_lineno, len(orig_lines))
            sig = orig_lines[lineno - 1].strip()
            symbols.append(
                Symbol(
                    name=macro_name,
                    kind="macro",
                    signature=sig,
                    file=path,
                    line=lineno,
                    end_line=end_lineno,
                    snippet=_make_snippet(
                        orig_lines, lineno, end_lineno, max_snippet_lines
                    ),
                )
            )

        if clean_line.lstrip().startswith("#"):
            while idx < len(cleaned_lines):
                c_line = cleaned_lines[idx]
                no_preproc_lines.append(
                    "\n" if c_line.endswith("\n") else ""
                )
                if not orig_lines[idx].rstrip().endswith("\\"):
                    break
                idx += 1
        else:
            no_preproc_lines.append(clean_line)
        idx += 1

    scan_text = "".join(no_preproc_lines)

    line_starts: list[int] = [0]
    for pos, ch in enumerate(scan_text):
        if ch == "\n":
            line_starts.append(pos + 1)

    def offset_to_line(offset: int) -> int:
        lo = 0
        hi = len(line_starts) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            if line_starts[mid] <= offset:
                lo = mid + 1
            else:
                hi = mid - 1
        return max(1, lo)

    n = len(scan_text)
    i = 0
    stmt_start = 0

    while i < n:
        ch = scan_text[i]
        if ch == ";":
            header_slice = scan_text[stmt_start:i]
            non_ws = len(header_slice) - len(header_slice.lstrip())
            first_pos = stmt_start + non_ws
            header_clean = " ".join(header_slice.split())
            if header_clean:
                line_num = offset_to_line(first_pos)
                if header_clean.startswith("typedef "):
                    idents = _IDENT_RE.findall(header_clean)
                    if len(idents) >= 2:
                        symbols.append(
                            Symbol(
                                name=idents[-1],
                                kind="typedef",
                                signature=f"{header_clean};",
                                file=path,
                                line=line_num,
                                end_line=line_num,
                                snippet=_make_snippet(
                                    orig_lines, line_num, line_num, max_snippet_lines
                                ),
                            )
                        )
                else:
                    parsed = _parse_c_function_header(header_clean)
                    if parsed is not None:
                        fn_name, fn_sig, fn_params = parsed
                        symbols.append(
                            Symbol(
                                name=fn_name,
                                kind="function",
                                signature=fn_sig,
                                file=path,
                                line=line_num,
                                end_line=line_num,
                                snippet=_make_snippet(
                                    orig_lines, line_num, line_num, max_snippet_lines
                                ),
                                params=fn_params,
                            )
                        )
            i += 1
            stmt_start = i
            continue

        if ch == "{":
            header_slice = scan_text[stmt_start:i]
            non_ws = len(header_slice) - len(header_slice.lstrip())
            first_pos = stmt_start + non_ws
            header_clean = " ".join(header_slice.split())
            start_line = offset_to_line(first_pos if header_clean else i)

            depth = 1
            body_start = i + 1
            j = body_start
            while j < n and depth > 0:
                if scan_text[j] == "{":
                    depth += 1
                elif scan_text[j] == "}":
                    depth -= 1
                j += 1
            body_end = max(body_start, j - 1)
            end_line = offset_to_line(body_end)

            parsed_fn = _parse_c_function_header(header_clean)
            if parsed_fn is not None:
                fn_name, fn_sig, fn_params = parsed_fn
                body_str = scan_text[body_start:body_end]
                raw_calls = _C_CALL_RE.findall(body_str)
                calls = tuple(
                    dict.fromkeys(
                        c for c in raw_calls if c not in _C_CONTROL_KEYWORDS
                    )
                )
                flow: Counter[str] = Counter(_C_FLOW_RE.findall(body_str))
                symbols.append(
                    Symbol(
                        name=fn_name,
                        kind="function",
                        signature=fn_sig,
                        file=path,
                        line=start_line,
                        end_line=end_line,
                        snippet=_make_snippet(
                            orig_lines, start_line, end_line, max_snippet_lines
                        ),
                        params=fn_params,
                        calls=calls,
                        flow=flow,
                    )
                )
                i = j
                stmt_start = i
                continue

            tail_end = j
            while tail_end < n and scan_text[tail_end] not in (";", "{"):
                tail_end += 1
            tail_str = (
                scan_text[j:tail_end].strip()
                if tail_end < n and scan_text[tail_end] == ";"
                else ""
            )
            if tail_end < n and scan_text[tail_end] == ";":
                end_line = offset_to_line(tail_end)
                j = tail_end + 1

            if header_clean.startswith("typedef "):
                tail_idents = _IDENT_RE.findall(tail_str)
                header_idents = _IDENT_RE.findall(header_clean)
                td_name = (
                    tail_idents[-1]
                    if tail_idents
                    else (header_idents[-1] if header_idents else "typedef")
                )
                symbols.append(
                    Symbol(
                        name=td_name,
                        kind="typedef",
                        signature=f"{header_clean} {{ ... }} {tail_str};".strip(),
                        file=path,
                        line=start_line,
                        end_line=end_line,
                        snippet=_make_snippet(
                            orig_lines, start_line, end_line, max_snippet_lines
                        ),
                    )
                )
            elif "struct" in _IDENT_RE.findall(header_clean):
                idents = _IDENT_RE.findall(header_clean)
                st_name = idents[-1] if idents[-1] != "struct" else (tail_str or "struct")
                symbols.append(
                    Symbol(
                        name=st_name,
                        kind="struct",
                        signature=header_clean,
                        file=path,
                        line=start_line,
                        end_line=end_line,
                        snippet=_make_snippet(
                            orig_lines, start_line, end_line, max_snippet_lines
                        ),
                    )
                )
            elif "enum" in _IDENT_RE.findall(header_clean):
                idents = _IDENT_RE.findall(header_clean)
                en_name = idents[-1] if idents[-1] != "enum" else (tail_str or "enum")
                symbols.append(
                    Symbol(
                        name=en_name,
                        kind="enum",
                        signature=header_clean,
                        file=path,
                        line=start_line,
                        end_line=end_line,
                        snippet=_make_snippet(
                            orig_lines, start_line, end_line, max_snippet_lines
                        ),
                    )
                )

            i = j
            stmt_start = i
            continue

        i += 1

    symbols.sort(key=lambda s: (s.line, s.name))
    identifiers = frozenset(
        tok for tok in _IDENT_RE.findall(cleaned) if tok not in _C_RESERVED
    )
    return (symbols, imports, identifiers)


class ReferenceStore:
    """Read-only store that indexes reference source files and tracks versioned changes."""

    def __init__(
        self, *, max_bytes: int = 1_000_000, max_snippet_lines: int = 12
    ) -> None:
        """Initialise the reference store with size and snippet bounds."""
        self._max_bytes = max_bytes
        self._max_snippet_lines = max_snippet_lines
        self._entries: dict[str, IndexedReference] = {}
        self._version = 0

    @property
    def version(self) -> int:
        """Return the monotonically increasing reference_set_version."""
        return self._version

    def add(self, path: Path, language_id: str) -> IndexedReference:
        """Read and index a reference file in 'rb' mode without modifying it."""
        lang = language_id.strip().lower()
        if lang not in ("c", "python"):
            raise ValidationError(
                "REF_UNSUPPORTED",
                f"Language '{language_id}' is not supported for reference file '{path}'.",
                recovery_action="choose_supported_reference",
            )

        resolved = path.resolve()
        try:
            st = resolved.stat()
        except OSError as exc:
            raise ValidationError(
                "REF_UNSUPPORTED",
                f"Reference file '{path}' could not be accessed.",
                recovery_action="choose_another_file",
                cause=exc,
            ) from exc

        if st.st_size > self._max_bytes:
            raise ValidationError(
                "REF_TOO_LARGE",
                f"Reference file '{path}' exceeds the {self._max_bytes}-byte limit.",
                recovery_action="choose_smaller_file",
            )

        with open(resolved, "rb") as fh:
            raw = fh.read()

        if len(raw) > self._max_bytes:
            raise ValidationError(
                "REF_TOO_LARGE",
                f"Reference file '{path}' exceeds the {self._max_bytes}-byte limit.",
                recovery_action="choose_smaller_file",
            )

        if b"\x00" in raw[:8192]:
            raise ValidationError(
                "REF_BINARY",
                f"Reference file '{path}' appears to be a binary file.",
                recovery_action="choose_text_file",
            )

        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValidationError(
                "REF_BINARY",
                f"Reference file '{path}' is not valid UTF-8 text.",
                recovery_action="choose_utf8_file",
                cause=exc,
            ) from exc

        sha256 = hashlib.sha256(raw).hexdigest()
        key = str(resolved)
        entry = self._index_content(
            key, lang, text, sha256, len(raw), st.st_mtime_ns
        )
        self._entries[key] = entry
        self._version += 1
        return entry

    def _index_content(
        self,
        path_str: str,
        lang: str,
        text: str,
        sha256: str,
        size_bytes: int,
        mtime_ns: int,
    ) -> IndexedReference:
        """Run the language-appropriate indexer and construct an IndexedReference."""
        if lang == "python":
            lexical_only = False
            try:
                ast.parse(text, filename=path_str)
            except SyntaxError:
                lexical_only = True
            symbols, imports, identifiers = index_python(text, path_str)
        else:
            lexical_only = True
            symbols, imports, identifiers = index_c(text, path_str)

        if self._max_snippet_lines != 12:
            lines = text.splitlines()
            symbols = [
                replace(
                    s,
                    snippet=_make_snippet(
                        lines, s.line, s.end_line, self._max_snippet_lines
                    ),
                )
                for s in symbols
            ]

        return IndexedReference(
            path=path_str,
            language=lang,
            sha256=sha256,
            size_bytes=size_bytes,
            mtime_ns=mtime_ns,
            read_only=True,
            lexical_only=lexical_only,
            symbols=tuple(symbols),
            imports=tuple(imports),
            identifiers=identifiers,
        )

    def remove(self, path: Path) -> bool:
        """Remove a reference path from the store and increment version if present."""
        key = str(path.resolve())
        if key not in self._entries:
            return False
        del self._entries[key]
        self._version += 1
        return True

    def get(self, path: Path) -> Optional[IndexedReference]:
        """Return the IndexedReference for path, or None if not indexed."""
        return self._entries.get(str(path.resolve()))

    def all(self) -> list[IndexedReference]:
        """Return all indexed references in insertion order."""
        return list(self._entries.values())

    def missing(self) -> list[str]:
        """Return paths of indexed references that are currently missing on disk."""
        return [key for key in self._entries if not Path(key).exists()]

    def refresh(self) -> list[str]:
        """Re-index only entries whose size/mtime and SHA-256 changed; return changed paths."""
        changed: list[str] = []
        for key, entry in list(self._entries.items()):
            file_path = Path(key)
            if not file_path.exists():
                continue
            try:
                st = file_path.stat()
            except OSError:
                continue

            if st.st_size == entry.size_bytes and st.st_mtime_ns == entry.mtime_ns:
                continue

            if st.st_size > self._max_bytes:
                continue

            with open(file_path, "rb") as fh:
                raw = fh.read()

            if b"\x00" in raw[:8192]:
                continue
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue

            new_sha = hashlib.sha256(raw).hexdigest()
            if new_sha == entry.sha256:
                self._entries[key] = replace(entry, mtime_ns=st.st_mtime_ns)
                continue

            updated = self._index_content(
                key, entry.language, text, new_sha, len(raw), st.st_mtime_ns
            )
            self._entries[key] = updated
            changed.append(key)

        if changed:
            self._version += 1
        return changed
