from __future__ import annotations

# NOTE: Language profiles are immutable data records; registry lookups are case-insensitive.
import keyword
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, Optional, Tuple

from contracts.errors import ValidationError


@dataclass(frozen=True)
class HighlightRules:
    """Lexical highlighting rules for a single programming language."""

    keywords: frozenset[str]
    types: frozenset[str]
    builtins: frozenset[str]
    preproc_prefix: Optional[str]
    line_comment: str
    block_comment: Optional[Tuple[str, str]]
    string_quotes: Tuple[str, ...]
    triple_quote_strings: bool
    number_pattern: str


@dataclass(frozen=True)
class LanguageProfile:
    """Declarative editing, commenting, and template rules for a language."""

    id: str
    display_name: str
    extensions: Tuple[str, ...]
    comment_token: str
    indent_width: int
    indent_with_spaces: bool
    bracket_pairs: Mapping[str, str]
    auto_close_pairs: Mapping[str, str]
    templates: Mapping[str, str]
    highlight: HighlightRules
    block_opener_suffix: str

    def block_opener(self, line: str) -> bool:
        """Return True if line opens an indented block after stripping trailing comments and whitespace."""
        cleaned = _strip_line_comments(line, self.highlight).strip()
        if not cleaned or cleaned.endswith("\\"):
            return False
        return cleaned.endswith(self.block_opener_suffix)


def _strip_line_comments(line: str, rules: HighlightRules) -> str:
    """Remove trailing line and inline block comments while preserving quoted strings."""
    out: list[str] = []
    i = 0
    n = len(line)
    in_quote: Optional[str] = None
    escaped = False

    while i < n:
        ch = line[i]
        if in_quote is not None:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_quote:
                in_quote = None
            i += 1
            continue

        if rules.line_comment and line.startswith(rules.line_comment, i):
            break

        if rules.block_comment is not None:
            open_tok, close_tok = rules.block_comment
            if line.startswith(open_tok, i):
                end_idx = line.find(close_tok, i + len(open_tok))
                if end_idx == -1:
                    break
                i = end_idx + len(close_tok)
                continue

        if ch in rules.string_quotes:
            in_quote = ch
            out.append(ch)
            i += 1
            continue

        out.append(ch)
        i += 1

    return "".join(out)


class LanguageRegistry:
    """In-memory registry mapping language IDs and file extensions to profiles."""

    def __init__(self) -> None:
        """Initialise an empty language registry."""
        self._profiles: dict[str, LanguageProfile] = {}

    def register(self, profile: LanguageProfile) -> None:
        """Register or replace a language profile by its canonical ID."""
        self._profiles[profile.id.lower()] = profile

    def get(self, language_id: str) -> LanguageProfile:
        """Return the profile for language_id or raise ValidationError('UNKNOWN_LANGUAGE')."""
        key = language_id.strip().lower()
        profile = self._profiles.get(key)
        if profile is None:
            raise ValidationError(
                "UNKNOWN_LANGUAGE",
                f"Language '{language_id}' is not registered.",
                recovery_action="choose_supported_language",
            )
        return profile

    def by_extension(self, ext_or_path: str) -> Optional[LanguageProfile]:
        """Find a registered language profile matching a file path or extension."""
        cleaned = ext_or_path.strip().replace("\\", "/")
        if not cleaned:
            return None
        filename = cleaned.rsplit("/", 1)[-1]
        if "." in filename:
            ext = "." + filename.rsplit(".", 1)[-1].lower()
        else:
            ext = "." + filename.lower()

        for profile in self._profiles.values():
            if any(ext == candidate.lower() for candidate in profile.extensions):
                return profile
        return None

    def ids(self) -> list[str]:
        """Return the list of registered language IDs in registration order."""
        return list(self._profiles.keys())


_C_MAIN_TEMPLATE = (
    "#include <stdio.h>\n\n"
    "int main(void) {\n"
    "    /* If prompts do not appear when output is piped, uncomment: */\n"
    "    /* setvbuf(stdout, NULL, _IONBF, 0); */\n"
    '    printf("Hello\\n");\n'
    "    return 0;\n"
    "}\n"
)

_PYTHON_MAIN_TEMPLATE = (
    "def main():\n"
    '    print("Hello")\n\n\n'
    'if __name__ == "__main__":\n'
    "    main()\n"
)

C_PROFILE = LanguageProfile(
    id="c",
    display_name="C",
    extensions=(".c", ".h"),
    comment_token="//",
    indent_width=4,
    indent_with_spaces=True,
    bracket_pairs=MappingProxyType({"(": ")", "[": "]", "{": "}"}),
    auto_close_pairs=MappingProxyType(
        {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}
    ),
    templates=MappingProxyType({"main": _C_MAIN_TEMPLATE}),
    highlight=HighlightRules(
        keywords=frozenset(
            {
                "auto",
                "break",
                "case",
                "const",
                "continue",
                "default",
                "do",
                "else",
                "enum",
                "extern",
                "for",
                "goto",
                "if",
                "inline",
                "register",
                "restrict",
                "return",
                "sizeof",
                "static",
                "struct",
                "switch",
                "typedef",
                "union",
                "volatile",
                "while",
                "_Alignas",
                "_Alignof",
                "_Atomic",
                "_Generic",
                "_Noreturn",
                "_Static_assert",
                "_Thread_local",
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
                "size_t",
                "bool",
                "_Bool",
                "FILE",
            }
        ),
        builtins=frozenset(
            {
                "printf",
                "scanf",
                "fprintf",
                "fscanf",
                "snprintf",
                "puts",
                "fgets",
                "malloc",
                "calloc",
                "realloc",
                "free",
                "sizeof",
                "exit",
                "abort",
                "memcpy",
                "memset",
                "strlen",
                "strcmp",
                "NULL",
                "stdin",
                "stdout",
                "stderr",
                "true",
                "false",
            }
        ),
        preproc_prefix="#",
        line_comment="//",
        block_comment=("/*", "*/"),
        string_quotes=('"', "'"),
        triple_quote_strings=False,
        number_pattern=r"\b(?:0[xX][0-9a-fA-F]+|0[bB][01]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)[uUlLfF]*\b",
    ),
    block_opener_suffix="{",
)

PYTHON_PROFILE = LanguageProfile(
    id="python",
    display_name="Python",
    extensions=(".py",),
    comment_token="#",
    indent_width=4,
    indent_with_spaces=True,
    bracket_pairs=MappingProxyType({"(": ")", "[": "]", "{": "}"}),
    auto_close_pairs=MappingProxyType(
        {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}
    ),
    templates=MappingProxyType({"main": _PYTHON_MAIN_TEMPLATE}),
    highlight=HighlightRules(
        keywords=frozenset(keyword.kwlist),
        types=frozenset(
            {
                "int",
                "str",
                "float",
                "bool",
                "list",
                "dict",
                "set",
                "tuple",
                "bytes",
                "object",
            }
        ),
        builtins=frozenset(
            {
                "abs",
                "all",
                "any",
                "enumerate",
                "filter",
                "input",
                "isinstance",
                "issubclass",
                "len",
                "map",
                "max",
                "min",
                "open",
                "print",
                "range",
                "reversed",
                " round",
                "sorted",
                "sum",
                "super",
                "type",
                "zip",
            }
        ),
        preproc_prefix=None,
        line_comment="#",
        block_comment=None,
        string_quotes=('"', "'"),
        triple_quote_strings=True,
        number_pattern=r"\b(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|\d[\d_]*(?:\.[\d_]+)?(?:[eE][+-]?[\d_]+)?j?)\b",
    ),
    block_opener_suffix=":",
)


def default_registry() -> LanguageRegistry:
    """Create a LanguageRegistry pre-populated with C and Python profiles."""
    registry = LanguageRegistry()
    registry.register(C_PROFILE)
    registry.register(PYTHON_PROFILE)
    return registry


def starter_template(language_id: str, name: str = "main") -> Tuple[str, str]:
    """Return (default_filename, template_source) for a registered language."""
    profile = default_registry().get(language_id)
    content = profile.templates.get(name)
    if content is None:
        raise ValidationError(
            "UNKNOWN_TEMPLATE",
            f"Template '{name}' is not available for language '{profile.display_name}'.",
            recovery_action="use_main_template",
        )
    ext = profile.extensions[0] if profile.extensions else ""
    return (f"{name}{ext}", content)
