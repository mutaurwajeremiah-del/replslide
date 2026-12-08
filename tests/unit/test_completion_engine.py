from __future__ import annotations

from pathlib import Path

from infrastructure.analysis.completion_engine import (
    CompletionEngine,
    build_context,
)
from infrastructure.analysis.reference_index import ReferenceStore


def test_prefix_part_suggests_partition_signature_with_provenance() -> None:
    """Typing 'part' with sort_ref.c indexed suggests the partition( signature and provenance line."""
    store = ReferenceStore()
    ref = store.add(Path("tests/fixtures/reference/sort_ref.c"), "c")
    part_sym = next(s for s in ref.symbols if s.name == "partition")

    code = "part"
    ctx = build_context(
        code,
        line=0,
        col=4,
        language="c",
        revision=1,
        reference_set_version=store.version,
    )
    engine = CompletionEngine(store)
    suggestion = engine.suggest(ctx)

    assert suggestion is not None
    assert suggestion.full.startswith("partition(")
    assert suggestion.text == suggestion.full[len("part") :]
    assert "partition(" in suggestion.reason
    assert suggestion.provenance_line == part_sym.line
    assert suggestion.provenance_file == ref.path


def test_no_match_and_empty_store_return_none() -> None:
    """Engine returns None when the store is empty or no symbol matches the prefix."""
    empty_store = ReferenceStore()
    empty_engine = CompletionEngine(empty_store)
    ctx = build_context(
        "int x = zzz_nonexistent",
        line=0,
        col=23,
        language="c",
        revision=1,
        reference_set_version=0,
    )
    assert empty_engine.suggest(ctx) is None

    store = ReferenceStore()
    store.add(Path("tests/fixtures/reference/sort_ref.c"), "c")
    engine = CompletionEngine(store)
    assert engine.suggest(ctx) is None


def test_tie_break_determinism_independent_of_store_insertion_order(
    tmp_path: Path,
) -> None:
    """Tie-breaking by (provenance_file, provenance_line, text) produces identical rankings."""
    f_a = tmp_path / "a_ref.py"
    f_b = tmp_path / "b_ref.py"
    content = "def compute_value(items, scale):\n    return len(items) * scale\n"
    f_a.write_text(content, encoding="utf-8")
    f_b.write_text(content, encoding="utf-8")

    store1 = ReferenceStore()
    store1.add(f_a, "python")
    store1.add(f_b, "python")

    store2 = ReferenceStore()
    store2.add(f_b, "python")
    store2.add(f_a, "python")

    ctx = build_context(
        "def main():\n    compute_",
        line=1,
        col=12,
        language="python",
        revision=1,
        reference_set_version=1,
    )
    rank1 = CompletionEngine(store1).rank(ctx)
    rank2 = CompletionEngine(store2).rank(ctx)
    assert rank1 == rank2
    assert len(rank1) >= 2
    assert rank1[0].provenance_file == str(f_a.resolve())


def test_configurable_weights_are_normalised_and_unbalanced_filtered(
    tmp_path: Path,
) -> None:
    """Custom weights normalise to [0, 1] and snippet lines with unbalanced brackets are filtered."""
    ref_file = tmp_path / "sample.c"
    ref_file.write_text(
        "int helper(int a) {\n"
        "    if (a > 0) {\n"
        "    int total = a + 1;\n"
        "    return total;\n"
        "}\n",
        encoding="utf-8",
    )
    store = ReferenceStore()
    store.add(ref_file, "c")
    engine = CompletionEngine(
        store,
        weights={
            "prefix_match": 3.0,
            "scope_relevance": 2.5,
            "symbol_similarity": 2.0,
            "syntax_compatibility": 1.5,
            "reference_proximity": 1.0,
        },
    )

    unbalanced_ctx = build_context(
        "int helper(int a) {\n    if (a",
        line=1,
        col=9,
        language="c",
        revision=1,
        reference_set_version=store.version,
    )
    ranked_unbalanced = engine.rank(unbalanced_ctx)
    assert all("{" not in s.full for s in ranked_unbalanced)

    valid_ctx = build_context(
        "int helper(int a) {\n    int total =",
        line=1,
        col=15,
        language="c",
        revision=2,
        reference_set_version=store.version,
    )
    sug = engine.suggest(valid_ctx)
    assert sug is not None
    assert 0.0 <= sug.score <= 1.0
    assert sug.full == "int total = a + 1;"


def test_build_context_python_and_c_scopes() -> None:
    """build_context detects enclosing Python def/class and C function scopes."""
    py_src = (
        "import math\n\n"
        "class Sorter:\n"
        "    def run(self, data):\n"
        "        part\n"
    )
    py_ctx = build_context(
        py_src,
        line=4,
        col=12,
        language="python",
        revision=1,
        reference_set_version=1,
    )
    assert py_ctx.prefix == "part"
    assert py_ctx.scope.kind == "function"
    assert py_ctx.scope.name == "run"
    assert "math" in py_ctx.imports

    c_src = (
        "#include <stdio.h>\n\n"
        "int partition(int arr[], int low, int high) {\n"
        "    sw\n"
        "}\n"
    )
    c_ctx = build_context(
        c_src,
        line=3,
        col=6,
        language="c",
        revision=2,
        reference_set_version=1,
    )
    assert c_ctx.prefix == "sw"
    assert c_ctx.scope.kind == "function"
    assert c_ctx.scope.name == "partition"
    assert "stdio.h" in c_ctx.imports
