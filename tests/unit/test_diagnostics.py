from __future__ import annotations

from contracts.enums import DiagnosticCategory, Severity
from contracts.view_states import ProblemItem
from domain.diagnostics import (
    DiagnosticStore,
    find_incomplete,
    python_syntax_errors,
)


def test_sorting_grouping_and_counts_exclude_dismissed() -> None:
    """DiagnosticStore sorts items by (file, line, col) and excludes dismissed items from counts."""
    store = DiagnosticStore()
    i1 = ProblemItem(
        id="b1",
        category=DiagnosticCategory.COMPILER_ERROR,
        message="Error at line 10",
        file="b.c",
        line=10,
        col=2,
    )
    i2 = ProblemItem(
        id="a2",
        category=DiagnosticCategory.WARNING,
        message="Unused var",
        file="a.c",
        line=5,
        col=1,
        severity=Severity.WARNING,
    )
    i3 = ProblemItem(
        id="a1",
        category=DiagnosticCategory.INCOMPLETE,
        message="Possibly incomplete: empty",
        file="a.c",
        line=2,
        col=4,
        severity=Severity.WARNING,
    )
    store.set_source("build", [i1, i2])
    store.set_source("incomplete", [i3])

    ordered = store.items()
    assert [it.id for it in ordered] == ["a1", "a2", "b1"]
    assert store.counts()[DiagnosticCategory.WARNING] == 1

    assert store.dismiss("a2") is True
    assert store.counts()[DiagnosticCategory.WARNING] == 0
    assert [it.id for it in store.items()] == ["a1", "b1"]
    assert [it.id for it in store.items(include_dismissed=True)] == ["a1", "a2", "b1"]

    assert store.restore("a2") is True
    assert store.counts()[DiagnosticCategory.WARNING] == 1


def test_marks_survive_set_source_with_shifted_line_numbers_and_round_trip() -> None:
    """Dismissed and intentional marks persist across set_source when line numbers shift and export/import cleanly."""
    store = DiagnosticStore()
    orig = ProblemItem(
        id="ref:1",
        category=DiagnosticCategory.POSSIBLY_OMITTED,
        message="Possibly omitted: swap from the reference (sort_ref.c:12).",
        file="main.c",
        line=10,
        col=1,
        severity=Severity.INFO,
    )
    store.set_source("reference", [orig])
    assert store.mark_intentional("ref:1") is True
    assert store.items() == []

    shifted = ProblemItem(
        id="ref:1",
        category=DiagnosticCategory.POSSIBLY_OMITTED,
        message="Possibly omitted: swap from the reference (sort_ref.c:12).",
        file="main.c",
        line=28,
        col=1,
        severity=Severity.INFO,
    )
    store.set_source("reference", [shifted])
    assert store.items() == []
    vs = store.view_state()
    assert len(vs.items) == 1
    assert vs.items[0].intentional is True
    assert vs.counts_by_category[DiagnosticCategory.POSSIBLY_OMITTED] == 0

    exported = store.export_marks()
    assert len(exported) == 1

    new_store = DiagnosticStore()
    new_store.set_source("reference", [shifted])
    new_store.import_marks(exported)
    assert new_store.items() == []


def test_mark_intentional_restricted_to_reference_categories() -> None:
    """mark_intentional succeeds only for DIFFERS_FROM_REFERENCE and POSSIBLY_OMITTED."""
    store = DiagnosticStore()
    err_item = ProblemItem(
        id="err:1",
        category=DiagnosticCategory.COMPILER_ERROR,
        message="Syntax error",
        file="main.c",
        line=1,
    )
    diff_item = ProblemItem(
        id="ref:2",
        category=DiagnosticCategory.DIFFERS_FROM_REFERENCE,
        message="Differs from reference",
        file="main.c",
        line=2,
        severity=Severity.INFO,
    )
    store.set_source("build", [err_item])
    store.set_source("reference", [diff_item])

    assert store.mark_intentional("err:1") is False
    assert store.mark_intentional("ref:2") is True
    assert store.mark_intentional("nonexistent") is False


def test_find_incomplete_and_python_syntax_errors() -> None:
    """find_incomplete detects placeholders/unbalanced constructs as INCOMPLETE; python_syntax_errors emits COMPILER_ERROR."""
    py_incomplete = (
        "def stub():\n"
        "    ...\n\n"
        'def broken():\n    s = """unterminated\n'
    )
    py_items = find_incomplete(py_incomplete, "python", file="demo.py")
    assert len(py_items) >= 1
    assert all(it.category == DiagnosticCategory.INCOMPLETE for it in py_items)
    assert all(it.severity == Severity.WARNING for it in py_items)
    assert all(it.message.startswith("Possibly incomplete:") for it in py_items)

    c_incomplete = "int empty_fn(void) {}\nint main(void) {\n    if (1) {\n"
    c_items = find_incomplete(c_incomplete, "c", file="demo.c")
    assert len(c_items) >= 2
    assert all(it.category == DiagnosticCategory.INCOMPLETE for it in c_items)

    syn_items = python_syntax_errors("def bad(:\n    return 1\n", file="bad.py")
    assert len(syn_items) == 1
    assert syn_items[0].category == DiagnosticCategory.COMPILER_ERROR
    assert syn_items[0].message.startswith("Python could not parse this file:")
