from __future__ import annotations

# NOTE: Structural comparison against a reference emits only cautious INFO items, never COMPILER_ERROR.
import difflib
from pathlib import Path

from contracts.enums import DiagnosticCategory, Severity
from contracts.view_states import Location, ProblemItem
from infrastructure.analysis.reference_index import (
    IndexedReference,
    Symbol,
    index_c,
    index_python,
)

_IGNORED_CALLS = frozenset({"printf", "print", "len", "range"})


def _index_current(
    current_text: str, current_file: str, reference: IndexedReference
) -> list[Symbol]:
    """Index current_text using the same language analyzer as reference."""
    is_py = (
        current_file.lower().endswith(".py")
        or reference.language.lower() == "python"
    )
    if is_py:
        symbols, _, _ = index_python(current_text, current_file)
    else:
        symbols, _, _ = index_c(current_text, current_file)
    return [s for s in symbols if s.kind in ("function", "method")]


def compare(
    current_text: str,
    current_file: str,
    reference: IndexedReference,
    *,
    id_prefix: str = "ref",
) -> list[ProblemItem]:
    """Compare current_text structurally to reference and return cautious INFO ProblemItems."""
    current_funcs = _index_current(current_text, current_file, reference)
    cur_by_name: dict[str, Symbol] = {s.name: s for s in current_funcs}
    ref_funcs = [
        s for s in reference.symbols if s.kind in ("function", "method")
    ]
    ref_names = {s.name for s in ref_funcs}
    unmatched_cur = [s for s in current_funcs if s.name not in ref_names]

    ref_filename = Path(reference.path).name
    items: list[ProblemItem] = []
    counter = 0

    def next_id() -> str:
        nonlocal counter
        counter += 1
        return f"{id_prefix}:{counter}"

    for ref_sym in ref_funcs:
        ref_loc = Location(file=reference.path, line=ref_sym.line)

        if ref_sym.name not in cur_by_name:
            best_match: Symbol | None = None
            best_ratio = 0.0
            for cand in unmatched_cur:
                ratio = difflib.SequenceMatcher(
                    None, ref_sym.name, cand.name
                ).ratio()
                if ratio >= 0.8 and ratio > best_ratio:
                    best_ratio = ratio
                    best_match = cand

            if best_match is not None:
                items.append(
                    ProblemItem(
                        id=next_id(),
                        category=DiagnosticCategory.DIFFERS_FROM_REFERENCE,
                        message=f"Differs from reference: {ref_sym.name} is named {best_match.name} here.",
                        why=f"Function '{best_match.name}' has a similar name to reference function '{ref_sym.name}'.",
                        file=current_file,
                        line=best_match.line,
                        col=1,
                        reference_location=ref_loc,
                        severity=Severity.INFO,
                    )
                )
            else:
                items.append(
                    ProblemItem(
                        id=next_id(),
                        category=DiagnosticCategory.POSSIBLY_OMITTED,
                        message=f"Possibly omitted: {ref_sym.name} from the reference ({ref_filename}:{ref_sym.line}).",
                        why=f"Reference defines '{ref_sym.name}', which was not found in this file.",
                        file=current_file,
                        line=1,
                        col=1,
                        reference_location=ref_loc,
                        severity=Severity.INFO,
                    )
                )
            continue

        cur_sym = cur_by_name[ref_sym.name]

        if cur_sym.params != ref_sym.params:
            items.append(
                ProblemItem(
                    id=next_id(),
                    category=DiagnosticCategory.DIFFERS_FROM_REFERENCE,
                    message=f"Signature differs from reference for {ref_sym.name}.",
                    why=f"Reference parameters ({', '.join(ref_sym.params)}) differ from ({', '.join(cur_sym.params)}).",
                    file=current_file,
                    line=cur_sym.line,
                    col=1,
                    reference_location=ref_loc,
                    severity=Severity.INFO,
                )
            )

        ref_loops = int(ref_sym.flow.get("for", 0)) + int(
            ref_sym.flow.get("while", 0)
        )
        cur_loops = int(cur_sym.flow.get("for", 0)) + int(
            cur_sym.flow.get("while", 0)
        )
        if abs(ref_loops - cur_loops) >= 1:
            items.append(
                ProblemItem(
                    id=next_id(),
                    category=DiagnosticCategory.DIFFERS_FROM_REFERENCE,
                    message=f"Reference uses {ref_loops} loops; this version uses {cur_loops}.",
                    why=f"Loop count in '{cur_sym.name}' differs from the reference implementation.",
                    file=current_file,
                    line=cur_sym.line,
                    col=1,
                    reference_location=ref_loc,
                    severity=Severity.INFO,
                )
            )

        ref_conds = int(ref_sym.flow.get("if", 0)) + int(
            ref_sym.flow.get("switch", 0)
        )
        cur_conds = int(cur_sym.flow.get("if", 0)) + int(
            cur_sym.flow.get("switch", 0)
        )
        if abs(ref_conds - cur_conds) >= 1:
            items.append(
                ProblemItem(
                    id=next_id(),
                    category=DiagnosticCategory.DIFFERS_FROM_REFERENCE,
                    message=f"Reference uses {ref_conds} conditionals; this version uses {cur_conds}.",
                    why=f"Conditional branch count in '{cur_sym.name}' differs from the reference implementation.",
                    file=current_file,
                    line=cur_sym.line,
                    col=1,
                    reference_location=ref_loc,
                    severity=Severity.INFO,
                )
            )

        cur_calls = set(cur_sym.calls)
        for call_name in ref_sym.calls:
            if call_name in _IGNORED_CALLS:
                continue
            if call_name not in cur_calls:
                items.append(
                    ProblemItem(
                        id=next_id(),
                        category=DiagnosticCategory.POSSIBLY_OMITTED,
                        message=f"Possibly omitted: call to {call_name}.",
                        why=f"Reference function '{ref_sym.name}' calls '{call_name}', which is not called in this version.",
                        file=current_file,
                        line=cur_sym.line,
                        col=1,
                        reference_location=ref_loc,
                        severity=Severity.INFO,
                    )
                )

    return items
