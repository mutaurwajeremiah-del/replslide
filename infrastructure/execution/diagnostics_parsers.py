from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from contracts.enums import DiagnosticCategory, Severity
from contracts.view_states import ProblemItem

@dataclass(frozen=True)
class ParsedDiagnostic:
    """Structured representation of a compiler or interpreter diagnostic."""

    tool: str
    file: str
    line: int
    col: int
    severity: Severity
    message: str
    code: str = ""
    raw: str = ""

# Column is optional (some messages omit it) and "fatal error" covers a missing header.
_GCC_PATTERN = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+):(?:(?P<col>\d+):)? "
    r"(?P<sev>fatal error|error|warning|note): (?P<msg>.+)$"
)

_MSVC_PATTERN = re.compile(
    r"^(?P<file>.+?)\((?P<line>\d+)(?:,(?P<col>\d+))?\): "
    r"(?P<sev>error|warning) (?P<code>[A-Z]+\d+): (?P<msg>.+)$"
)

_MSVC_FATAL_PATTERN = re.compile(
    r"^(?P<file>.+?)\((?P<line>\d+)(?:,(?P<col>\d+))?\): "
    r"fatal error (?P<code>[A-Z]+\d+): (?P<msg>.+)$"
)

def parse_gcc_clang(text: str) -> list[ParsedDiagnostic]:
    """Parse GCC and Clang diagnostic lines."""
    diagnostics: list[ParsedDiagnostic] = []

    for line in text.splitlines():
        match = _GCC_PATTERN.match(line)
        if not match:
            continue

        severity = {
            "fatal error": Severity.ERROR,
            "error": Severity.ERROR,
            "warning": Severity.WARNING,
            "note": Severity.INFO,
        }[match.group("sev")]

        diagnostics.append(
            ParsedDiagnostic(
                tool="gcc",
                file=match.group("file"),
                line=int(match.group("line")),
                col=int(match.group("col") or 0),
                severity=severity,
                message=match.group("msg"),
                raw=line,
            )
        )

    return diagnostics

def parse_msvc(text: str) -> list[ParsedDiagnostic]:
    """Parse MSVC error, warning and fatal-error diagnostics."""
    diagnostics: list[ParsedDiagnostic] = []

    for line in text.splitlines():
        match = _MSVC_PATTERN.match(line)
        fatal = False

        if not match:
            match = _MSVC_FATAL_PATTERN.match(line)
            fatal = match is not None

        if not match:
            continue

        diagnostics.append(
            ParsedDiagnostic(
                tool="msvc",
                file=match.group("file"),
                line=int(match.group("line")),
                col=int(match.group("col") or 0),
                severity=(
                    Severity.ERROR
                    if fatal or match.group("sev") == "error"
                    else Severity.WARNING
                ),
                message=match.group("msg"),
                code=match.group("code"),
                raw=line,
            )
        )

    return diagnostics

_PY_SYNTAX_RE = re.compile(r"\s*(SyntaxError|IndentationError|TabError):")
_PY_FILE_RE = re.compile(r'\s*File "(.+)", line (\d+)(?:, in .+)?')
_PY_FRAME_RE = re.compile(r'\s*File "(.+)", line (\d+), in (.+)')


def parse_python_traceback(text: str) -> list[ParsedDiagnostic]:
    """Parse Python tracebacks and SyntaxError source locations."""
    if 'File "' not in text and "Error:" not in text:
        return []
    lines = text.splitlines()

    syntax_index = next(
        (
            index
            for index, line in enumerate(lines)
            if "Error:" in line and _PY_SYNTAX_RE.match(line)
        ),
        None,
    )

    if syntax_index is not None:
        file_path = ""
        source_line = ""
        source_index = -1
        frame_line = 0

        for index, line in enumerate(lines[:syntax_index]):
            if 'File "' not in line:
                continue
            match = _PY_FILE_RE.match(line)
            if match:
                file_path = match.group(1)
                frame_line = int(match.group(2))
                source_index = index + 1
                source_line = (
                    lines[source_index]
                    if source_index < len(lines)
                    else ""
                )

        caret_line = ""
        for line in lines[syntax_index - 3:syntax_index]:
            if "^" in line:
                caret_line = line
                break

        col = 0
        if caret_line:
            caret_position = caret_line.find("^")
            source_indent = len(source_line) - len(source_line.lstrip())
            col = max(1, caret_position - source_indent + 1)

        if frame_line:
            message = lines[syntax_index].strip()
            return [
                ParsedDiagnostic(
                    tool="python",
                    file=file_path,
                    line=frame_line,
                    col=col,
                    severity=Severity.ERROR,
                    message=message,
                    raw="\n".join(lines[max(0, syntax_index - 4):syntax_index + 1]),
                )
            ]

    frames: list[tuple[str, int, int]] = []

    for index, line in enumerate(lines):
        if 'File "' not in line:
            continue
        match = _PY_FRAME_RE.match(line)
        if match:
            frames.append(
                (match.group(1), int(match.group(2)), index)
            )

    exception_line = next(
        (
            line.strip()
            for line in reversed(lines)
            if line.strip()
            and not line.strip().startswith(("File ", "^", "Traceback"))
        ),
        "",
    )

    if not frames or not exception_line:
        return []

    file_path, frame_line, frame_index = frames[-1]

    raw = "\n".join(lines[frame_index:])
    return [
        ParsedDiagnostic(
            tool="python",
            file=file_path,
            line=frame_line,
            col=0,
            severity=Severity.ERROR,
            message=exception_line,
            raw=raw,
        )
    ]

def parse_output(
    text: str,
    tool: str,
) -> list[ParsedDiagnostic]:
    """Dispatch diagnostic parsing to the appropriate tool parser."""
    parsers = {
        "gcc": parse_gcc_clang,
        "clang": parse_gcc_clang,
        "msvc": parse_msvc,
        "python": parse_python_traceback,
    }

    parser = parsers.get(tool.lower())
    if parser is None:
        return []

    results = parser(text)

    if tool.lower() == "clang":
        return [
            ParsedDiagnostic(
                tool="clang",
                file=item.file,
                line=item.line,
                col=item.col,
                severity=item.severity,
                message=item.message,
                code=item.code,
                raw=item.raw,
            )
            for item in results
        ]

    return results

def count_errors(
    diags: Sequence[ParsedDiagnostic],
) -> int:
    """Count diagnostics classified as errors."""
    return sum(
        diagnostic.severity == Severity.ERROR
        for diagnostic in diags
    )

def to_problem_items(
    diags: Sequence[ParsedDiagnostic],
    *,
    id_prefix: str,
) -> list[ProblemItem]:
    """Convert parsed diagnostics into application problem items."""
    items: list[ProblemItem] = []

    for diagnostic in diags:
        if diagnostic.severity == Severity.INFO:
            if items:
                previous = items[-1]
                note = diagnostic.message
                why = (
                    f"{previous.why}\n{note}"
                    if previous.why
                    else note
                )
                items[-1] = ProblemItem(
                    id=previous.id,
                    category=previous.category,
                    message=previous.message,
                    why=why,
                    file=previous.file,
                    line=previous.line,
                    col=previous.col,
                    reference_location=previous.reference_location,
                    dismissed=previous.dismissed,
                    intentional=previous.intentional,
                    severity=previous.severity,
                )
            continue

        is_error = diagnostic.severity == Severity.ERROR

        items.append(
            ProblemItem(
                id=f"{id_prefix}:{len(items) + 1}",
                category=(
                    DiagnosticCategory.COMPILER_ERROR
                    if is_error
                    else DiagnosticCategory.WARNING
                ),
                message=diagnostic.message,
                why="",
                file=diagnostic.file,
                line=diagnostic.line,
                col=diagnostic.col,
                severity=diagnostic.severity,
            )
        )

    return items


# ---------------------------------------------------------------- P1-8 build-failure summaries

_GNU_LINK_PATTERN = re.compile(r"undefined reference to [`'](?P<sym>.+?)'")
_MSVC_LINK_PATTERN = re.compile(r"error (?P<code>LNK\d+): (?P<msg>.+)$")
_CPP_STDLIB_HINT = ("std::", "operator new", "operator delete", "__cxa_", "__gxx_personality")


def parse_link_errors(text: str, tool: str) -> list[ParsedDiagnostic]:
    """Linker failures have no file:line; report them once each, with a C++ driver hint."""
    diags: list[ParsedDiagnostic] = []
    seen: set[str] = set()
    for line in text.splitlines():
        if tool.lower() == "msvc":
            m = _MSVC_LINK_PATTERN.search(line)
            if not m or m.group("msg") in seen:
                continue
            seen.add(m.group("msg"))
            diags.append(ParsedDiagnostic("msvc", "", 0, 0, Severity.ERROR, f"Link error: {m.group('msg')}", m.group("code"), line))
            continue
        m = _GNU_LINK_PATTERN.search(line)
        if not m or m.group("sym") in seen:
            continue
        sym = m.group("sym")
        seen.add(sym)
        if sym in ("main", "WinMain", "wWinMain", "WinMain@16"):
            # An empty file, or main misspelt: the raw "undefined reference to `WinMain'" from
            # MinGW tells a teacher nothing (hardening sweep 2026-12-10).
            diags.append(ParsedDiagnostic(
                tool.lower(), "", 0, 0, Severity.ERROR,
                "No main() function: a C or C++ program starts at int main(void). "
                "Add one, or check that 'main' is spelt correctly.", "", line))
            continue
        msg = f"Link error: undefined reference to '{sym}'"
        if any(token in sym for token in _CPP_STDLIB_HINT):
            msg += " (C++ code linked with the C driver; install g++ / clang++)"
        diags.append(ParsedDiagnostic(tool.lower(), "", 0, 0, Severity.ERROR, msg, "", line))
    return diags


def summarise_build_failure(text: str, tool: str) -> tuple[str, list[ParsedDiagnostic]]:
    """Return a one-line headline and all diagnostics (compile errors first, then link errors).

    Works for C and C++ output from gcc/g++, clang/clang++ and cl, including C++ context
    lines ("In function 'int main()':", "required from here") which are skipped.
    """
    diags = list(parse_output(text, tool))
    diags.extend(parse_link_errors(text, tool))
    first = next((d for d in diags if d.severity == Severity.ERROR), None)
    if first is not None:
        base = re.split(r"[\\/]", first.file)[-1] if first.file else ""
        where = f"{base}:{first.line}: " if base and first.line else ""
        return f"{where}{first.message}", diags
    fallback = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    return fallback or "The compiler did not produce an error message.", diags
