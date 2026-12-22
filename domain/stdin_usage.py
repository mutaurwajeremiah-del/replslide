"""Does a program read standard input? (spec 2.7, "Waiting for input").

A quick lexical check used to tell "blocked on scanf/input()" apart from "buffering output" when
a running program goes quiet. Comments and string literals are stripped first so a commented-out
scanf or the text "input()" in a message doesn't count. Pure and Qt-free.
"""

from __future__ import annotations

import re

_C_LIKE = re.compile(
    r"\b(scanf|fscanf\s*\(\s*stdin|getchar|fgets\s*\([^;]*\bstdin|getline|gets|getc\s*\(\s*stdin|"
    r"fread\s*\([^;]*\bstdin|read\s*\(\s*0\b|std::cin|cin\s*>>|getch|_getch)\b"
)
_PY = re.compile(r"\b(input\s*\(|sys\.stdin\b|fileinput\.input|stdin\.read)")
_JAVA = re.compile(r"\bSystem\s*\.\s*in\b|\bSystem\s*\.\s*console\s*\(|\bIO\s*\.\s*readln\b")
_JS = re.compile(r"\bprocess\s*\.\s*stdin\b|\breadline\b|\breadFileSync\s*\(\s*0\b")
_C_COMMENTS = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
_C_STRINGS = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')
_PY_COMMENTS = re.compile(r"#[^\n]*")
_PY_STRINGS = re.compile(r'"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'')


def reads_stdin(source: str, language: str) -> bool:
    """``language`` is a file suffix or name: 'py', 'c', 'cpp', 'cc', 'cxx', 'h', 'hpp'."""
    lang = language.lower().lstrip(".")
    if lang in ("py", "pyw", "python"):
        code = _PY_COMMENTS.sub("", _PY_STRINGS.sub('""', source))
        return bool(_PY.search(code))
    if lang in ("js", "mjs", "cjs", "javascript"):  # the module name is a string: keep strings
        return bool(_JS.search(_C_COMMENTS.sub("", source)))
    code = _C_COMMENTS.sub("", source)
    code = _C_STRINGS.sub('""', code)
    return bool((_JAVA if lang == "java" else _C_LIKE).search(code))
