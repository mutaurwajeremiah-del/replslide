from __future__ import annotations

from contracts.enums import DiagnosticCategory, Severity
from infrastructure.execution.diagnostics_parsers import (
    ParsedDiagnostic,
    count_errors,
    parse_gcc_clang,
    parse_msvc,
    parse_output,
    parse_python_traceback,
    to_problem_items,
)

def test_gcc_errors_warnings_and_notes_with_drive_letters() -> None:
    """GCC diagnostics preserve Windows drive-letter paths."""
    text = (
        r"C:\Projects\main.c:10:5: error: expected ';' before '}' token"
        "\n"
        r"C:\Projects\main.c:12:3: warning: unused variable 'x'"
        "\n"
        r"C:\Projects\main.c:12:3: note: declared here"
    )

    diagnostics = parse_gcc_clang(text)

    assert len(diagnostics) == 3
    assert diagnostics[0].file == r"C:\Projects\main.c"
    assert diagnostics[0].line == 10
    assert diagnostics[0].col == 5
    assert diagnostics[0].severity == Severity.ERROR
    assert diagnostics[1].severity == Severity.WARNING
    assert diagnostics[2].severity == Severity.INFO

def test_clang_caret_lines_are_ignored() -> None:
    """Clang source excerpts and caret indicators are not diagnostics."""
    text = (
        "main.c:4:8: error: expected expression\n"
        "    int x = ;\n"
        "           ^\n"
    )

    diagnostics = parse_output(text, "clang")

    assert len(diagnostics) == 1
    assert diagnostics[0].tool == "clang"
    assert diagnostics[0].message == "expected expression"

def test_msvc_with_column() -> None:
    """MSVC diagnostics retain line, column and error code."""
    diagnostics = parse_msvc(
        "main.c(12,8): error C2065: 'x': undeclared identifier"
    )

    assert len(diagnostics) == 1
    assert diagnostics[0].line == 12
    assert diagnostics[0].col == 8
    assert diagnostics[0].code == "C2065"
    assert diagnostics[0].severity == Severity.ERROR

def test_msvc_without_column() -> None:
    """MSVC diagnostics support locations without a column."""
    diagnostics = parse_msvc(
        "main.c(12): warning C4101: 'x': unreferenced local variable"
    )

    assert len(diagnostics) == 1
    assert diagnostics[0].line == 12
    assert diagnostics[0].col == 0
    assert diagnostics[0].severity == Severity.WARNING

def test_msvc_fatal_error() -> None:
    """MSVC fatal errors are classified as errors."""
    diagnostics = parse_msvc(
        "main.c(1): fatal error C1083: Cannot open include file"
    )

    assert len(diagnostics) == 1
    assert diagnostics[0].severity == Severity.ERROR
    assert diagnostics[0].code == "C1083"

def test_python_zero_division_traceback() -> None:
    """Python tracebacks use the innermost frame and exception message."""
    text = (
        "Traceback (most recent call last):\n"
        '  File "main.py", line 4, in <module>\n'
        "    result = divide(10, 0)\n"
        '  File "main.py", line 2, in divide\n'
        "    return a / b\n"
        "ZeroDivisionError: division by zero\n"
    )

    diagnostics = parse_python_traceback(text)

    assert len(diagnostics) == 1
    assert diagnostics[0].file == "main.py"
    assert diagnostics[0].line == 2
    assert diagnostics[0].severity == Severity.ERROR
    assert diagnostics[0].message == (
        "ZeroDivisionError: division by zero"
    )

def test_python_syntax_error_with_caret() -> None:
    """Python syntax errors report the caret's source column."""
    text = (
        '  File "main.py", line 3\n'
        "    total = 10 +\n"
        "                 ^\n"
        "SyntaxError: invalid syntax\n"
    )

    diagnostics = parse_python_traceback(text)

    assert len(diagnostics) == 1
    assert diagnostics[0].file == "main.py"
    assert diagnostics[0].line == 3
    assert diagnostics[0].col > 0
    assert diagnostics[0].message == "SyntaxError: invalid syntax"

def test_garbage_input_returns_empty() -> None:
    """Unrecognised compiler output does not raise exceptions."""
    assert parse_gcc_clang("random output") == []
    assert parse_msvc("random output") == []
    assert parse_python_traceback("random output") == []
    assert parse_output("random output", "python") == []
    assert parse_output("random output", "unknown") == []

def test_error_count() -> None:
    """Only error-severity diagnostics contribute to the error count."""
    diagnostics = [
        ParsedDiagnostic(
            "gcc", "main.c", 1, 1, Severity.ERROR, "error"
        ),
        ParsedDiagnostic(
            "gcc", "main.c", 2, 1, Severity.WARNING, "warning"
        ),
    ]

    assert count_errors(diagnostics) == 1

def test_problem_items_categories_note_merge_and_ids() -> None:
    """Problem conversion merges notes and generates sequential identifiers."""
    diagnostics = [
        ParsedDiagnostic(
            "gcc", "main.c", 5, 2,
            Severity.ERROR, "undefined reference",
        ),
        ParsedDiagnostic(
            "gcc", "main.c", 5, 2,
            Severity.INFO, "previous declaration is here",
        ),
        ParsedDiagnostic(
            "gcc", "main.c", 8, 4,
            Severity.WARNING, "unused variable",
        ),
    ]

    items = to_problem_items(
        diagnostics,
        id_prefix="build",
    )

    assert len(items) == 2
    assert items[0].id == "build:1"
    assert items[1].id == "build:2"

    assert items[0].category == DiagnosticCategory.COMPILER_ERROR
    assert items[0].severity == Severity.ERROR
    assert "previous declaration is here" in items[0].why

    assert items[1].category == DiagnosticCategory.WARNING
    assert items[1].severity == Severity.WARNING
