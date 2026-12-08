"""Map Language Server Protocol results onto the app's own models (P3-28). Qt-free, pure.

LSP positions are 0-based (line, UTF-16 character); Problems are 1-based. Every mapped
problem is labelled with its server (``[clangd] …``) so it can never be mistaken for the
app's own checks or for reference-backed suggestions.
"""
from __future__ import annotations

import hashlib
import os
import re
from typing import Any, List, Mapping, Optional
from urllib.parse import quote, unquote, urlparse

from contracts.enums import DiagnosticCategory, Severity
from contracts.view_states import ProblemItem

MAX_ITEMS_PER_FILE = 200
MAX_COMPLETIONS = 50


def path_to_uri(path: str) -> str:
    p = path.replace("\\", "/")
    if re.match(r"^[A-Za-z]:/", p):  # Windows drive
        return "file:///" + p[0].lower() + "%3A" + quote(p[2:])
    if not p.startswith("/"):
        p = "/" + p
    return "file://" + quote(p)


def uri_to_path(uri: str) -> str:
    u = urlparse(uri)
    if u.scheme != "file":
        return ""
    p = unquote(u.path)
    if re.match(r"^/[A-Za-z]:", p):
        return p[1:].replace("/", os.sep) if os.sep == "\\" else p[1:]
    return p


def _utf16_to_index(line_text: str, utf16_col: int) -> int:
    """LSP counts UTF-16 code units; Python counts code points."""
    units = 0
    for i, ch in enumerate(line_text):
        if units >= utf16_col:
            return i
        units += 2 if ord(ch) > 0xFFFF else 1
    return len(line_text)


_SEVERITY = {
    1: (Severity.ERROR, DiagnosticCategory.COMPILER_ERROR),
    2: (Severity.WARNING, DiagnosticCategory.WARNING),
    3: (Severity.INFO, DiagnosticCategory.WARNING),
    4: (Severity.INFO, DiagnosticCategory.WARNING),
}


def map_diagnostics(
    params: Mapping[str, Any],
    *,
    file_key: str,
    server: str,
    text: Optional[str] = None,
) -> List[ProblemItem]:
    """``textDocument/publishDiagnostics`` params → ProblemItems for ``file_key``."""
    lines = text.split("\n") if text is not None else None
    out: List[ProblemItem] = []
    for d in list(params.get("diagnostics") or [])[:MAX_ITEMS_PER_FILE]:
        if not isinstance(d, Mapping):
            continue
        try:
            start = d["range"]["start"]
            line0 = max(0, int(start["line"]))
            char = max(0, int(start["character"]))
        except (KeyError, TypeError, ValueError):
            continue
        if lines is not None and line0 < len(lines):
            char = _utf16_to_index(lines[line0], char)
        raw_sev = d.get("severity")
        sev, cat = _SEVERITY.get(raw_sev if isinstance(raw_sev, int) and not isinstance(raw_sev, bool) else 1, _SEVERITY[1])
        msg = " ".join(str(d.get("message", "")).split()) or "(no message)"
        code = d.get("code")
        src = str(d.get("source") or server)
        label = server if src.lower() in server.lower() else f"{server}/{src}"
        digest = hashlib.sha1(f"{line0}:{char}:{msg}".encode("utf-8")).hexdigest()[:10]
        out.append(ProblemItem(
            id=f"lsp:{server}:{file_key}:{digest}",
            category=cat,
            message=f"[{label}] {msg}" + (f" ({code})" if code not in (None, "") else ""),
            why=f"Reported by the optional {server} language service, not by the app's own checks.",
            file=file_key,
            line=line0 + 1,
            col=char + 1,
            severity=sev,
        ))
    return out


def map_completions(result: Any) -> List[str]:
    """``textDocument/completion`` result (list or CompletionList) → distinct labels."""
    items: Any = result.get("items") if isinstance(result, Mapping) else result
    if not isinstance(items, (list, tuple)):  # e.g. {"items": null} or a bare string
        items = []
    seen: List[str] = []
    for it in items:
        if not isinstance(it, Mapping):
            continue
        label = str(it.get("insertText") or it.get("label") or "").strip()
        if label and label not in seen:
            seen.append(label)
        if len(seen) >= MAX_COMPLETIONS:
            break
    return seen


LANGUAGE_IDS = {"c": "c", "cpp": "cpp", "python": "python"}


def language_for(file_key: str, hint: str = "") -> Optional[str]:
    if hint in LANGUAGE_IDS:
        return LANGUAGE_IDS[hint]
    ext = os.path.splitext(file_key.lower())[1]
    return {".c": "c", ".h": "c", ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".py": "python"}.get(ext)
