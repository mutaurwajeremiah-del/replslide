from __future__ import annotations

# NOTE: Declarative classroom extension manifests (.pwext.json) and VS Code .code-snippets support.
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Mapping, Optional, Sequence, Tuple

from contracts.enums import DiagnosticCategory, Severity
from contracts.errors import ValidationError
from domain.java_js_profiles import JAVA_PROFILE, JAVASCRIPT_PROFILE
from domain.language_profile import HighlightRules, LanguageProfile

_EXT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
_TABSTOP_DEFAULT_RE = re.compile(r"\$\{\d+:([^{}]*)\}")
_TABSTOP_CHOICE_RE = re.compile(r"\$\{\d+\|([^|{}]*)(?:\|[^{}]*)?\|\}")
_TABSTOP_VAR_DEFAULT_RE = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*:([^{}]*)\}")
_TABSTOP_BARE_RE = re.compile(r"\$(?:\d+|\{\d+\}|\{[A-Za-z_][A-Za-z0-9_]*\})")


@dataclass(frozen=True)
class ContributedSnippet:
    """A code snippet contributed by a classroom extension or .code-snippets pack."""

    name: str
    prefix: str
    body: str
    description: str = ""
    scopes: Tuple[str, ...] = ()
    extension_id: str = ""

    def matches_language(self, language_id: str) -> bool:
        """Return True if this snippet applies to language_id (empty scopes = global)."""
        if not self.scopes:
            return True
        norm = language_id.strip().lower()
        return norm in self.scopes


@dataclass(frozen=True)
class ContributedDiagnosticRule:
    """A cautious regex-based classroom diagnostic rule isolated at evaluation time."""

    id: str
    pattern: str
    message: str
    why: str
    languages: Tuple[str, ...] = ()
    category: DiagnosticCategory = DiagnosticCategory.INCOMPLETE
    severity: Severity = Severity.WARNING
    extension_id: str = ""


@dataclass(frozen=True)
class ContributedRunner:
    """Declarative argv-only build/run adapter for an extension-contributed language."""

    id: str
    language_id: str
    display_name: str
    extensions: Tuple[str, ...]
    compiler_family: str
    compile_flags: Tuple[str, ...] = ()
    benchmark_flags: Tuple[str, ...] = ()
    extension_id: str = ""


@dataclass(frozen=True)
class ExtensionManifest:
    """Immutable declarative classroom extension definition."""

    id: str
    name: str
    version: str
    description: str
    builtin: bool = False
    kind: str = "pwext"
    source_path: str = ""
    languages: Tuple[LanguageProfile, ...] = ()
    snippets: Tuple[ContributedSnippet, ...] = ()
    diagnostic_rules: Tuple[ContributedDiagnosticRule, ...] = ()
    runners: Tuple[ContributedRunner, ...] = ()
    extra: Mapping[str, object] = field(default_factory=lambda: MappingProxyType({}))


def clean_textmate_snippet(body: str | Sequence[str]) -> str:
    """Convert VS Code TextMate snippet body into clean classroom source text."""
    raw = "\n".join(str(line) for line in body) if not isinstance(body, str) else body
    sentinel = "\x00DOLLAR\x00"
    text = raw.replace("\\$", sentinel).replace("\\}", "}")
    # Unroll nested ${1:default} up to 3 levels deep.
    for _ in range(3):
        next_text = _TABSTOP_DEFAULT_RE.sub(r"\1", text)
        next_text = _TABSTOP_CHOICE_RE.sub(r"\1", next_text)
        next_text = _TABSTOP_VAR_DEFAULT_RE.sub(r"\1", next_text)
        if next_text == text:
            break
        text = next_text
    text = _TABSTOP_BARE_RE.sub("", text)
    return text.replace(sentinel, "$")


def strip_jsonc_comments_and_commas(raw: str) -> str:
    """Strip // and /* */ comments and trailing commas outside string literals."""
    out: list[str] = []
    i = 0
    n = len(raw)
    in_str = False
    escaped = False

    while i < n:
        ch = raw[i]
        if in_str:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            i += 1
            continue

        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue

        if raw.startswith("//", i):
            nl = raw.find("\n", i + 2)
            if nl == -1:
                break
            i = nl
            continue

        if raw.startswith("/*", i):
            end = raw.find("*/", i + 2)
            if end == -1:
                raise ValidationError(
                    "INVALID_SNIPPETS_JSON",
                    "Unterminated block comment in snippet file.",
                    recovery_action="fix_extension_json",
                )
            # Preserve line numbers by keeping newlines inside block comments.
            out.append("\n" * raw.count("\n", i, end + 2))
            i = end + 2
            continue

        out.append(ch)
        i += 1

    no_comments = "".join(out)
    # Remove trailing commas before } or ] outside strings.
    cleaned: list[str] = []
    in_str = False
    escaped = False
    m = len(no_comments)
    j = 0
    while j < m:
        ch = no_comments[j]
        if in_str:
            cleaned.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            j += 1
            continue
        if ch == '"':
            in_str = True
            cleaned.append(ch)
            j += 1
            continue
        if ch == ",":
            k = j + 1
            while k < m and no_comments[k] in " \t\r\n":
                k += 1
            if k < m and no_comments[k] in "}]":
                j += 1
                continue
        cleaned.append(ch)
        j += 1
    return "".join(cleaned)


def validate_extension_file_path(path: Path) -> str:
    """Validate an extension file suffix and reject unsupported .vsix archives."""
    name_lower = path.name.lower()
    if name_lower.endswith(".vsix"):
        raise ValidationError(
            "VSIX_UNSUPPORTED",
            "VS Code Marketplace .vsix packages require a Node.js Extension Host and "
            "cannot run in ReplSlide. Import a declarative .pwext.json "
            "extension or a VS Code .code-snippets file instead.",
            recovery_action="import_declarative_extension",
            detail=str(path),
        )
    if name_lower.endswith(".pwext.json"):
        return "pwext"
    if name_lower.endswith(".code-snippets"):
        return "code-snippets"
    raise ValidationError(
        "UNSUPPORTED_EXTENSION_FORMAT",
        f"Unsupported extension file '{path.name}'. Expected '.pwext.json' or '.code-snippets'.",
        recovery_action="import_declarative_extension",
        detail=str(path),
    )


def _normalise_scopes(raw_scope: object, default_scopes: Tuple[str, ...] = ()) -> Tuple[str, ...]:
    if isinstance(raw_scope, str) and raw_scope.strip():
        parts = [p.strip().lower() for p in raw_scope.split(",") if p.strip()]
        return tuple(_map_vscode_scope(p) for p in parts)
    if isinstance(raw_scope, Sequence) and not isinstance(raw_scope, (str, bytes)):
        parts = [str(p).strip().lower() for p in raw_scope if str(p).strip()]
        return tuple(_map_vscode_scope(p) for p in parts)
    return default_scopes


def _map_vscode_scope(scope: str) -> str:
    aliases = {
        "c++": "cpp",
        "cxx": "cpp",
        "py": "python",
    }
    return aliases.get(scope, scope)


def parse_vscode_snippets(
    raw_json: str,
    *,
    extension_id: str,
    default_scopes: Tuple[str, ...] = (),
) -> Tuple[ContributedSnippet, ...]:
    """Parse a VS Code .code-snippets JSON/JSONC document into ContributedSnippets."""
    try:
        cleaned = strip_jsonc_comments_and_commas(raw_json)
        parsed = json.loads(cleaned)
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError(
            "INVALID_SNIPPETS_JSON",
            f"Could not parse .code-snippets JSON: {exc}",
            recovery_action="fix_extension_json",
            cause=exc,
        ) from exc

    if not isinstance(parsed, dict):
        raise ValidationError(
            "INVALID_SNIPPETS_JSON",
            "A .code-snippets file must contain a top-level JSON object.",
            recovery_action="fix_extension_json",
        )

    snippets: list[ContributedSnippet] = []
    for name, entry in parsed.items():
        if not isinstance(entry, dict):
            continue
        raw_prefix = entry.get("prefix")
        if isinstance(raw_prefix, str) and raw_prefix.strip():
            prefixes = [raw_prefix.strip()]
        elif isinstance(raw_prefix, list):
            prefixes = [str(p).strip() for p in raw_prefix if str(p).strip()]
        else:
            prefixes = [str(name).strip()]

        raw_body = entry.get("body")
        if not isinstance(raw_body, (str, list)):
            continue
        body_text = clean_textmate_snippet(raw_body)
        desc = str(entry.get("description", "") or "").strip()
        scopes = _normalise_scopes(entry.get("scope"), default_scopes)

        for pfx in prefixes:
            snippets.append(
                ContributedSnippet(
                    name=str(name),
                    prefix=pfx,
                    body=body_text,
                    description=desc,
                    scopes=scopes,
                    extension_id=extension_id,
                )
            )
    return tuple(snippets)


def _parse_language_profile(data: Mapping[str, object]) -> LanguageProfile:
    lang_id = str(data.get("id", "")).strip().lower()
    display_name = str(data.get("display_name", "")).strip()
    raw_exts = data.get("extensions", ())
    if not lang_id or not display_name or not isinstance(raw_exts, list) or not raw_exts:
        raise ValidationError(
            "INVALID_EXTENSION_LANGUAGE",
            "Contributed language requires 'id', 'display_name', and non-empty 'extensions'.",
            recovery_action="fix_extension_json",
        )
    exts = tuple(
        ext if str(ext).startswith(".") else f".{ext}"
        for ext in (str(e).strip().lower() for e in raw_exts)
        if ext
    )
    hl_raw = data.get("highlight", {})
    if not isinstance(hl_raw, Mapping):
        hl_raw = {}
    block_raw = hl_raw.get("block_comment")
    block_comment: Optional[Tuple[str, str]] = None
    if isinstance(block_raw, list) and len(block_raw) == 2:
        block_comment = (str(block_raw[0]), str(block_raw[1]))

    quotes_raw = hl_raw.get("string_quotes", ['"', "'"])
    quotes = (
        tuple(str(q) for q in quotes_raw if str(q))
        if isinstance(quotes_raw, list)
        else ('"', "'")
    )
    templates_raw = data.get("templates", {})
    templates = (
        {str(k): str(v) for k, v in templates_raw.items()}
        if isinstance(templates_raw, Mapping)
        else {}
    )
    return LanguageProfile(
        id=lang_id,
        display_name=display_name,
        extensions=exts,
        comment_token=str(data.get("comment_token", "//")),
        indent_width=max(1, min(8, int(data.get("indent_width", 4)))),  # type: ignore[arg-type]
        indent_with_spaces=bool(data.get("indent_with_spaces", True)),
        bracket_pairs=MappingProxyType({"(": ")", "[": "]", "{": "}"}),
        auto_close_pairs=MappingProxyType(
            {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}
        ),
        templates=MappingProxyType(templates),
        highlight=HighlightRules(
            keywords=frozenset(str(x) for x in hl_raw.get("keywords", []) if str(x)),  # type: ignore[attr-defined]
            types=frozenset(str(x) for x in hl_raw.get("types", []) if str(x)),  # type: ignore[attr-defined]
            builtins=frozenset(str(x) for x in hl_raw.get("builtins", []) if str(x)),  # type: ignore[attr-defined]
            preproc_prefix=(
                str(hl_raw["preproc_prefix"])
                if hl_raw.get("preproc_prefix") is not None
                else None
            ),
            line_comment=str(hl_raw.get("line_comment", data.get("comment_token", "//"))),
            block_comment=block_comment,
            string_quotes=quotes,
            triple_quote_strings=bool(hl_raw.get("triple_quote_strings", False)),
            number_pattern=str(
                hl_raw.get(
                    "number_pattern",
                    r"\b(?:0[xX][0-9a-fA-F]+|\d+(?:\.\d+)?)\b",
                )
            ),
        ),
        block_opener_suffix=str(data.get("block_opener_suffix", "{")),
    )


def parse_pwext_manifest(
    data: Mapping[str, object],
    *,
    source_path: str = "",
    builtin: bool = False,
) -> ExtensionManifest:
    """Validate and parse a declarative .pwext.json dictionary."""
    ext_id = str(data.get("id", "")).strip().lower()
    if not _EXT_ID_RE.match(ext_id):
        raise ValidationError(
            "INVALID_EXTENSION_ID",
            f"Extension id '{ext_id}' must match {_EXT_ID_RE.pattern}.",
            recovery_action="fix_extension_json",
        )
    name = str(data.get("name", "")).strip()
    version = str(data.get("version", "1.0.0")).strip()
    description = str(data.get("description", "")).strip()
    if not name:
        raise ValidationError(
            "INVALID_EXTENSION_MANIFEST",
            f"Extension '{ext_id}' is missing a display 'name'.",
            recovery_action="fix_extension_json",
        )

    contributes = data.get("contributes", {})
    if not isinstance(contributes, Mapping):
        raise ValidationError(
            "INVALID_EXTENSION_MANIFEST",
            f"Extension '{ext_id}' 'contributes' must be an object.",
            recovery_action="fix_extension_json",
        )

    languages: list[LanguageProfile] = []
    for lang_entry in contributes.get("languages", []) or []:  # type: ignore[union-attr]
        if isinstance(lang_entry, Mapping):
            languages.append(_parse_language_profile(lang_entry))

    snippets: list[ContributedSnippet] = []
    for snip_entry in contributes.get("snippets", []) or []:  # type: ignore[union-attr]
        if not isinstance(snip_entry, Mapping):
            continue
        pfx = str(snip_entry.get("prefix", "")).strip()
        raw_body = snip_entry.get("body", "")
        if not pfx or not isinstance(raw_body, (str, list)):
            continue
        snippets.append(
            ContributedSnippet(
                name=str(snip_entry.get("name", pfx)),
                prefix=pfx,
                body=clean_textmate_snippet(raw_body),
                description=str(snip_entry.get("description", "")),
                scopes=_normalise_scopes(snip_entry.get("scope")),
                extension_id=ext_id,
            )
        )

    rules: list[ContributedDiagnosticRule] = []
    for rule_entry in contributes.get("diagnostic_rules", []) or []:  # type: ignore[union-attr]
        if not isinstance(rule_entry, Mapping):
            continue
        rule_id = str(rule_entry.get("id", "")).strip()
        pattern = str(rule_entry.get("pattern", ""))
        msg = str(rule_entry.get("message", "")).strip()
        why = str(rule_entry.get("why", "")).strip()
        if not rule_id or not pattern or not msg:
            raise ValidationError(
                "INVALID_DIAGNOSTIC_RULE",
                f"Diagnostic rule in '{ext_id}' requires 'id', 'pattern', and 'message'.",
                recovery_action="fix_extension_json",
            )
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValidationError(
                "INVALID_DIAGNOSTIC_REGEX",
                f"Diagnostic rule '{rule_id}' in '{ext_id}' has an invalid regex: {exc}",
                recovery_action="fix_extension_json",
                cause=exc,
            ) from exc

        rules.append(
            ContributedDiagnosticRule(
                id=rule_id,
                pattern=pattern,
                message=msg,
                why=why or "Flagged by classroom hint extension.",
                languages=_normalise_scopes(rule_entry.get("languages")),
                category=DiagnosticCategory.INCOMPLETE,
                severity=Severity.WARNING,
                extension_id=ext_id,
            )
        )

    runners: list[ContributedRunner] = []
    for run_entry in contributes.get("runners", []) or []:  # type: ignore[union-attr]
        if not isinstance(run_entry, Mapping):
            continue
        rid = str(run_entry.get("id", "")).strip()
        lang_id = str(run_entry.get("language_id", "")).strip().lower()
        family = str(run_entry.get("compiler_family", "cpp")).strip().lower()
        raw_exts = run_entry.get("extensions", [])
        if not rid or not lang_id or not isinstance(raw_exts, list) or not raw_exts:
            continue
        runners.append(
            ContributedRunner(
                id=rid,
                language_id=lang_id,
                display_name=str(run_entry.get("display_name", rid)),
                extensions=tuple(
                    e if str(e).startswith(".") else f".{e}"
                    for e in (str(x).strip().lower() for x in raw_exts)
                    if e
                ),
                compiler_family=family,
                compile_flags=tuple(str(f) for f in run_entry.get("compile_flags", []) or []),  # type: ignore[union-attr]
                benchmark_flags=tuple(str(f) for f in run_entry.get("benchmark_flags", []) or []),  # type: ignore[union-attr]
                extension_id=ext_id,
            )
        )

    return ExtensionManifest(
        id=ext_id,
        name=name,
        version=version,
        description=description,
        builtin=builtin,
        kind="pwext",
        source_path=source_path,
        languages=tuple(languages),
        snippets=tuple(snippets),
        diagnostic_rules=tuple(rules),
        runners=tuple(runners),
    )


_CPP_MAIN_TEMPLATE = (
    "#include <iostream>\n"
    "#include <vector>\n\n"
    "int main() {\n"
    '    std::cout << "Hello from C++17\\n";\n'
    "    return 0;\n"
    "}\n"
)

CPP_PROFILE = LanguageProfile(
    id="cpp",
    display_name="C++",
    extensions=(".cpp", ".cc", ".cxx", ".hpp"),
    comment_token="//",
    indent_width=4,
    indent_with_spaces=True,
    bracket_pairs=MappingProxyType({"(": ")", "[": "]", "{": "}"}),
    auto_close_pairs=MappingProxyType(
        {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}
    ),
    templates=MappingProxyType({"main": _CPP_MAIN_TEMPLATE}),
    highlight=HighlightRules(
        keywords=frozenset(
            {
                "alignas",
                "alignof",
                "auto",
                "break",
                "case",
                "catch",
                "class",
                "const",
                "constexpr",
                "continue",
                "default",
                "delete",
                "do",
                "else",
                "enum",
                "explicit",
                "extern",
                "false",
                "final",
                "for",
                "friend",
                "if",
                "inline",
                "mutable",
                "namespace",
                "new",
                "noexcept",
                "nullptr",
                "operator",
                "override",
                "private",
                "protected",
                "public",
                "return",
                "sizeof",
                "static",
                "static_assert",
                "struct",
                "switch",
                "template",
                "this",
                "throw",
                "true",
                "try",
                "typedef",
                "typename",
                "union",
                "using",
                "virtual",
                "volatile",
                "while",
            }
        ),
        types=frozenset(
            {
                "int",
                "char",
                "float",
                "double",
                "long",
                "short",
                "unsigned",
                "signed",
                "void",
                "bool",
                "size_t",
                "string",
                "vector",
                "map",
                "unordered_map",
                "set",
                "pair",
                "optional",
            }
        ),
        builtins=frozenset(
            {
                "std",
                "cout",
                "cin",
                "cerr",
                "endl",
                "sort",
                "swap",
                "min",
                "max",
                "move",
                "make_pair",
                "make_unique",
                "make_shared",
            }
        ),
        preproc_prefix="#",
        line_comment="//",
        block_comment=("/*", "*/"),
        string_quotes=('"', "'"),
        triple_quote_strings=False,
        number_pattern=r"\b(?:0[xX][0-9a-fA-F']+|0[bB][01']+|\d[\d']*(?:\.\d[\d']*)?(?:[eE][+-]?\d[\d']*)?)[uUlLfF]*\b",
    ),
    block_opener_suffix="{",
)


def builtin_extensions() -> Tuple[ExtensionManifest, ...]:
    """Return the built-in classroom extension packs shipped with ReplSlide."""
    cpp_pack = ExtensionManifest(
        id="pw.cpp-classroom",
        name="C++17 Classroom Support",
        version="1.0.0",
        description=(
            "Adds C++17 syntax highlighting, starter template, and g++/clang++/MSVC "
            "build-and-run support for .cpp/.cc/.cxx/.hpp files."
        ),
        builtin=True,
        kind="pwext",
        languages=(CPP_PROFILE,),
        snippets=(
            ContributedSnippet(
                name="C++ Fast I/O Main",
                prefix="cppmain",
                body=(
                    "#include <iostream>\n"
                    "#include <vector>\n\n"
                    "int main() {\n"
                    "    std::ios::sync_with_stdio(false);\n"
                    "    std::cin.tie(nullptr);\n"
                    '    std::cout << "Ready\\n";\n'
                    "    return 0;\n"
                    "}\n"
                ),
                description="C++17 main() with unbuffered classroom-friendly I/O setup",
                scopes=("cpp",),
                extension_id="pw.cpp-classroom",
            ),
        ),
        runners=(
            ContributedRunner(
                id="cpp17",
                language_id="cpp",
                display_name="C++17 Compiler",
                extensions=(".cpp", ".cc", ".cxx"),
                compiler_family="cpp",
                compile_flags=("-std=c++17", "-Wall", "-Wextra", "-g", "-O0"),
                benchmark_flags=("-std=c++17", "-Wall", "-Wextra", "-O2"),
                extension_id="pw.cpp-classroom",
            ),
        ),
    )

    snippets_pack = ExtensionManifest(
        id="pw.teaching-snippets",
        name="Live Lecture Snippets (C & Python)",
        version="1.0.0",
        description=(
            "Classroom snippets for timing blocks, dynamic arrays, loop scaffolds, "
            "and unbuffered C stdout prompts."
        ),
        builtin=True,
        kind="pwext",
        snippets=(
            ContributedSnippet(
                name="C Unbuffered Main",
                prefix="cmain",
                body=(
                    "#include <stdio.h>\n\n"
                    "int main(void) {\n"
                    "    setvbuf(stdout, NULL, _IONBF, 0);\n"
                    '    printf("Enter n: ");\n'
                    "    int n = 0;\n"
                    '    if (scanf("%d", &n) == 1) {\n'
                    '        printf("n = %d\\n", n);\n'
                    "    }\n"
                    "    return 0;\n"
                    "}\n"
                ),
                description="C17 main() with setvbuf so interactive prompts flush immediately",
                scopes=("c",),
                extension_id="pw.teaching-snippets",
            ),
            ContributedSnippet(
                name="C Heap Array Scaffold",
                prefix="cmalloc",
                body=(
                    "int *arr = malloc((size_t)n * sizeof(*arr));\n"
                    "if (arr == NULL) {\n"
                    '    perror("malloc");\n'
                    "    return 1;\n"
                    "}\n"
                    "free(arr);\n"
                ),
                description="Checked malloc/free block for pointer & memory lectures",
                scopes=("c",),
                extension_id="pw.teaching-snippets",
            ),
            ContributedSnippet(
                name="Python Perf Counter Timer",
                prefix="pytimer",
                body=(
                    "import time\n\n"
                    "t0 = time.perf_counter()\n"
                    "# work here\n"
                    "elapsed_ms = (time.perf_counter() - t0) * 1000.0\n"
                    'print(f"Elapsed: {elapsed_ms:.3f} ms")\n'
                ),
                description="Measure wall-clock execution time with time.perf_counter()",
                scopes=("python",),
                extension_id="pw.teaching-snippets",
            ),
        ),
    )

    hints_pack = ExtensionManifest(
        id="pw.classroom-hints",
        name="Classroom Pitfall Hints",
        version="1.0.0",
        description=(
            "Gentle warning-level hints for common lecture pitfalls (unbounded scanf %s "
            "in C and mutable default list/dict arguments in Python)."
        ),
        builtin=True,
        kind="pwext",
        diagnostic_rules=(
            ContributedDiagnosticRule(
                id="c-unbounded-scanf-string",
                pattern=r'\bscanf\s*\(\s*"%s"',
                message='Classroom hint: scanf("%s", ...) reads without a buffer bound.',
                why="Consider a width limit like \"%63s\" or fgets(...) to avoid buffer overflow in C.",
                languages=("c", "cpp"),
                category=DiagnosticCategory.INCOMPLETE,
                severity=Severity.WARNING,
                extension_id="pw.classroom-hints",
            ),
            ContributedDiagnosticRule(
                id="py-mutable-default-arg",
                pattern=r"^\s*def\s+[A-Za-z_][A-Za-z0-9_]*\s*\([^)]*=\s*(?:\[\]|\{\})",
                message="Classroom hint: mutable default argument ([] or {}) is shared across calls.",
                why="Use None as the default value and create a new list/dict inside the function.",
                languages=("python",),
                category=DiagnosticCategory.INCOMPLETE,
                severity=Severity.WARNING,
                extension_id="pw.classroom-hints",
            ),
        ),
    )
    java_js_pack = ExtensionManifest(
        id="pw.java-js-classroom",
        name="Java & JavaScript Classroom Support",
        version="1.0.0",
        description=(
            "Adds colouring and starter files for Java and JavaScript. Running them needs a JDK "
            "(21 or newer) or Node.js installed on this computer."
        ),
        builtin=True,
        kind="pwext",
        languages=(JAVA_PROFILE, JAVASCRIPT_PROFILE),
    )
    return (cpp_pack, java_js_pack, snippets_pack, hints_pack)
