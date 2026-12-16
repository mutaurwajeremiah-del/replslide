"""Machine Readiness (spec 2.2): turn the existing environment and maths-tool probes into
the rows the rail popover and the Details page show, plus the attention flag for the
rail's amber dot.

Qt-free. It never probes anything itself: the data comes from
``WorkspaceController.environment_view()`` and ``math_tools_view()``.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePath
from typing import Optional

from contracts.view_states import EnvironmentViewState, MathToolsViewState

# The owner's rule: "compiler, MS PowerPoint and core Python libraries" drive the dot.
REQUIRED_KEYS: tuple[str, ...] = ("ppt", "cc", "py", "mathpy")
OPTIONAL_KEYS: tuple[str, ...] = ("lo", "r", "tex")

TITLES: dict[str, str] = {
    "ppt": "Microsoft PowerPoint",
    "cc": "C / C++ compiler",
    "py": "Python interpreter",
    "mathpy": "Python maths libraries",
    "lo": "LibreOffice PDF fallback",
    "r": "R statistics",
    "tex": "LaTeX",
}

USED_FOR: dict[str, str] = {
    "ppt": "Live slide shows, builds and animations in the Stage",
    "cc": "Building and running C and C++ files",
    "py": "Running Python files, Execution Lens and AI Studio helpers",
    "mathpy": "NumPy, SciPy, matplotlib, pandas and SymPy in lessons",
    "lo": "Slide previews when PowerPoint is not installed",
    "r": "Running .R scripts",
    "tex": "Typesetting LaTeX equations outside the built-in renderer",
}

FIX_HINTS: dict[str, str] = {
    "ppt": "Install Microsoft PowerPoint, then Re-check. Outline mode still works without it.",
    "cc": "Install GCC (MinGW-w64), Clang or MSVC, or pick one in Settings › Run & Build.",
    "py": "Install Python 3.10+ or choose an interpreter in Settings › Run & Build.",
    "mathpy": "Run: python -m pip install numpy scipy matplotlib pandas sympy",
    "lo": "Optional. Install LibreOffice for PDF slide previews.",
    "r": "Optional. Install R only if you teach with .R scripts.",
    "tex": "Optional. Install MiKTeX or TeX Live.",
}


@dataclass(frozen=True)
class ReadinessRow:
    key: str
    title: str
    required: bool
    status: str  # "ok" | "missing" | "optional" | "pending"
    detail: str  # version / path, or the reason it is missing
    hint: str  # fix guidance ("" when ok)
    used_for: str


def short_path(path: str, keep: int = 2) -> str:
    """Shorten a private path to its last components (spec 2.2: never show full private paths)."""
    if not path:
        return ""
    parts = PurePath(path).parts
    if len(parts) <= keep:
        return path
    return "…\\" + "\\".join(parts[-keep:])


def _row(key: str, found: Optional[bool], detail_ok: str, missing_reason: str, pending: str = "Checking…") -> ReadinessRow:
    required = key in REQUIRED_KEYS
    if found is None:
        status, detail, hint = "pending", pending, ""
    elif found:
        status, detail, hint = "ok", detail_ok, ""
    else:
        status = "missing" if required else "optional"
        detail, hint = missing_reason, FIX_HINTS[key]
    return ReadinessRow(key, TITLES[key], required, status, detail, hint, USED_FOR[key])


def evaluate(
    env: Optional[EnvironmentViewState],
    math: Optional[MathToolsViewState],
) -> list[ReadinessRow]:
    """Rows in display order: required first, then optional."""
    rows: list[ReadinessRow] = []
    if env is None:
        for key in ("ppt", "cc", "py"):
            rows.append(_row(key, None, "", ""))
    else:
        ppt = env.powerpoint
        rows.append(_row("ppt", ppt.found, f"Ready · v{ppt.version or 'detected'}", "Not installed"))
        cc = env.c_compiler
        rows.append(
            _row(
                "cc",
                cc.found,
                f"{(cc.name or 'compiler').upper()} · {(cc.version or '')[:40]}".rstrip(" ·"),
                "No C/C++ compiler found",
            )
        )
        py = env.python
        rows.append(
            _row("py", py.found, f"{py.version} · {short_path(py.path)}".strip(" ·"), "No Python interpreter found")
        )

    def math_item(key: str):
        return math.get(key) if math is not None else None

    math_pending = "Checking…" if (math is not None and math.probing) else "Not checked yet"

    pystack = math_item("pystack")
    if pystack is None:
        # Not probed yet, or the maths probe is switched off in Settings: never guess.
        rows.append(_row("mathpy", None, "", "", math_pending))
    else:
        libs = ", ".join(d.split()[0] for d in pystack.details) or pystack.label
        rows.append(_row("mathpy", pystack.found, f"{pystack.label} {pystack.version} · {libs}".strip(), "Libraries not found"))

    if env is None:
        rows.append(_row("lo", None, "", ""))
    else:
        lo = env.libreoffice
        rows.append(_row("lo", lo.found, f"Available ({lo.version or 'soffice'})", "Not installed"))
    for key, mkey in (("r", "r"), ("tex", "latex")):
        item = math_item(mkey)
        if item is None:
            rows.append(_row(key, None, "", "", math_pending))
        else:
            detail = f"{item.label} {item.version}".strip()
            if item.path:
                detail += f" · {short_path(item.path)}"
            rows.append(_row(key, item.found, detail, "Not installed"))
    return rows


def needs_attention(rows: list[ReadinessRow]) -> bool:
    """True only when a REQUIRED dependency was checked and found missing.

    Pending rows never raise the dot; optional rows never do either (spec 2.2, 4.2).
    """
    return any(r.required and r.status == "missing" for r in rows)
