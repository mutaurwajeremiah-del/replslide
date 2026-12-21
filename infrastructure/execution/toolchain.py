from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

from contracts.errors import ValidationError
from contracts.view_states import (
    CompilerEnv,
    EnvItem,
    EnvironmentViewState,
    PythonEnv,
)
from infrastructure.execution.run_plan import (
    CompilerInfo,
    InterpreterInfo,
    JdkInfo,
    NodeInfo,
    build_cpp_compile_plan,
    derive_cpp_compiler,
)

@dataclass(frozen=True)
class ProbeResult:
    """Captures the outcome of a process probe."""

    ok: bool
    returncode: Optional[int]
    stdout: str
    stderr: str
    timed_out: bool = False
    error: str = ""

ProbeRunner = Callable[
    [Sequence[str], float, Optional[Mapping[str, str]], Optional[str]],
    ProbeResult,
]

def subprocess_probe(
    argv: Sequence[str],
    timeout_s: float,
    env: Optional[Mapping[str, str]] = None,
    cwd: Optional[str] = None,
) -> ProbeResult:
    """Execute a bounded, shell-free process probe."""
    import logging

    logger = logging.getLogger(__name__)
    merged_env = os.environ.copy()
    if env is not None:
        merged_env.update(env)

    kwargs: dict[str, object] = {
        "args": list(argv),
        "capture_output": True,
        "text": True,
        # Non-ASCII user names / localized tool banners must not crash the probe.
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout_s,
        "shell": False,
        "cwd": cwd,
        "env": merged_env,
    }

    if os.name == "nt":
        kwargs["creationflags"] = 0x08000000

    try:
        result = subprocess.run(**kwargs)
        return ProbeResult(
            ok=result.returncode == 0,
            returncode=result.returncode,
            stdout=result.stdout or "",
            stderr=result.stderr or "",
        )
    except subprocess.TimeoutExpired as exc:
        return ProbeResult(
            ok=False,
            returncode=None,
            stdout=exc.stdout.decode(errors="replace")
            if isinstance(exc.stdout, bytes)
            else exc.stdout or "",
            stderr=exc.stderr.decode(errors="replace")
            if isinstance(exc.stderr, bytes)
            else exc.stderr or "",
            timed_out=True,
        )
    except OSError as exc:
        logger.debug("Process probe could not start: %s", exc)
        return ProbeResult(
            ok=False,
            returncode=None,
            stdout="",
            stderr="",
            error=str(exc),
        )

def parse_py_launcher_list(text: str) -> list[tuple[str, str]]:
    """Parse interpreter entries from Windows py -0p output."""
    results: list[tuple[str, str]] = []

    for line in text.splitlines():
        match = re.search(
            r"-V:([^\s*]+)\s+\*?\s*(.+?python(?:w)?\.exe)\s*$",
            line,
            re.IGNORECASE,
        )
        if match:
            results.append((match.group(1), match.group(2).strip()))

    return results

def is_store_alias(path: str) -> bool:
    """Identify Windows Store execution aliases."""
    normalized = path.replace("/", "\\").lower()
    return "\\windowsapps\\python" in normalized and normalized.endswith(".exe")

def parse_set_output(text: str) -> dict[str, str]:
    """Parse cmd set output while preserving additional equals signs."""
    result: dict[str, str] = {}

    for line in text.splitlines():
        if "=" not in line:
            continue

        key, value = line.split("=", 1)
        # cmd.exe emits drive-current-directory entries such as =C:=C:\...
        # Their empty key is meaningful and must be retained.
        if key or line.startswith("="):
            result[key] = value

    return result

def validate_vcvars_path(path: str) -> str:
    """Validate a Visual Studio batch-file path before command construction."""
    forbidden = set("&|<>^%\"'`\r\n")

    if (
        not path
        or any(char in forbidden for char in path)
        or not path.lower().endswith(".bat")
    ):
        raise ValidationError(
            "UNSAFE_PATH",
            "The Visual Studio environment script path is invalid.",
            recovery_action="check_compiler_installation",
        )

    return path

class ToolchainDetector:
    """Detect and verify installed Python interpreters and C compilers."""

    def __init__(
        self,
        probe: ProbeRunner = subprocess_probe,
        *,
        env: Optional[Mapping[str, str]] = None,
        exists: Callable[[str], bool] = os.path.exists,
        which: Callable[[str], Optional[str]] = shutil.which,
        is_windows: bool = os.name == "nt",
    ) -> None:
        self._probe = probe
        self._env = dict(os.environ if env is None else env)
        self._exists = exists
        self._which = which
        self._is_windows = is_windows

    @staticmethod
    def _normalise(path: str) -> str:
        return os.path.normcase(os.path.abspath(os.path.expanduser(path)))

    def _verify_python(self, path: str, source: str) -> Optional[InterpreterInfo]:
        result = self._probe([path, "--version"], 5.0, None, None)
        output = f"{result.stdout}\n{result.stderr}"
        match = re.search(r"Python\s+(\d+\.\d+\.\d+)", output)

        if not match:
            return None

        note = ""
        actual_source = source

        if re.search(r"conda[\\/]+envs", path, re.IGNORECASE):
            actual_source = "conda"
            note = "Detected inside a Conda environment."

        return InterpreterInfo(
            path=path,
            version=match.group(1),
            source=actual_source,
            available=True,
            note=note,
        )

    def detect_python(
        self,
        *,
        project_root: Optional[Path] = None,
        configured: Optional[str] = None,
    ) -> list[InterpreterInfo]:
        """Find Python interpreters and verify their reported versions."""
        candidates: list[tuple[str, str]] = []

        if project_root is not None:
            venv = (
                project_root / ".venv" / "Scripts" / "python.exe"
                if self._is_windows
                else project_root / ".venv" / "bin" / "python"
            )
            if self._exists(str(venv)):
                candidates.append((str(venv), "venv"))

        if configured:
            candidates.append((configured, "configured"))

        if self._is_windows:
            launcher = self._which("py")
            if launcher:
                result = self._probe([launcher, "-0p"], 5.0, None, None)
                if result.ok:
                    candidates.extend(
                        (path, "py_launcher")
                        for _, path in parse_py_launcher_list(result.stdout)
                    )

            where = self._which("where")
            if where:
                result = self._probe([where, "python"], 5.0, None, None)
                if result.ok:
                    candidates.extend(
                        (line.strip(), "where")
                        for line in result.stdout.splitlines()
                        if line.strip()
                    )

        python = self._which("python")
        if python:
            candidates.append((python, "where"))

        found: list[InterpreterInfo] = []
        seen: set[str] = set()

        for path, source in candidates:
            normalised = self._normalise(path)

            if normalised in seen:
                continue

            seen.add(normalised)

            if is_store_alias(path):
                # Store aliases are allowed only when --version proves they work.
                pass

            info = self._verify_python(path, source)
            if info is not None:
                found.append(info)

        return found

    def _compiler_candidates(
        self,
        configured: Optional[str],
    ) -> list[CompilerInfo]:
        candidates: list[CompilerInfo] = []

        if configured:
            kind = Path(configured).name.lower()
            kind = "clang" if "clang" in kind else "msvc" if kind == "cl.exe" else "gcc"
            candidates.append(
                CompilerInfo(kind, configured, "", env_overrides={})
            )

        for name, kind in (("gcc", "gcc"), ("clang", "clang")):
            path = self._which(name)
            if path:
                candidates.append(CompilerInfo(kind, path, ""))

        if self._is_windows:
            for directory in (
                "C:/msys64/ucrt64/bin",
                "C:/msys64/mingw64/bin",
                "C:/mingw64/bin",
            ):
                for name, kind in (("gcc.exe", "gcc"), ("clang.exe", "clang")):
                    candidate = Path(directory) / name
                    if self._exists(str(candidate)):
                        overrides = {
                            "PATH": directory + os.pathsep
                            + self._env.get("PATH", "")
                        }
                        candidates.append(
                            CompilerInfo(
                                kind,
                                str(candidate),
                                "",
                                env_overrides=overrides,
                            )
                        )

        return candidates

    def _detect_msvc(self) -> list[CompilerInfo]:
        if not self._is_windows:
            return []

        program_files = self._env.get(
            "ProgramFiles(x86)",
            r"C:\Program Files (x86)",
        )
        vswhere = (
            Path(program_files)
            / "Microsoft Visual Studio"
            / "Installer"
            / "vswhere.exe"
        )

        if not self._exists(str(vswhere)):
            return []

        result = self._probe(
            [
                str(vswhere),
                "-latest",
                "-products",
                "*",
                "-requires",
                "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                "-property",
                "installationPath",
            ],
            10.0,
            None,
            None,
        )

        if not result.ok or not result.stdout.strip():
            return []

        installation = result.stdout.strip().splitlines()[0].strip()
        vcvars = str(
            Path(installation)
            / "VC"
            / "Auxiliary"
            / "Build"
            / "vcvarsall.bat"
        )

        validate_vcvars_path(vcvars)

        # The batch-file path is validated first. cmd.exe is needed because
        # vcvarsall.bat modifies the environment of its calling process.
        capture = self._probe(
            [
                "cmd.exe",
                "/d",
                "/c",
                "call",
                vcvars,
                "x64",
                ">nul",
                "&&",
                "set",
            ],
            20.0,
            None,
            None,
        )

        if not capture.ok:
            return []

        # Drop cmd.exe's "=C:" drive-directory pseudo-variables: they are not valid
        # environment names for CreateProcess and broke every MSVC compile.
        captured_env = {
            key: value
            for key, value in parse_set_output(capture.stdout).items()
            if key and not key.startswith("=")
        }
        # Windows spells it "Path"; look it up case-insensitively.
        path_value = next((v for k, v in captured_env.items() if k.upper() == "PATH"), "")
        cl_path = self._which("cl") if path_value else None

        if path_value:
            search_paths = path_value.split(os.pathsep)
            cl_path = next(
                (
                    str(Path(directory) / "cl.exe")
                    for directory in search_paths
                    if self._exists(str(Path(directory) / "cl.exe"))
                ),
                cl_path,
            )

        if not cl_path:
            return []

        return [
            CompilerInfo(
                "msvc",
                cl_path,
                "",
                env_overrides=captured_env,
                note="Visual Studio x64 environment captured.",
            )
        ]

    def detect_c_compilers(
        self,
        *,
        configured: Optional[str] = None,
    ) -> list[CompilerInfo]:
        """Find C compilers and verify them with actual test compilations."""
        candidates = self._compiler_candidates(configured)
        candidates.extend(self._detect_msvc())

        found: list[CompilerInfo] = []
        seen: set[str] = set()

        for compiler in candidates:
            key = self._normalise(compiler.path)
            if key in seen:
                continue
            seen.add(key)

            # cl.exe has no --version: run it bare (it prints its banner to stderr and
            # exits non-zero), so judge it by the banner rather than the exit code.
            is_msvc = compiler.kind == "msvc"
            result = self._probe(
                [compiler.path] if is_msvc else [compiler.path, "--version"],
                5.0,
                compiler.env_overrides,
                None,
            )

            if is_msvc:
                banner = (result.stderr or "") + (result.stdout or "")
                if result.returncode is None or "Microsoft" not in banner:
                    continue
                result = ProbeResult(
                    ok=True,
                    returncode=result.returncode,
                    stdout=result.stderr or result.stdout,
                    stderr="",
                )
            elif not result.ok:
                continue

            version = (
                result.stdout or result.stderr
            ).splitlines()

            verified = CompilerInfo(
                kind=compiler.kind,
                path=compiler.path,
                version=version[0].strip() if version else "",
                available=False,
                env_overrides=dict(compiler.env_overrides),
                note=compiler.note,
            )

            found.append(self.test_compile(verified))

        return found

    def test_compile(self, compiler: CompilerInfo) -> CompilerInfo:
        """Compile a temporary C program to verify real compiler availability."""
        source_text = "int main(void){return 0;}\n"

        try:
            with tempfile.TemporaryDirectory(prefix="presentation_probe_") as temp:
                directory = Path(temp)
                source = directory / "probe.c"
                output = directory / (
                    "probe.exe" if self._is_windows else "probe"
                )
                source.write_text(source_text, encoding="utf-8")

                if compiler.kind == "msvc":
                    argv = [
                        compiler.path,
                        "/nologo",
                        "/W4",
                        str(source),
                        f"/Fe:{output}",
                    ]
                else:
                    argv = [
                        compiler.path,
                        "-std=c17",
                        "-Wall",
                        "-Wextra",
                        str(source),
                        "-o",
                        str(output),
                    ]

                result = self._probe(
                    argv,
                    15.0,
                    compiler.env_overrides,
                    str(directory),
                )

                if result.ok:
                    return CompilerInfo(
                        compiler.kind,
                        compiler.path,
                        compiler.version,
                        True,
                        dict(compiler.env_overrides),
                        "Test compilation succeeded.",
                    )

                detail = (result.stderr or result.error).strip()
                return CompilerInfo(
                    compiler.kind,
                    compiler.path,
                    compiler.version,
                    False,
                    dict(compiler.env_overrides),
                    detail or "Test compilation failed.",
                )

        except OSError as exc:
            return CompilerInfo(
                compiler.kind,
                compiler.path,
                compiler.version,
                False,
                dict(compiler.env_overrides),
                str(exc),
            )

    _CPP17_PROBE = (
        "#include <vector>\n#include <optional>\n"
        "int main(){ std::vector<int> v{1}; std::optional<int> o{0};"
        " return static_cast<int>(v.size()) - 1 + *o; }\n"
    )

    def verify_cpp_compiler(self, c_compiler: CompilerInfo) -> CompilerInfo:
        """P1-8: derive the C++ driver for a C compiler and prove it builds and links C++17."""
        cpp = derive_cpp_compiler(c_compiler, exists=self._exists, which=self._which)
        try:
            with tempfile.TemporaryDirectory(prefix="presentation_cpp_probe_") as temp:
                directory = Path(temp)
                source = directory / "probe.cpp"
                output = directory / ("probe.exe" if self._is_windows else "probe")
                source.write_text(self._CPP17_PROBE, encoding="utf-8")
                plan = build_cpp_compile_plan(cpp, source, output, cwd=directory, benchmark=True)
                result = self._probe(plan.argv, 20.0, cpp.env_overrides, str(directory))
        except (OSError, ValidationError) as exc:
            return replace(cpp, available=False, note=str(exc))
        if result.ok:
            note = cpp.note or "C++17 test compilation succeeded."
            return replace(cpp, available=True, note=note)
        # MSVC's cl.exe writes its diagnostics to stdout, not stderr.
        detail = (result.stderr or getattr(result, "stdout", "") or result.error or "").strip().splitlines()
        return replace(cpp, available=False, note=(detail[0] if detail else "C++17 test compilation failed."))

    def pick_python(
        self,
        infos: Sequence[InterpreterInfo],
        *,
        preferred: Optional[str] = None,
    ) -> Optional[InterpreterInfo]:
        """Choose a verified interpreter, preferring an explicit selection."""
        available = [info for info in infos if info.available]

        if preferred:
            target = self._normalise(preferred)
            for info in available:
                if self._normalise(info.path) == target:
                    return info

        return available[0] if available else None

    def pick_compiler(
        self,
        infos: Sequence[CompilerInfo],
        *,
        preferred: Optional[str] = None,
    ) -> Optional[CompilerInfo]:
        """Choose a successfully test-compiled compiler."""
        available = [info for info in infos if info.available]

        if preferred:
            target = self._normalise(preferred)
            for info in available:
                if self._normalise(info.path) == target:
                    return info

        return available[0] if available else None

    def environment_view(
        self,
        interpreters: Sequence[InterpreterInfo],
        compilers: Sequence[CompilerInfo],
        *,
        powerpoint: EnvItem,
        libreoffice: EnvItem,
        qtpdf_available: bool,
    ) -> EnvironmentViewState:
        """Convert detected tools into the environment card's view state."""
        python = self.pick_python(interpreters)
        compiler = self.pick_compiler(compilers)

        return EnvironmentViewState(
            powerpoint=powerpoint,
            python=PythonEnv(
                found=python is not None,
                version=python.version if python else "",
                path=python.path if python else "",
                note=python.note if python else "No verified Python interpreter found.",
            ),
            c_compiler=CompilerEnv(
                found=compiler is not None,
                name=compiler.kind if compiler else "",
                version=compiler.version if compiler else "",
                path=compiler.path if compiler else "",
                note=compiler.note if compiler else "No verified C compiler found.",
            ),
            libreoffice=libreoffice,
            qtpdf_available=qtpdf_available,
        )

    def detect_jdk(self) -> JdkInfo:
        """Detect a Java Development Kit (javac + java) from JAVA_HOME, PATH, or common folders."""
        exe = ".exe" if self._is_windows else ""
        candidates: list[str] = []
        java_home = self._env.get("JAVA_HOME", "").strip()
        if java_home:
            candidates.append(os.path.join(java_home, "bin", f"javac{exe}"))
        on_path = self._which("javac")
        if on_path:
            candidates.append(on_path)
        if self._is_windows:
            pf = self._env.get("ProgramFiles", r"C:\Program Files")
            for vendor in ("Microsoft", "Eclipse Adoptium", "Java", "Zulu", "BellSoft"):
                base = os.path.join(pf, vendor)
                if os.path.isdir(base):
                    try:
                        for entry in sorted(os.listdir(base), reverse=True):
                            if "jdk" in entry.lower():
                                candidates.append(os.path.join(base, entry, "bin", f"javac{exe}"))
                    except OSError:
                        continue

        seen: set[str] = set()
        for javac in candidates:
            if not javac or not self._exists(javac):
                continue
            norm = self._normalise(javac)
            if norm in seen:
                continue
            seen.add(norm)
            java = os.path.join(os.path.dirname(javac), f"java{exe}")
            if not self._exists(java):
                continue
            res = self._probe([javac, "-version"], 5.0, None, None)
            if not res.ok:
                continue
            text = f"{res.stdout}\n{res.stderr}".strip()
            m = re.search(r"javac\s+(\d+(?:\.\d+)*)", text)
            version = m.group(1) if m else text.splitlines()[0] if text else ""
            major_m = re.match(r"(\d+)", version)
            major = int(major_m.group(1)) if major_m else 0
            if major >= 22:
                note = "JDK 22+ supports multi-file quick-run (JEP 458)."
            elif major >= 21:
                note = "JDK 21 LTS recommended. Multi-file quick-run requires JDK 22+."
            elif major >= 11:
                note = f"JDK {major} detected. JDK 21 LTS or newer is recommended (multi-file quick-run requires 22+)."
            else:
                note = "Older JDK detected; JDK 21 LTS or newer is recommended."
            return JdkInfo(javac_path=javac, java_path=java, version=version, major=major, available=True, note=note)

        return JdkInfo(
            javac_path="",
            java_path="",
            version="",
            major=0,
            available=False,
            note="No JDK found. Install JDK 21 LTS or newer and set JAVA_HOME.",
        )

    def detect_node(self) -> NodeInfo:
        """Detect Node.js from PATH or standard install folders."""
        exe = ".exe" if self._is_windows else ""
        candidates: list[str] = []
        on_path = self._which("node")
        if on_path:
            candidates.append(on_path)
        if self._is_windows:
            pf = self._env.get("ProgramFiles", r"C:\Program Files")
            candidates.append(os.path.join(pf, "nodejs", f"node{exe}"))
        for node in candidates:
            if not node or not self._exists(node):
                continue
            res = self._probe([node, "-v"], 5.0, None, None)
            if not res.ok:
                continue
            text = f"{res.stdout}\n{res.stderr}".strip()
            m = re.search(r"v?(\d+(?:\.\d+)*)", text)
            version = m.group(1) if m else text
            major_m = re.match(r"(\d+)", version)
            major = int(major_m.group(1)) if major_m else 0
            return NodeInfo(path=node, version=version, major=major, available=True, note=f"Node.js {version}")
        return NodeInfo(path="", version="", major=0, available=False, note="No Node.js found. Install Node.js LTS.")
