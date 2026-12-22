"""Editor profiles for Java and JavaScript: colouring, brackets and starter files (R3-3, R3-4)."""
from __future__ import annotations

from types import MappingProxyType

from domain.language_profile import HighlightRules, LanguageProfile

_NUMBER = r"\b(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?)[lLfFdDn]?\b"

JAVA_PROFILE = LanguageProfile(
    id="java",
    display_name="Java",
    extensions=(".java",),
    comment_token="//",
    indent_width=4,
    indent_with_spaces=True,
    bracket_pairs=MappingProxyType({"(": ")", "[": "]", "{": "}"}),
    auto_close_pairs=MappingProxyType({"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}),
    templates=MappingProxyType(
        {
            "main": (
                "public class Main {\n"
                "    public static void main(String[] args) {\n"
                '        System.out.println("Hello from Java");\n'
                "    }\n"
                "}\n"
            )
        }
    ),
    highlight=HighlightRules(
        keywords=frozenset(
            (
                "abstract assert boolean break byte case catch char class const continue default do "
                "double else enum extends final finally float for goto if implements import "
                "instanceof int interface long native new package private protected public record "
                "return sealed short static strictfp super switch synchronized this throw throws "
                "transient try var void volatile while yield true false null"
            ).split()
        ),
        types=frozenset(
            "String Integer Long Double Float Boolean Character Object List ArrayList Map HashMap Set".split()
        ),
        builtins=frozenset("System Math Arrays Collections Scanner Thread Override".split()),
        preproc_prefix=None,
        line_comment="//",
        block_comment=("/*", "*/"),
        string_quotes=('"', "'"),
        triple_quote_strings=False,
        number_pattern=_NUMBER,
    ),
    block_opener_suffix="{",
)

JAVASCRIPT_PROFILE = LanguageProfile(
    id="javascript",
    display_name="JavaScript",
    extensions=(".js", ".mjs", ".cjs"),
    comment_token="//",
    indent_width=2,
    indent_with_spaces=True,
    bracket_pairs=MappingProxyType({"(": ")", "[": "]", "{": "}"}),
    auto_close_pairs=MappingProxyType({"(": ")", "[": "]", "{": "}", '"': '"', "'": "'", "`": "`"}),
    templates=MappingProxyType({"main": 'console.log("Hello from JavaScript");\n'}),
    highlight=HighlightRules(
        keywords=frozenset(
            (
                "async await break case catch class const continue debugger default delete do else "
                "export extends finally for from function get if import in instanceof let new null of "
                "return set static super switch this throw true false try typeof undefined var void "
                "while with yield"
            ).split()
        ),
        types=frozenset("Array Boolean Date Error Map Number Object Promise RegExp Set String Symbol".split()),
        builtins=frozenset("console JSON Math process require module document window parseInt parseFloat".split()),
        preproc_prefix=None,
        line_comment="//",
        block_comment=("/*", "*/"),
        string_quotes=('"', "'", "`"),
        triple_quote_strings=False,
        number_pattern=_NUMBER,
    ),
    block_opener_suffix="{",
)
