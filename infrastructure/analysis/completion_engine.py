from __future__ import annotations

# NOTE: Deterministic reference-based candidate ranking with bounded local context and zero AI/network calls.
import difflib
import keyword
import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, Optional, Tuple

from domain.suggestion import Suggestion
from infrastructure.analysis.reference_index import (
    IndexedReference,
    ReferenceStore,
    Symbol,
)

DEFAULT_WEIGHTS: Mapping[str, float] = MappingProxyType(
    {
        "prefix_match": 0.30,
        "scope_relevance": 0.25,
        "symbol_similarity": 0.20,
        "syntax_compatibility": 0.15,
        "reference_proximity": 0.10,
    }
)

_IDENT_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
_TRAILING_IDENT_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)$")
_PY_SCOPE_RE = re.compile(r"^(\s*)(?:async\s+)?(def|class)\s+([A-Za-z_][A-Za-z0-9_]*)\b")
_PY_IMPORT_RE = re.compile(
    r"^\s*(?:from\s+([A-Za-z0-9_.]+)\s+import\s+([A-Za-z0-9_.,\s*]+)|import\s+([A-Za-z0-9_.,\s]+))"
)
_C_INCLUDE_RE = re.compile(r'^\s*#\s*include\s*[<"]([^>"]+)[>"]')
_C_FN_HEADER_RE = re.compile(
    r"^\s*(?:[A-Za-z_][A-Za-z0-9_*\s]+)\s+\*?([A-Za-z_][A-Za-z0-9_]*)\s*\([^;]*\)\s*\{?\s*$"
)
_DANGLING_OPS = ("+", "-", "*", "/", "%", "=", "&", "|", "^", "<", ">", ",", "\\")
_C_KEYWORDS = frozenset(
    {
        "if",
        "for",
        "while",
        "switch",
        "return",
        "int",
        "void",
        "char",
        "float",
        "double",
        "long",
        "short",
        "unsigned",
        "signed",
        "const",
        "static",
        "struct",
        "enum",
        "typedef",
        "else",
        "break",
        "continue",
        "sizeof",
    }
)
_PY_KEYWORDS = frozenset(keyword.kwlist)


@dataclass(frozen=True)
class ScopeInfo:
    """Enclosing lexical scope around the editor caret."""

    kind: str
    name: Optional[str]
    start_line: int
    indent: int


@dataclass(frozen=True)
class CompletionContext:
    """Bounded snapshot of the active document at the completion caret."""

    language: str
    revision: int
    line: int
    col: int
    prefix: str
    line_text: str
    before_cursor: str
    nearby: Tuple[str, ...]
    scope: ScopeInfo
    local_symbols: frozenset[str]
    imports: Tuple[str, ...]
    reference_set_version: int


def _detect_python_scope(lines: list[str], line: int, before_cursor: str) -> ScopeInfo:
    """Find the nearest enclosing Python def or class by indentation."""
    current_line = lines[line] if 0 <= line < len(lines) else ""
    if current_line.strip():
        cur_indent = len(current_line) - len(current_line.lstrip(" \t"))
    else:
        cur_indent = len(before_cursor)

    scan_limit = max(0, line - 500)
    for idx in range(line - 1, scan_limit - 1, -1):
        raw = lines[idx]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        m = _PY_SCOPE_RE.match(raw)
        if m:
            def_indent = len(m.group(1))
            if def_indent < cur_indent:
                kind = "function" if m.group(2) == "def" else "class"
                return ScopeInfo(
                    kind=kind,
                    name=m.group(3),
                    start_line=idx,
                    indent=def_indent,
                )
    return ScopeInfo(kind="module", name=None, start_line=0, indent=0)


def _detect_c_scope(lines: list[str], line: int) -> ScopeInfo:
    """Find the enclosing C function or block by scanning braces above the caret."""
    scan_limit = max(0, line - 500)
    brace_balance = 0
    outer_open_line: Optional[int] = None

    for idx in range(line, scan_limit - 1, -1):
        raw = lines[idx]
        for ch in reversed(raw):
            if ch == "}":
                brace_balance -= 1
            elif ch == "{":
                brace_balance += 1
                if brace_balance > 0:
                    outer_open_line = idx

    if outer_open_line is None or brace_balance <= 0:
        return ScopeInfo(kind="module", name=None, start_line=0, indent=0)

    for hdr_idx in range(outer_open_line, max(-1, outer_open_line - 4), -1):
        candidate_hdr = lines[hdr_idx]
        m = _C_FN_HEADER_RE.match(candidate_hdr)
        if m and m.group(1) not in _C_KEYWORDS:
            indent = len(candidate_hdr) - len(candidate_hdr.lstrip(" \t"))
            return ScopeInfo(
                kind="function",
                name=m.group(1),
                start_line=hdr_idx,
                indent=indent,
            )

    open_raw = lines[outer_open_line]
    open_indent = len(open_raw) - len(open_raw.lstrip(" \t"))
    return ScopeInfo(
        kind="block", name=None, start_line=outer_open_line, indent=open_indent
    )


def build_context(
    text: str,
    line: int,
    col: int,
    *,
    language: str,
    revision: int,
    reference_set_version: int,
    nearby_radius: int = 8,
) -> CompletionContext:
    """Construct a bounded CompletionContext around (line, col) in O(window) time."""
    lines = text.split("\n") if text else [""]
    safe_line = max(0, min(line, len(lines) - 1))
    line_text = lines[safe_line]
    safe_col = max(0, min(col, len(line_text)))
    before_cursor = line_text[:safe_col]

    m_pref = _TRAILING_IDENT_RE.search(before_cursor)
    prefix = m_pref.group(1) if m_pref else ""

    near_start = max(0, safe_line - max(0, nearby_radius))
    near_end = min(len(lines), safe_line + max(0, nearby_radius) + 1)
    nearby = tuple(lines[near_start:near_end])

    lang = language.strip().lower()
    if lang == "python":
        scope = _detect_python_scope(lines, safe_line, before_cursor)
        reserved = _PY_KEYWORDS
    else:
        scope = _detect_c_scope(lines, safe_line)
        reserved = _C_KEYWORDS

    win_start = max(0, safe_line - 250)
    win_end = min(len(lines), safe_line + 250)
    sample_lines = lines[:100] + lines[win_start:win_end]
    sample_text = "\n".join(sample_lines)
    local_symbols = frozenset(
        tok
        for tok in _IDENT_RE.findall(sample_text)
        if tok not in reserved and tok != prefix
    )

    imports: list[str] = []
    for imp_line in lines[:120]:
        if lang == "python":
            pm = _PY_IMPORT_RE.match(imp_line)
            if pm:
                mod = (pm.group(1) or pm.group(3) or "").strip()
                if mod and mod not in imports:
                    imports.append(mod)
        else:
            cm = _C_INCLUDE_RE.match(imp_line)
            if cm:
                hdr = cm.group(1).strip()
                if hdr and hdr not in imports:
                    imports.append(hdr)

    return CompletionContext(
        language=lang,
        revision=revision,
        line=safe_line,
        col=safe_col,
        prefix=prefix,
        line_text=line_text,
        before_cursor=before_cursor,
        nearby=nearby,
        scope=scope,
        local_symbols=local_symbols,
        imports=tuple(imports),
        reference_set_version=reference_set_version,
    )


def _is_syntactically_complete(candidate: str, max_lines: int) -> bool:
    """Return True if candidate has balanced brackets/quotes, no dangling operator, and fits max_lines."""
    stripped = candidate.strip()
    if not stripped:
        return False
    cand_lines = stripped.splitlines()
    if len(cand_lines) > max_lines:
        return False
    if any(stripped.endswith(op) for op in _DANGLING_OPS):
        return False

    pairs = {"(": ")", "[": "]", "{": "}"}
    closers = {")": "(", "]": "[", "}": "{"}
    stack: list[str] = []
    in_quote: Optional[str] = None
    escaped = False

    for ch in stripped:
        if in_quote is not None:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_quote:
                in_quote = None
            continue

        if ch in ('"', "'"):
            in_quote = ch
            continue

        if ch in pairs:
            stack.append(ch)
        elif ch in closers:
            if not stack or stack[-1] != closers[ch]:
                return False
            stack.pop()

    return in_quote is None and len(stack) == 0



def _language_family(language: str) -> str:
    """C and C++ share references (a C reference helps a .cpp file and vice versa)."""
    lang = (language or "").strip().lower()
    return "c" if lang in ("c", "cpp", "c++", "cxx", "cc") else lang


class CompletionEngine:
    """Deterministic completion engine ranking candidates from a ReferenceStore."""

    def __init__(
        self,
        store: ReferenceStore,
        *,
        weights: Mapping[str, float] = DEFAULT_WEIGHTS,
        max_candidate_lines: int = 3,
        min_score: float = 0.35,
    ) -> None:
        """Initialise the completion engine with normalised component weights."""
        self._store = store
        self._max_candidate_lines = max(1, max_candidate_lines)
        self._min_score = min_score
        self._weights = self._normalise_weights(weights)

    @staticmethod
    def _normalise_weights(weights: Mapping[str, float]) -> dict[str, float]:
        """Normalise component weights so they sum to 1.0."""
        keys = (
            "prefix_match",
            "scope_relevance",
            "symbol_similarity",
            "syntax_compatibility",
            "reference_proximity",
        )
        raw = {k: max(0.0, float(weights.get(k, 0.0))) for k in keys}
        total = sum(raw.values())
        if total <= 0.0:
            return dict(DEFAULT_WEIGHTS)
        return {k: v / total for k, v in raw.items()}

    def suggest(self, ctx: CompletionContext) -> Optional[Suggestion]:
        """Return the single highest-ranked Suggestion for ctx, or None."""
        ranked = self.rank(ctx)
        return ranked[0] if ranked else None

    def rank(self, ctx: CompletionContext) -> list[Suggestion]:
        """Return all valid suggestions above min_score ordered deterministically."""
        want = _language_family(ctx.language)
        references = [
            ref
            for ref in self._store.all()
            if not ctx.language or _language_family(ref.language) == want
        ]
        if not references:
            return []

        prefix = ctx.prefix
        prefix_lower = prefix.lower()
        line_stripped = ctx.before_cursor.strip()
        already_typed = ctx.line_text.strip()
        local_sample = sorted(ctx.local_symbols)[:40]

        results: list[Suggestion] = []
        seen_candidates: set[tuple[str, int, str]] = set()

        for ref in references:
            used_lines = [
                s.line for s in ref.symbols if s.name in ctx.local_symbols
            ]
            for sym in ref.symbols:
                raw_candidates = self._candidates_for_symbol(
                    sym, prefix, prefix_lower, line_stripped
                )
                for full_cand, cand_kind, prefix_score, reason in raw_candidates:
                    if full_cand == already_typed or full_cand == prefix:
                        continue
                    if not _is_syntactically_complete(
                        full_cand, self._max_candidate_lines
                    ):
                        continue

                    if cand_kind == "statement":
                        if not line_stripped or not full_cand.startswith(line_stripped):
                            continue
                        insert_text = full_cand[len(line_stripped) :]
                    else:
                        if prefix and full_cand.startswith(prefix):
                            insert_text = full_cand[len(prefix) :]
                        elif prefix and full_cand.lower().startswith(prefix_lower):
                            insert_text = full_cand[len(prefix) :]
                        else:
                            insert_text = full_cand

                    if not insert_text:
                        continue

                    dedup_key = (ref.path, sym.line, insert_text)
                    if dedup_key in seen_candidates:
                        continue
                    seen_candidates.add(dedup_key)

                    components = self._score_components(
                        ctx=ctx,
                        sym=sym,
                        full_cand=full_cand,
                        cand_kind=cand_kind,
                        prefix_score=prefix_score,
                        used_lines=used_lines,
                        local_sample=local_sample,
                    )
                    total_score = sum(
                        self._weights[k] * components[k] for k in self._weights
                    )
                    if total_score < self._min_score:
                        continue

                    results.append(
                        Suggestion(
                            text=insert_text,
                            full=full_cand,
                            provenance_file=ref.path,
                            provenance_line=sym.line,
                            reason=reason,
                            score=round(total_score, 6),
                            components=components,
                        )
                    )

        results.sort(
            key=lambda s: (
                -round(s.score, 6),
                s.provenance_file,
                s.provenance_line,
                s.text,
            )
        )
        return results

    def _candidates_for_symbol(
        self,
        sym: Symbol,
        prefix: str,
        prefix_lower: str,
        line_stripped: str,
    ) -> list[tuple[str, str, float, str]]:
        """Generate (full_text, kind, prefix_score, reason) candidates from a symbol."""
        out: list[tuple[str, str, float, str]] = []

        if prefix:
            if sym.name.startswith(prefix):
                p_score = 1.0
            elif sym.name.lower().startswith(prefix_lower):
                p_score = 0.6
            else:
                p_score = 0.0

            if p_score > 0.0:
                if sym.kind in ("function", "method"):
                    call_stub = f"{sym.name}({', '.join(sym.params)})"
                    out.append(
                        (
                            call_stub,
                            "signature",
                            p_score,
                            f"Matched function signature `{sym.name}(` in this scope",
                        )
                    )
                if sym.kind in (
                    "function",
                    "method",
                    "class",
                    "macro",
                    "struct",
                    "enum",
                    "typedef",
                ):
                    out.append(
                        (
                            sym.name,
                            "symbol",
                            p_score,
                            f"Matched {sym.kind} `{sym.name}` from reference",
                        )
                    )

        if line_stripped and sym.snippet:
            for snip_line in sym.snippet.splitlines()[1:]:
                stmt = snip_line.strip()
                if not stmt or stmt.startswith(("//", "#", "/*")):
                    continue
                if stmt.startswith(line_stripped) and stmt != line_stripped:
                    out.append(
                        (
                            stmt,
                            "statement",
                            1.0,
                            f"Matched statement in `{sym.name}` from reference",
                        )
                    )

        return out

    @staticmethod
    def _score_components(
        *,
        ctx: CompletionContext,
        sym: Symbol,
        full_cand: str,
        cand_kind: str,
        prefix_score: float,
        used_lines: list[int],
        local_sample: list[str],
    ) -> dict[str, float]:
        """Compute each normalised [0, 1] ranking component."""
        if ctx.scope.kind == "function":
            if ctx.scope.name == sym.name:
                scope_rel = 1.0 if cand_kind in ("statement", "signature") else 0.85
            elif cand_kind == "signature":
                scope_rel = 0.9
            elif cand_kind == "statement":
                scope_rel = 0.8
            else:
                scope_rel = 0.6
        elif ctx.scope.kind == "module":
            scope_rel = 0.85 if cand_kind in ("signature", "symbol") else 0.45
        else:
            scope_rel = 0.75

        idents = _IDENT_RE.findall(full_cand)
        lead = idents[0] if idents else full_cand
        if local_sample:
            sim = max(
                difflib.SequenceMatcher(None, lead, loc).ratio()
                for loc in local_sample
            )
        elif ctx.prefix:
            sim = difflib.SequenceMatcher(None, lead, ctx.prefix).ratio()
        else:
            sim = 0.5

        if cand_kind == "signature":
            syntax_comp = 1.0
        elif cand_kind == "statement":
            syntax_comp = 0.95
        else:
            syntax_comp = 0.7

        if used_lines:
            min_dist = min(abs(sym.line - u_line) for u_line in used_lines)
            proximity = 1.0 / (1.0 + min_dist / 25.0)
        else:
            proximity = 0.5

        return {
            "prefix_match": max(0.0, min(1.0, prefix_score)),
            "scope_relevance": max(0.0, min(1.0, scope_rel)),
            "symbol_similarity": max(0.0, min(1.0, sim)),
            "syntax_compatibility": max(0.0, min(1.0, syntax_comp)),
            "reference_proximity": max(0.0, min(1.0, proximity)),
        }
