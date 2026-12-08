"""True math typesetting for the Notes preview (P1-5). Qt-free.

Finds inline ``$…$`` and display ``$$…$$`` LaTeX in Notes Markdown, renders each formula
through a ``MathRenderer`` port (the offline matplotlib mathtext adapter lives in
``infrastructure/rendering``), and rewrites the Markdown to reference the rendered
images. Each image's alt text is its LaTeX source (screen readers read the source).
A formula that fails to render is shown as copyable source with the error next to it.
"""
from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass
from typing import Callable, Optional, Protocol

DISPLAY_MATH = re.compile(r"\$\$(.+?)\$\$", re.DOTALL)
INLINE_MATH = re.compile(r"(?<!\$)\$(?!\s)([^$\n]*?\S)\$(?!\$)")
URL_SCHEME = "pwmath"


@dataclass(frozen=True)
class RenderedMath:
    png: Optional[bytes]
    error: str = ""
    width: int = 0
    height: int = 0


class MathRenderer(Protocol):
    def __call__(self, source: str, *, display: bool, color: str, size_px: int) -> RenderedMath: ...


@dataclass(frozen=True)
class MathResource:
    url: str
    png: bytes
    source: str
    display: bool


def math_key(source: str, display: bool, color: str, size_px: int) -> str:
    h = hashlib.sha1(f"{int(display)}|{color}|{size_px}|{source}".encode("utf-8")).hexdigest()[:16]
    return f"{URL_SCHEME}://{h}.png"


def _attr(source: str) -> str:
    """HTML-attribute-safe alt/title text that is still the formula's source."""
    return html.escape(" ".join(source.split()), quote=True)


def _code_span(source: str) -> str:
    """A Markdown code span that survives backticks inside the source."""
    longest = max((len(run) for run in re.findall(r"`+", source)), default=0)
    ticks = "`" * (longest + 1)
    pad = " " if source.startswith("`") or source.endswith("`") else ""
    return f"{ticks}{pad}{source}{pad}{ticks}"


# One pass over the Markdown: code (fenced blocks and inline spans) is matched first and left
# untouched, so "$PATH$" in a shell snippet is never typeset, and rendered output is never
# scanned again (no inline pass over a display-math error block).
_TOKENS = re.compile(
    r"(?P<fence>^[ \t]{0,3}(?P<f>(?P<fc>[`~])(?P=fc){2,})[^\n]*\n[\s\S]*?(?:^[ \t]{0,3}(?P=f)(?P=fc)*[ \t]*$|\Z))"
    r"|(?P<code>(?P<t>`+)[\s\S]+?(?<!`)(?P=t)(?!`))"
    r"|(?P<display>\$\$(?P<dsrc>[\s\S]+?)\$\$)"
    r"|(?P<inline>(?<!\$)\$(?!\s)(?P<isrc>[^$\n]*?\S)\$(?!\$))",
    re.MULTILINE,
)


def render_math_markdown(
    body: str,
    render: MathRenderer,
    *,
    color: str = "#000000",
    size_px: int = 16,
) -> tuple[str, list[MathResource], list[str]]:
    """Return (markdown, image resources, error messages). Never raises."""
    resources: dict[str, MathResource] = {}
    errors: list[str] = []

    def _one(source: str, display: bool, original: str) -> str:
        src = source.strip()
        if not src:
            return original
        try:
            result = render(src, display=display, color=color, size_px=size_px)
        except Exception as exc:  # a renderer bug must not break the preview
            result = RenderedMath(None, str(exc) or type(exc).__name__)
        if result.png is None:
            msg = result.error or "could not render"
            errors.append(f"{src}: {msg}")
            if display:
                fence = "````" if "```" in src else "```"
                return f"\n{fence}latex\n{src}\n{fence}\n\n*LaTeX error: {msg}*\n"
            return f"{_code_span(src)} *(LaTeX error: {msg})*"
        url = math_key(src, display, color, size_px)
        resources[url] = MathResource(url, result.png, src, display)
        # alt = source for screen readers; title = source as a hover tooltip.
        image = f'<img src="{url}" alt="{_attr(src)}" title="{_attr(src)}"/>'
        return f"\n\n{image}\n\n" if display else image

    def _token(m: re.Match[str]) -> str:
        if m.group("fence") is not None or m.group("code") is not None:
            return m.group(0)  # code stays exactly as typed
        if m.group("display") is not None:
            return _one(m.group("dsrc"), True, m.group(0))
        content = m.group("isrc")
        if content.isdecimal():  # "$5$" stays as typed (prices, not maths)
            return m.group(0)
        return _one(content, False, m.group(0))

    out = _TOKENS.sub(_token, body)
    return out, list(resources.values()), errors


def has_math(body: str) -> bool:
    return any(m.group("display") is not None or m.group("inline") is not None for m in _TOKENS.finditer(body))


class CachedRenderer:
    """Memoises a renderer by (source, display, color, size) so typing stays smooth."""

    def __init__(self, inner: MathRenderer, *, max_items: int = 512) -> None:
        self._inner = inner
        self._cache: dict[str, RenderedMath] = {}
        self._max = max_items

    def __call__(self, source: str, *, display: bool, color: str, size_px: int) -> RenderedMath:
        key = math_key(source, display, color, size_px)
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        result = self._inner(source, display=display, color=color, size_px=size_px)
        if len(self._cache) >= self._max:
            self._cache.pop(next(iter(self._cache)))
        self._cache[key] = result
        return result


RendererFactory = Callable[[], Optional[MathRenderer]]
