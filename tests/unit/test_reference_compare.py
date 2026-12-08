from __future__ import annotations

from pathlib import Path

from contracts.enums import DiagnosticCategory, Severity
from infrastructure.analysis.reference_compare import compare
from infrastructure.analysis.reference_index import ReferenceStore


def test_compare_c_user_simplified_vs_sort_ref() -> None:
    """Comparing user_simplified.c to sort_ref.c reports omitted swap call and omitted functions without COMPILER_ERROR."""
    store = ReferenceStore()
    ref = store.add(Path("tests/fixtures/reference/sort_ref.c"), "c")
    user_c = Path("tests/fixtures/reference/user_simplified.c").read_text(
        encoding="utf-8"
    )

    items = compare(user_c, "user_simplified.c", ref)
    assert len(items) > 0
    assert all(it.category != DiagnosticCategory.COMPILER_ERROR for it in items)
    assert all(
        it.category
        in (
            DiagnosticCategory.DIFFERS_FROM_REFERENCE,
            DiagnosticCategory.POSSIBLY_OMITTED,
        )
        for it in items
    )
    assert all(it.severity == Severity.INFO for it in items)

    messages = " ".join(it.message for it in items)
    assert "swap" in messages
    assert "quick_sort" in messages
    assert "print_array" in messages
    for forbidden in ("error", "bug", "wrong", "missing code"):
        assert forbidden not in messages.lower()


def test_compare_python_user_simplified_vs_sort_ref() -> None:
    """Comparing user_simplified.py to sort_ref.py reports structural differences cautiously."""
    store = ReferenceStore()
    ref = store.add(Path("tests/fixtures/reference/sort_ref.py"), "python")
    user_py = Path("tests/fixtures/reference/user_simplified.py").read_text(
        encoding="utf-8"
    )

    items = compare(user_py, "user_simplified.py", ref)
    assert len(items) > 0
    assert all(it.category != DiagnosticCategory.COMPILER_ERROR for it in items)
    assert all(it.severity == Severity.INFO for it in items)
    for it in items:
        assert "error" not in it.message.lower()
        assert "bug" not in it.message.lower()


def test_renamed_function_and_identical_file() -> None:
    """Identical file produces no diagnostics; a closely renamed function produces DIFFERS_FROM_REFERENCE."""
    store = ReferenceStore()
    ref_path = Path("tests/fixtures/reference/sort_ref.py")
    ref = store.add(ref_path, "python")
    ref_text = ref_path.read_text(encoding="utf-8")

    assert compare(ref_text, "sort_ref.py", ref) == []

    renamed_text = ref_text.replace("def partition(", "def partition2(")
    items = compare(renamed_text, "sort_ref.py", ref)
    assert any(
        it.category == DiagnosticCategory.DIFFERS_FROM_REFERENCE
        and "partition is named partition2 here" in it.message
        for it in items
    )
