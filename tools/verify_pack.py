#!/usr/bin/env python3
"""verify_pack.py - fast, dependency-free sanity check for code written by cheap chat models.

Run from the repo root after pasting generated files in:   python tools/verify_pack.py
It does NOT run your code. It parses it (ast) and checks the rules the spec cares about:
  syntax, layering (no Qt below ui/), no COM/network imports in the wrong places, no shell=True,
  no hard-coded colours in ui/ and theme/, and that every `from <repo module> import name` really exists.
Exit code 1 when any ERROR is found. WARN lines are advice.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

SKIP_DIRS = {".venv", "venv", "__pycache__", ".git", "node_modules", ".pw", ".build", "build", "dist", ".pytest_cache"}
QT_PREFIXES = ("PySide6", "PyQt5", "PyQt6", "PySide2", "qtpy")
NET_MODULES = {"requests", "urllib.request", "urllib3", "http.client", "httpx", "aiohttp", "ftplib", "smtplib", "websocket", "websockets"}
# Every network call goes through the AI Studio consent gate (exact text shown first).
NET_ALLOWED_FILES = {"provider_http.py", "image_gen.py", "media_search.py", "source_search.py"}
COM_MODULES = {"win32com", "pythoncom", "pywintypes", "win32gui", "win32con", "win32api", "win32process", "win32event", "comtypes"}
COM_ALLOWED_FILES = {"com_backend.py", "capability_probe.py", "aligned_window.py", "stage_overlay_window.py", "display_manager.py", "slide_render.py"}
LAYERS = ("contracts", "core", "domain", "infrastructure", "application", "ui", "theme")
# which repo top-level packages each layer may import
ALLOWED_REPO_IMPORTS = {
    "contracts": {"contracts"},
    "core": {"contracts", "core"},
    "domain": {"contracts", "core", "domain"},
    "infrastructure": {"contracts", "core", "domain", "infrastructure", "application"},
    "application": {"contracts", "core", "domain", "infrastructure", "application"},
    "ui": {"contracts", "core", "domain", "application", "ui", "theme"},
    "theme": {"contracts", "core", "domain", "theme"},
}
COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?\b")


class Report:
    def __init__(self) -> None:
        self.items: List[Tuple[str, str, str]] = []  # (severity, file, message)

    def error(self, f: str, msg: str) -> None:
        self.items.append(("ERROR", f, msg))

    def warn(self, f: str, msg: str) -> None:
        self.items.append(("WARN", f, msg))

    @property
    def errors(self) -> int:
        return sum(1 for s, _, _ in self.items if s == "ERROR")


def discover(root: Path) -> List[Path]:
    out = []
    for p in sorted(root.rglob("*.py")):
        rel = p.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if rel.parts[:3] == ("tests", "fixtures", "sources") or rel.parts[:2] == ("tests", "fixtures"):
            continue
        out.append(p)
    return out


def top_level_names(tree: ast.Module) -> Set[str]:
    names: Set[str] = set()
    for n in tree.body:
        if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(n.name)
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                for sub in ast.walk(t):
                    if isinstance(sub, ast.Name):
                        names.add(sub.id)
        elif isinstance(n, (ast.AnnAssign, ast.AugAssign)) and isinstance(n.target, ast.Name):
            names.add(n.target.id)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                names.add((a.asname or a.name).split(".")[0])
        elif isinstance(n, (ast.If, ast.Try)):  # conditional definitions
            for sub in ast.walk(n):
                if isinstance(sub, (ast.ClassDef, ast.FunctionDef)):
                    names.add(sub.name)
                elif isinstance(sub, ast.Assign):
                    for t in sub.targets:
                        if isinstance(t, ast.Name):
                            names.add(t.id)
    return names


def module_file(root: Path, dotted: str) -> Optional[Path]:
    base = root.joinpath(*dotted.split("."))
    if base.with_suffix(".py").is_file():
        return base.with_suffix(".py")
    if (base / "__init__.py").is_file():
        return base / "__init__.py"
    if base.is_dir():
        return base  # namespace package
    return None


def check_file(root: Path, path: Path, rep: Report, cache: Dict[Path, Set[str]]) -> Optional[ast.Module]:
    rel = path.relative_to(root)
    relstr = rel.as_posix()
    try:
        src = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        rep.error(relstr, "not valid UTF-8")
        return None
    try:
        tree = ast.parse(src, filename=relstr)
    except SyntaxError as e:
        rep.error(relstr, f"syntax error line {e.lineno}: {e.msg}")
        return None
    if "TODO" in src and "NotImplemented" in src:
        pass
    layer = rel.parts[0] if len(rel.parts) > 1 else ""
    is_test = rel.parts[0] == "tests"
    is_tool = rel.parts[0] == "tools"
    in_ui_like = layer in ("ui", "theme")

    # placeholder bodies
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not is_test:
            body = [b for b in n.body if not (isinstance(b, ast.Expr) and isinstance(getattr(b, "value", None), ast.Constant) and isinstance(b.value.value, str))]
            if len(body) == 1 and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and body[0].value.value is Ellipsis:
                decos = {getattr(d, "id", getattr(d, "attr", "")) for d in n.decorator_list}
                if not decos & {"abstractmethod", "overload"} and not _in_protocol(tree, n):
                    rep.error(relstr, f"line {n.lineno}: `{n.name}` has a placeholder body (`...`)")
            if len(body) == 1 and isinstance(body[0], ast.Raise) and isinstance(body[0].exc, (ast.Name, ast.Call)):
                nm = body[0].exc.id if isinstance(body[0].exc, ast.Name) else getattr(body[0].exc.func, "id", "")
                if nm == "NotImplementedError":
                    rep.error(relstr, f"line {n.lineno}: `{n.name}` raises NotImplementedError")

    for n in ast.walk(tree):
        mods: List[Tuple[str, int, List[str]]] = []
        if isinstance(n, ast.Import):
            mods = [(a.name, n.lineno, []) for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            if n.level:
                rep.error(relstr, f"line {n.lineno}: relative import; use absolute imports from the repo root")
                continue
            mods = [(n.module or "", n.lineno, [a.name for a in n.names])]
        for mod, line, names in mods:
            head = mod.split(".")[0]
            if head.startswith(QT_PREFIXES) or mod.startswith(QT_PREFIXES):
                if layer in ("contracts", "core", "domain", "infrastructure", "application"):
                    rep.error(relstr, f"line {line}: Qt import `{mod}` is not allowed in `{layer}/`")
            if any(mod == m or mod.startswith(m + ".") for m in NET_MODULES):
                if rel.name not in NET_ALLOWED_FILES and not (is_test or is_tool):
                    rep.error(relstr, f"line {line}: network module `{mod}` (the app must work offline, R-130)")
            if head in COM_MODULES and rel.name not in COM_ALLOWED_FILES and not (is_test or is_tool):
                rep.error(relstr, f"line {line}: `{mod}` may only be imported in {sorted(COM_ALLOWED_FILES)}")
            if head in LAYERS and layer in ALLOWED_REPO_IMPORTS and not is_test and not is_tool:
                if head not in ALLOWED_REPO_IMPORTS[layer]:
                    rep.error(relstr, f"line {line}: `{layer}/` must not import `{head}/` (layering, E7)")
            # intra-repo name resolution
            if isinstance(n, ast.ImportFrom) and head in set(LAYERS) | {"tests", "tools"}:
                target = module_file(root, mod)
                if target is None:
                    rep.error(relstr, f"line {line}: imports `{mod}` but that module does not exist in the repo")
                elif target.is_file():
                    if target not in cache:
                        try:
                            cache[target] = top_level_names(ast.parse(target.read_text(encoding="utf-8")))
                        except SyntaxError:
                            cache[target] = set()
                    defined = cache[target]
                    for nm in names:
                        if nm == "*" or nm in defined:
                            continue
                        sub = module_file(root, f"{mod}.{nm}")
                        if sub is None:
                            rep.error(relstr, f"line {line}: `{mod}` has no name `{nm}`")
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            f = n.func
            qual = _qualname(f)
            if qual and qual.startswith("subprocess."):
                for kw in n.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        rep.error(relstr, f"line {n.lineno}: shell=True (argument vectors only, C29)")
            if qual in ("os.system", "os.popen", "os.startfile") and not is_tool:
                rep.error(relstr, f"line {n.lineno}: `{qual}` (argument vectors only, C29)")
            if qual in ("eval", "exec") and not (is_test or is_tool):
                rep.error(relstr, f"line {n.lineno}: `{qual}`")
            if qual == "time.sleep" and layer in ("core", "domain", "application", "infrastructure") and rel.name not in ("atomicio.py", "com_worker.py") and not is_test:
                rep.warn(relstr, f"line {n.lineno}: time.sleep in logic (use injected Clock/Scheduler)")
            if qual == "print" and not (is_test or is_tool):
                rep.warn(relstr, f"line {n.lineno}: print() (use logging)")
        if isinstance(n, ast.Attribute) and n.attr == "executable" and _qualname(n) == "sys.executable":
            if layer in ("application", "infrastructure") and not is_test:
                rep.error(relstr, f"line {n.lineno}: sys.executable (never run user code with the app's own interpreter, C21.3)")
        if isinstance(n, ast.ExceptHandler):
            if n.type is None:
                rep.error(relstr, f"line {n.lineno}: bare `except:`")
            elif isinstance(n.type, ast.Name) and n.type.id in ("Exception", "BaseException"):
                if len(n.body) == 1 and isinstance(n.body[0], ast.Pass):
                    rep.warn(relstr, f"line {n.lineno}: `except {n.type.id}: pass` swallows errors")
    if in_ui_like and not is_test and rel.name != "tokens.py":
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and COLOR_RE.search(n.value):
                rep.error(relstr, f"line {n.lineno}: hard-coded colour {COLOR_RE.search(n.value).group(0)} (use design tokens, E2)")
    return tree


def _in_protocol(tree: ast.Module, fn: ast.AST) -> bool:
    for c in ast.walk(tree):
        if isinstance(c, ast.ClassDef) and fn in c.body:
            return any((isinstance(b, ast.Name) and b.id == "Protocol") or (isinstance(b, ast.Attribute) and b.attr == "Protocol") for b in c.bases)
    return False


def _qualname(node: ast.AST) -> str:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def progress(root: Path, expected_path: Path, rep: Report) -> List[str]:
    lines: List[str] = []
    if not expected_path.is_file():
        return lines
    data = json.loads(expected_path.read_text(encoding="utf-8"))
    for pid, files in data.items():
        have = [f for f in files if (root / f).is_file()]
        lines.append(f"  {pid}: {len(have)}/{len(files)} files present")
        for f in files:
            if (root / f).is_file() and f.endswith(".py") and not f.startswith(("tests/", "tools/")):
                stem = Path(f).stem
                if not list((root / "tests").rglob(f"test_{stem}.py")) if (root / "tests").is_dir() else True:
                    rep.warn(f, f"no tests/**/test_{stem}.py found")
    return lines


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".", help="repo root (default: current directory)")
    ap.add_argument("--expected", default="tools/expected_files.json")
    ap.add_argument("--quiet", action="store_true", help="only print errors")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    rep = Report()
    cache: Dict[Path, Set[str]] = {}
    files = discover(root)
    for f in files:
        check_file(root, f, rep, cache)
    prog = progress(root, root / args.expected, rep)
    by_file: Dict[str, List[Tuple[str, str]]] = {}
    for sev, f, msg in rep.items:
        if args.quiet and sev != "ERROR":
            continue
        by_file.setdefault(f, []).append((sev, msg))
    for f in sorted(by_file):
        print(f)
        for sev, msg in by_file[f]:
            print(f"  {sev:5} {msg}")
    warns = sum(1 for s, _, _ in rep.items if s == "WARN")
    print(f"\nchecked {len(files)} python files: {rep.errors} error(s), {warns} warning(s)")
    if prog:
        print("pack progress:")
        print("\n".join(prog))
    return 1 if rep.errors else 0


if __name__ == "__main__":
    sys.exit(main())
