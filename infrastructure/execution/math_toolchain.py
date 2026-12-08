"""Detect the maths tool stack lecturers already have installed (P3-31).

* **R**: ``Rscript`` on PATH, ``R_HOME``, the R-core registry key, or ``C:\\Program Files\\R\\R-*``.
  The Rmath maths library ships inside every R install, so finding R means Rmath is there too.
* **LaTeX**: ``pdflatex`` / ``xelatex`` / ``lualatex`` on PATH or in the usual MiKTeX / TeX Live
  folders. The ``--version`` banner tells MiKTeX and TeX Live apart.
* **Python maths stack**: NumPy, SciPy, matplotlib, pandas and SymPy. Each interpreter
  the app already found is checked, plus Anaconda / Miniconda installs (``CONDA_PREFIX``,
  ``CONDA_EXE``, ``~/anaconda3``, ``~/miniconda3``, ``%LOCALAPPDATA%``, ``C:\\ProgramData``).

Every OS call goes through an injectable port, so all of this is testable on Linux. Each
probe is time-bounded and never raises. Nothing here is Qt.
"""
from __future__ import annotations

import glob as _glob
import json
import ntpath
import os
import posixpath
import re
import shutil
from dataclasses import dataclass, field
from typing import Callable, Iterable, Mapping, Optional, Sequence, Tuple

from contracts.view_states import MathToolItem
from infrastructure.execution.environment_probe import RegistryReader, winreg_reader
from infrastructure.execution.toolchain import ProbeResult, ProbeRunner, subprocess_probe

MATH_PACKAGES: Tuple[Tuple[str, str], ...] = (
    ("numpy", "NumPy"),
    ("scipy", "SciPy"),
    ("matplotlib", "matplotlib"),
    ("pandas", "pandas"),
    ("sympy", "SymPy"),
)

# Runs inside the *target* interpreter. Uses metadata only (no heavy imports), so it is fast.
_STACK_SCRIPT = (
    "import json,sys\n"
    "try:\n"
    "    from importlib.metadata import version, PackageNotFoundError\n"
    "except Exception:\n"
    "    version=None\n"
    "out={'python':sys.version.split()[0],'prefix':sys.prefix,"
    "'conda':__import__('os').path.isdir(__import__('os').path.join(sys.prefix,'conda-meta')),'pkgs':{}}\n"
    "for n in sys.argv[1:]:\n"
    "    try:\n"
    "        out['pkgs'][n]=version(n) if version else None\n"
    "    except Exception:\n"
    "        out['pkgs'][n]=None\n"
    "print('PWJSON'+json.dumps(out))\n"
)

_R_VERSION = re.compile(r"R(?:script)?\s*\(R\)\s*version\s+(\d+\.\d+\.\d+)|R version\s+(\d+\.\d+\.\d+)")
_MIKTEX = re.compile(r"\(MiKTeX\s+([\d.]+)\)|MiKTeX[- ]\S*\s+[\d.]+\s+\(MiKTeX\s+([\d.]+)\)")
_TEXLIVE = re.compile(r"\(TeX Live\s+(\d{4})[^)]*\)")


def parse_r_version(text: str) -> str:
    m = _R_VERSION.search(text or "")
    return (m.group(1) or m.group(2)) if m else ""


def parse_tex_banner(text: str) -> Tuple[str, str]:
    """('MiKTeX' | 'TeX Live' | 'LaTeX', version) from a ``pdflatex --version`` banner."""
    text = text or ""
    m = _MIKTEX.search(text)
    if m:
        return "MiKTeX", m.group(1) or m.group(2) or ""
    m = _TEXLIVE.search(text)
    if m:
        return "TeX Live", m.group(1)
    first = text.strip().splitlines()[0] if text.strip() else ""
    ver = re.search(r"(\d+(?:\.\d+)+)", first)
    return ("LaTeX", ver.group(1) if ver else "") if "TeX" in first else ("", "")


def parse_stack_output(text: str) -> Optional[dict]:
    for line in (text or "").splitlines():
        if line.startswith("PWJSON"):
            try:
                data = json.loads(line[6:])
            except ValueError:
                return None
            return data if isinstance(data, dict) else None
    return None


@dataclass
class MathToolProbe:
    """Finds R, LaTeX and the Python maths stack. All OS access is injectable."""

    probe: ProbeRunner = subprocess_probe
    which: Callable[[str], Optional[str]] = shutil.which
    exists: Callable[[str], bool] = os.path.isfile
    isdir: Callable[[str], bool] = os.path.isdir
    glob: Callable[[str], Sequence[str]] = _glob.glob
    env: Mapping[str, str] = field(default_factory=lambda: dict(os.environ))
    registry: Optional[RegistryReader] = None
    is_windows: bool = os.name == "nt"
    timeout_s: float = 8.0

    # ------------------------------------------------------------------ helpers
    @property
    def _p(self):
        """Path rules of the probed OS (ntpath on Windows), so fakes work on any host."""
        return ntpath if self.is_windows else posixpath

    def _run(self, argv: Sequence[str], timeout: Optional[float] = None) -> ProbeResult:
        try:
            return self.probe(list(argv), timeout or self.timeout_s, None, None)
        except Exception as exc:  # a probe must never take the app down
            return ProbeResult(False, None, "", str(exc))

    def _exe(self, name: str) -> str:
        return name + (".exe" if self.is_windows else "")

    def _first_existing(self, paths: Iterable[str]) -> str:
        for p in paths:
            if p and self.exists(p):
                return p
        return ""

    # ------------------------------------------------------------------ R
    def r_candidates(self) -> list[str]:
        exe = self._exe("Rscript")
        out: list[str] = []
        on_path = self.which("Rscript")
        if on_path:
            out.append(on_path)
        r_home = self.env.get("R_HOME", "")
        if r_home:
            out += [self._p.join(r_home, "bin", exe), self._p.join(r_home, "bin", "x64", exe)]
        if self.is_windows:
            reg = self.registry or winreg_reader()
            for hive in ("HKLM", "HKCU"):
                install = reg.read(hive, r"SOFTWARE\R-core\R", "InstallPath")
                if install:
                    out.append(self._p.join(install, "bin", exe))
            local = self.env.get("LOCALAPPDATA", "")
            roots = [self.env.get("ProgramFiles", r"C:\Program Files")]
            if local:  # an empty LOCALAPPDATA must not become a relative "Programs" glob
                roots.append(self._p.join(local, "Programs"))
            for root in roots:
                if root and self._p.isabs(root):
                    found = self.glob(self._p.join(root, "R", "R-*", "bin", exe))
                    out += sorted(found, key=self._r_version_key, reverse=True)
        seen, uniq = set(), []
        for p in out:
            if not self._p.isabs(p):
                continue
            k = self._p.normcase(p)
            if k not in seen:
                seen.add(k)
                uniq.append(p)
        return uniq

    def probe_r(self) -> MathToolItem:
        for path in self.r_candidates():
            if path != self.which("Rscript") and not self.exists(path):
                continue
            res = self._run([path, "--version"])
            ver = parse_r_version(f"{res.stdout}\n{res.stderr}")
            if ver:
                return MathToolItem("r", "R", True, ver, path, "Includes the Rmath maths library.")
        return MathToolItem("r", "R", False, note="Not found. Install R from CRAN to run .R scripts.")

    # ------------------------------------------------------------------ LaTeX
    def tex_candidates(self) -> list[str]:
        out: list[str] = []
        for name in ("pdflatex", "xelatex", "lualatex"):
            p = self.which(name)
            if p:
                out.append(p)
        if self.is_windows:
            exe = self._exe("pdflatex")
            local = self.env.get("LOCALAPPDATA", "")
            pf = self.env.get("ProgramFiles", r"C:\Program Files")
            for base in (self._p.join(local, "Programs", "MiKTeX") if local else "",
                         self._p.join(pf, "MiKTeX"),
                         self._p.join(self.env.get("ProgramData", r"C:\ProgramData"), "MiKTeX")):
                if base:
                    out += [self._p.join(base, "miktex", "bin", "x64", exe), self._p.join(base, "miktex", "bin", exe)]
            out += sorted(self.glob(r"C:\texlive\*\bin\windows\pdflatex.exe"), reverse=True)
            out += sorted(self.glob(r"C:\texlive\*\bin\win64\pdflatex.exe"), reverse=True)
        else:
            out += sorted(self.glob("/usr/local/texlive/*/bin/*/pdflatex"), reverse=True)
        return out

    def _r_version_key(self, path: str) -> tuple:
        """R-4.10.1 sorts after R-4.9.3 (numeric, not text, order)."""
        folder = self._p.basename(self._p.dirname(self._p.dirname(path)))  # .../R-4.10.1/bin/Rscript
        nums = re.findall(r"[0-9]+", folder)
        return tuple(int(n) for n in nums), folder

    def probe_latex(self) -> MathToolItem:
        tried = set()
        for path in self.tex_candidates():
            key = self._p.normcase(path)
            if key in tried:
                continue
            tried.add(key)
            if not (path in (self.which("pdflatex"), self.which("xelatex"), self.which("lualatex")) or self.exists(path)):
                continue
            res = self._run([path, "--version"])
            dist, ver = parse_tex_banner(f"{res.stdout}\n{res.stderr}")
            if dist:
                engines = [n for n in ("pdflatex", "xelatex", "lualatex")
                           if self.which(n) or self.exists(self._p.join(self._p.dirname(path), self._exe(n)))]
                return MathToolItem("latex", dist, True, ver, path,
                                    "Engines: " + ", ".join(engines) if engines else "")
        return MathToolItem("latex", "LaTeX", False, note="Not found. Install MiKTeX or TeX Live to compile .tex files.")

    # ------------------------------------------------------------------ Python maths stack
    def conda_pythons(self) -> list[str]:
        exe = "python.exe" if self.is_windows else self._p.join("bin", "python")
        roots: list[str] = []
        if self.env.get("CONDA_PREFIX"):
            roots.append(self.env["CONDA_PREFIX"])
        conda_exe = self.env.get("CONDA_EXE", "")
        if conda_exe and self._p.isabs(conda_exe):  # <root>/Scripts/conda.exe or <root>/bin/conda
            roots.append(self._p.dirname(self._p.dirname(conda_exe)))
        home = self.env.get("USERPROFILE") or self.env.get("HOME") or ""
        names = ("anaconda3", "miniconda3", "Anaconda3", "Miniconda3", "miniforge3", "mambaforge")
        if home:
            roots += [self._p.join(home, n) for n in names]
        if self.is_windows:
            for base in (self.env.get("LOCALAPPDATA", ""), self.env.get("ProgramData", r"C:\ProgramData")):
                if base:
                    roots += [self._p.join(base, n) for n in names]
        out, seen = [], set()
        for r in roots:
            if not r or not self._p.isabs(r):  # never probe relative to the current folder
                continue
            p = self._p.join(r, exe)
            k = self._p.normcase(p)
            if k not in seen and self.exists(p):
                seen.add(k)
                out.append(p)
        return out

    def probe_python_stack(self, interpreters: Sequence[str] = ()) -> Tuple[MathToolItem, Tuple[MathToolItem, ...]]:
        """(best interpreter summary, one item per interpreter checked). Best = most packages,
        then conda, then first found."""
        checked: list[MathToolItem] = []
        best: Optional[Tuple[Tuple[int, int, int], MathToolItem]] = None
        seen = set()
        names = [n for n, _ in MATH_PACKAGES]
        for order, path in enumerate(list(interpreters) + self.conda_pythons()):
            k = self._p.normcase(path)
            if not path or k in seen:
                continue
            seen.add(k)
            res = self._run([path, "-c", _STACK_SCRIPT, *names], timeout=15.0)
            data = parse_stack_output(res.stdout)
            if data is None:
                continue
            pkgs = data.get("pkgs") or {}
            have = [(label, pkgs.get(n)) for n, label in MATH_PACKAGES if pkgs.get(n)]
            missing = [label for n, label in MATH_PACKAGES if not pkgs.get(n)]
            kind = "Anaconda" if data.get("conda") else "Python"
            details = tuple(f"{label} {v}" for label, v in have)
            note = ("Missing: " + ", ".join(missing)) if missing else "Full maths stack."
            item = MathToolItem("pystack", kind, bool(have), str(data.get("python", "")), path, note, details)
            checked.append(item)
            score = (len(have), 1 if data.get("conda") else 0, -order)
            if best is None or score > best[0]:
                best = (score, item)
        if best is None or best[0][0] == 0:
            return (MathToolItem("pystack", "Python maths libraries", False,
                                 note="NumPy/SciPy/matplotlib/pandas/SymPy not found in any detected Python."),
                    tuple(checked))
        return best[1], tuple(checked)

    # ------------------------------------------------------------------ all
    def probe_all(self, interpreters: Sequence[str] = ()) -> Tuple[MathToolItem, ...]:
        best, others = self.probe_python_stack(interpreters)
        extra = tuple(i for i in others if i.path != best.path)
        return (self.probe_r(), self.probe_latex(), best) + extra
