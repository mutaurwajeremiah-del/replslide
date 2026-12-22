from __future__ import annotations

import hashlib
import os
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence, Tuple

from contracts.enums import InputPolicy
from contracts.errors import ValidationError

@dataclass(frozen=True)
class InterpreterInfo:
    """Describes a detected Python interpreter."""

    path: str
    version: str
    source: str
    available: bool = True
    note: str = ""

@dataclass(frozen=True)
class CompilerInfo:
    """Describes a detected C compiler and its environment."""

    kind: str
    path: str
    version: str
    available: bool = False
    env_overrides: Mapping[str, str] = field(default_factory=dict)
    note: str = ""

@dataclass(frozen=True)
class RunPlan:
    """Immutable argument-vector execution plan."""

    executable: str
    args: Tuple[str, ...]
    cwd: str
    env_overrides: Mapping[str, str]
    stdin_policy: InputPolicy
    timeout_s: float
    encoding: str = "utf-8"
    label: str = "run"
    memory_limit_bytes: Optional[int] = 512 * 1024 * 1024
    output_max_bytes: Optional[int] = 10 * 1024 * 1024

    @property
    def argv(self) -> list[str]:
        """Return the executable followed by its arguments."""
        return [self.executable, *self.args]

def command_preview(plan: RunPlan) -> str:
    """Return a human-readable command preview; it is not executable."""
    def quote(value: str) -> str:
        if not value or any(char.isspace() or char in '"\\' for char in value):
            return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
        return value

    return " ".join(quote(value) for value in plan.argv)

def split_extra_flags(
    text: str,
    *,
    windows: bool = os.name == "nt",
) -> list[str]:
    """Split additional compiler flags without invoking a shell."""
    try:
        flags = shlex.split(text, posix=not windows)
    except ValueError as exc:
        raise ValidationError(
            "BAD_FLAGS",
            "The additional compiler flags contain unbalanced quotes.",
            recovery_action="edit_settings",
            detail=str(exc),
            cause=exc,
        ) from exc

    if windows:
        flags = [
            flag[1:-1]
            if len(flag) >= 2 and flag[0] == flag[-1] and flag[0] in "\"'"
            else flag
            for flag in flags
        ]

    return flags

def default_c_flags(
    kind: str,
    *,
    benchmark: bool = False,
) -> Tuple[str, ...]:
    """Return compiler-specific default flags."""
    normalized = kind.lower()

    if normalized in ("gcc", "clang"):
        if benchmark:
            return ("-std=c17", "-Wall", "-Wextra", "-O2")
        return ("-std=c17", "-Wall", "-Wextra", "-g", "-O0")

    if normalized == "msvc":
        if benchmark:
            return ("/nologo", "/W4", "/O2")
        return ("/nologo", "/W4", "/Zi", "/Od")

    raise ValidationError(
        "UNSUPPORTED_COMPILER",
        f"The compiler type '{kind}' is not supported.",
        recovery_action="choose_another_compiler",
    )

def _ascii_build_stem(stem: str) -> str:
    """The program's file name inside .build. MinGW's linker can read a source called
    "lesson_🎓.c" but cannot write "lesson_🎓.exe" (HPB-018), so a non-ASCII name is
    spelled in ASCII, with a short hash so two such files never share one program."""
    if stem.isascii():
        return stem
    safe = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "-_ ") else "_" for ch in stem)
    digest = hashlib.sha1(stem.encode("utf-8")).hexdigest()[:8]
    return f"{safe.strip() or 'program'}_{digest}"


def build_output_path(
    project_root: Path,
    source: Path,
    *,
    exe_suffix: str = ".exe" if os.name == "nt" else "",
) -> Path:
    """Construct a build output path inside the project's .build directory."""
    root = project_root.resolve()
    source_path = source.resolve()

    try:
        source_path.relative_to(root)
    except ValueError as exc:
        raise ValidationError(
            "PATH_OUTSIDE_PROJECT",
            "The source file is outside the selected project.",
            recovery_action="choose_another_file",
            detail=str(source_path),
            cause=exc,
        ) from exc

    if not source_path.is_file():
        raise ValidationError(
            "SOURCE_NOT_FOUND",
            "The source file could not be found.",
            recovery_action="choose_another_file",
        )

    # An executable suffix matching the source suffix is almost certainly a
    # configuration error; reject it even though the .build directory differs.
    if exe_suffix.lower() == source_path.suffix.lower():
        raise ValidationError(
            "INVALID_BUILD_OUTPUT",
            "The build output cannot use the source file's extension.",
            recovery_action="choose_another_file",
        )

    output = root / ".build" / f"{_ascii_build_stem(source_path.stem)}{exe_suffix}"

    if output.resolve() == source_path:
        raise ValidationError(
            "INVALID_BUILD_OUTPUT",
            "The build output cannot overwrite the source file.",
            recovery_action="choose_another_file",
        )

    return output

def _validate_timeout(timeout_s: float) -> None:
    if timeout_s <= 0:
        raise ValidationError(
            "INVALID_TIMEOUT",
            "The execution timeout must be greater than zero.",
            recovery_action="edit_settings",
        )

def build_python_plan(
    interpreter: InterpreterInfo,
    source: Path,
    *,
    cwd: Path,
    args: Sequence[str] = (),
    env: Optional[Mapping[str, str]] = None,
    timeout_s: float = 30.0,
    stdin_policy: InputPolicy = InputPolicy.INTERACTIVE,
    memory_limit_bytes: Optional[int] = 512 * 1024 * 1024,
    output_max_bytes: Optional[int] = 10 * 1024 * 1024,
) -> RunPlan:
    """Build a Python execution plan."""
    _validate_timeout(timeout_s)

    if not interpreter.available or not interpreter.path:
        raise ValidationError(
            "PYTHON_UNAVAILABLE",
            "The selected Python interpreter is unavailable.",
            recovery_action="choose_another_interpreter",
        )

    environment = {
        "PYTHONUNBUFFERED": "1",
        "PYTHONUTF8": "1",
    }
    environment.update(env or {})

    return RunPlan(
        executable=interpreter.path,
        args=("-u", str(source), *(str(arg) for arg in args)),
        cwd=str(cwd),
        env_overrides=environment,
        stdin_policy=stdin_policy,
        timeout_s=timeout_s,
        label="run",
        memory_limit_bytes=memory_limit_bytes,
        output_max_bytes=output_max_bytes,
    )

def ensure_unbuffered_stdout_stub(build_dir: Path, compiler_kind: str, *, cpp: bool = False) -> Path:
    """Write a tiny start-up hook source file that makes stdout unbuffered for interactive runs."""
    build_dir.mkdir(parents=True, exist_ok=True)
    ext = ".cpp" if cpp else ".c"
    stub_path = build_dir / f"_replslide_unbuf{ext}"
    kind = compiler_kind.lower()
    if kind == "msvc":
        source = (
            "#include <stdio.h>\n"
            "#ifdef __cplusplus\n"
            'extern "C" {\n'
            "#endif\n"
            "static void _replslide_unbuf_stdout(void) {\n"
            "    setvbuf(stdout, NULL, _IONBF, 0);\n"
            "}\n"
            '#pragma section(".CRT$XCU", read)\n'
            '__declspec(allocate(".CRT$XCU")) void (*_replslide_unbuf_stdout_init)(void) = _replslide_unbuf_stdout;\n'
            "#ifdef __cplusplus\n"
            "}\n"
            "#endif\n"
        )
    else:
        source = (
            "#include <stdio.h>\n"
            "static void __attribute__((constructor)) _replslide_unbuf_stdout(void) {\n"
            "    setvbuf(stdout, NULL, _IONBF, 0);\n"
            "}\n"
        )
    try:
        if not stub_path.is_file() or stub_path.read_text(encoding="utf-8") != source:
            stub_path.write_text(source, encoding="utf-8")
    except OSError:
        stub_path.write_text(source, encoding="utf-8")
    return stub_path


def build_c_compile_plan(
    compiler: CompilerInfo,
    source: Path,
    out_exe: Path,
    *,
    cwd: Path,
    flags: Optional[Sequence[str]] = None,
    extra_flags: str = "",
    benchmark: bool = False,
    timeout_s: float = 60.0,
    unbuffered_stdout: bool = False,
) -> RunPlan:
    """Build a C compiler invocation plan."""
    _validate_timeout(timeout_s)

    if not compiler.path:
        raise ValidationError(
            "NO_C_COMPILER",
            "No C compiler has been selected.",
            recovery_action="choose_another_compiler",
        )

    extra = split_extra_flags(extra_flags)
    base_flags = (
        tuple(flags)
        if flags is not None
        else default_c_flags(compiler.kind, benchmark=benchmark)
    )
    sources = [str(source)]
    if unbuffered_stdout and not benchmark:
        is_cpp = source.suffix.lower() in (".cpp", ".cc", ".cxx")
        stub = ensure_unbuffered_stdout_stub(out_exe.parent, compiler.kind, cpp=is_cpp)
        sources.append(str(stub))

    if compiler.kind.lower() == "msvc":
        output_dir = str(out_exe.parent)
        separator = "\\" if os.name == "nt" else os.sep
        output_dir = output_dir.rstrip("/\\") + separator

        argv = (
            *base_flags,
            *extra,
            *sources,
            f"/Fe:{out_exe}",
            f"/Fo:{output_dir}",
        )
    elif compiler.kind.lower() in ("gcc", "clang"):
        argv = (
            *base_flags,
            *extra,
            *sources,
            "-o",
            str(out_exe),
        )
    else:
        raise ValidationError(
            "UNSUPPORTED_COMPILER",
            f"The compiler type '{compiler.kind}' is not supported.",
            recovery_action="choose_another_compiler",
        )

    return RunPlan(
        executable=compiler.path,
        args=tuple(str(arg) for arg in argv),
        cwd=str(cwd),
        env_overrides=dict(compiler.env_overrides),
        stdin_policy=InputPolicy.NONE,
        timeout_s=timeout_s,
        label="compile",
        memory_limit_bytes=None,
        output_max_bytes=10 * 1024 * 1024,
    )

def build_c_run_plan(
    exe: Path,
    *,
    cwd: Path,
    args: Sequence[str] = (),
    env: Optional[Mapping[str, str]] = None,
    timeout_s: float = 30.0,
    stdin_policy: InputPolicy = InputPolicy.INTERACTIVE,
    memory_limit_bytes: Optional[int] = 512 * 1024 * 1024,
    output_max_bytes: Optional[int] = 10 * 1024 * 1024,
) -> RunPlan:
    """Build a plan for executing a compiled C program."""
    _validate_timeout(timeout_s)

    return RunPlan(
        executable=str(exe),
        args=tuple(str(arg) for arg in args),
        cwd=str(cwd),
        env_overrides=dict(env or {}),
        stdin_policy=stdin_policy,
        timeout_s=timeout_s,
        label="run",
        memory_limit_bytes=memory_limit_bytes,
        output_max_bytes=output_max_bytes,
    )


def cpp_driver_name(c_driver: str) -> Optional[str]:
    """Map a C driver file name to its C++ sibling (P1-8).

    ``gcc`` -> ``g++``, ``gcc-13`` -> ``g++-13``, ``x86_64-w64-mingw32-gcc.exe`` ->
    ``x86_64-w64-mingw32-g++.exe``, ``clang`` -> ``clang++``, ``cc`` -> ``c++``.
    Returns ``None`` for names that are already C++ drivers or are unknown.
    """
    name = Path(c_driver).name
    stem, dot, ext = name.partition(".") if name.lower().endswith(".exe") else (name, "", "")
    low = stem.lower()
    suffix = f"{dot}{ext}"
    if low.endswith("++") or "g++" in low or "clang++" in low:
        return None
    m = re.match(r"^(?P<pre>(?:.*-)?)(?P<drv>gcc|clang|cc)(?P<post>(?:-\d+(?:\.\d+)*)?)$", stem, re.IGNORECASE)
    if not m:
        return None
    drv = m.group("drv").lower()
    cpp = {"gcc": "g++", "clang": "clang++", "cc": "c++"}[drv]
    return f"{m.group('pre')}{cpp}{m.group('post')}{suffix}"


def derive_cpp_compiler(
    compiler: CompilerInfo,
    *,
    exists: Optional[Callable[[str], bool]] = None,
    which: Optional[Callable[[str], Optional[str]]] = None,
) -> CompilerInfo:
    """Derive a C++ driver (g++ / clang++ / cl) from a detected C CompilerInfo.

    Looks next to the C driver first, then on PATH (``which``). If neither exists, the
    C driver is kept and the note says so: gcc/clang can still compile C++ but usually
    fail to link the C++ standard library.
    """
    kind = compiler.kind.lower()
    if kind == "msvc":
        return compiler
    exists = exists or (lambda p: Path(p).exists())
    p = Path(compiler.path)
    driver = cpp_driver_name(p.name)
    chosen = compiler.path
    note = compiler.note
    if driver is not None:
        sibling = str(p.with_name(driver))
        if exists(sibling):
            chosen = sibling
        else:
            found = which(driver) if which is not None else None
            if found:
                chosen = found
            else:
                note = f"C++ driver '{driver}' not found; using {p.name}."
    return CompilerInfo(
        kind=compiler.kind,
        path=chosen,
        version=compiler.version,
        available=compiler.available,
        env_overrides=dict(compiler.env_overrides),
        note=note,
    )


def default_cpp_flags(
    kind: str,
    *,
    benchmark: bool = False,
) -> Tuple[str, ...]:
    """Return compiler-specific C++17 default flags."""
    normalized = kind.lower()
    if normalized in ("gcc", "clang"):
        if benchmark:
            return ("-std=c++17", "-Wall", "-Wextra", "-O2")
        return ("-std=c++17", "-Wall", "-Wextra", "-g", "-O0")
    if normalized == "msvc":
        if benchmark:
            return ("/nologo", "/EHsc", "/std:c++17", "/W4", "/O2")
        return ("/nologo", "/EHsc", "/std:c++17", "/W4", "/Zi", "/Od")
    raise ValidationError(
        "UNSUPPORTED_COMPILER",
        f"The compiler type '{kind}' is not supported.",
        recovery_action="choose_another_compiler",
    )


def build_cpp_compile_plan(
    compiler: CompilerInfo,
    source: Path,
    out_exe: Path,
    *,
    cwd: Path,
    flags: Optional[Sequence[str]] = None,
    extra_flags: str = "",
    benchmark: bool = False,
    timeout_s: float = 60.0,
    unbuffered_stdout: bool = False,
) -> RunPlan:
    """Build a C++17 compiler invocation plan."""
    base = tuple(flags) if flags is not None else default_cpp_flags(compiler.kind, benchmark=benchmark)
    return build_c_compile_plan(
        compiler,
        source,
        out_exe,
        cwd=cwd,
        flags=base,
        extra_flags=extra_flags,
        benchmark=benchmark,
        timeout_s=timeout_s,
        unbuffered_stdout=unbuffered_stdout,
    )


# ---------------------------------------------------------------- R3-3 Java & R3-4 JavaScript

@dataclass(frozen=True)
class JdkInfo:
    """Describes a detected Java Development Kit (javac + java)."""

    javac_path: str
    java_path: str
    version: str
    major: int = 0
    available: bool = False
    note: str = ""


@dataclass(frozen=True)
class NodeInfo:
    """Describes a detected Node.js runtime."""

    path: str
    version: str
    major: int = 0
    available: bool = False
    note: str = ""


_JAVA_PACKAGE_RE = re.compile(r"^\s*package\s+([A-Za-z_][\w.]*)\s*;", re.MULTILINE)
_JAVA_CLASS_RE = re.compile(r"\b(?:public\s+)?class\s+([A-Za-z_]\w*)\b")
_JAVA_MAIN_RE = re.compile(r"\bpublic\s+static\s+void\s+main\s*\(")


_JAVA_COMMENT_OR_STRING_RE = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"', re.S)


def _java_code(source: Path) -> str:
    """Source text without comments and strings, so "this class shows..." is not a class."""
    try:
        text = Path(source).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return _JAVA_COMMENT_OR_STRING_RE.sub(" ", text)


def java_source_root(source: Path) -> Path:
    """The folder that holds the file's package folders (its own folder without a package)."""
    path = Path(source)
    m = _JAVA_PACKAGE_RE.search(_java_code(path))
    folder = path.parent
    parts = m.group(1).split(".") if m else []
    if parts and [p.lower() for p in folder.parts[-len(parts):]] == [p.lower() for p in parts]:
        for _ in parts:
            folder = folder.parent
    return folder


def detect_java_main_class(source: Path) -> str:
    """Return the fully qualified Java main class name (falling back to file stem)."""
    path = Path(source)
    text = _java_code(path)
    pkg_m = _JAVA_PACKAGE_RE.search(text)
    pkg = pkg_m.group(1) if pkg_m else ""
    cls_name = path.stem
    if _JAVA_MAIN_RE.search(text):
        cls_m = re.search(r"\bpublic\s+(?:(?:final|abstract|strictfp)\s+)*class\s+([A-Za-z_]\w*)\b", text) or _JAVA_CLASS_RE.search(text)
        if cls_m:
            cls_name = cls_m.group(1)
    return f"{pkg}.{cls_name}" if pkg else cls_name


# Without these a Windows JVM writes the console's old code page and accents arrive broken.
_JAVA_UTF8 = ("-Dstdout.encoding=UTF-8", "-Dstderr.encoding=UTF-8", "-Dstdin.encoding=UTF-8", "-Dfile.encoding=UTF-8")
_JAVAC_UTF8 = ("-J-Dstdout.encoding=UTF-8", "-J-Dstderr.encoding=UTF-8")


def _java_heap(memory_limit_bytes: Optional[int]) -> tuple[str, ...]:
    """Keep the heap under the sandbox limit: the program then gets a readable OutOfMemoryError
    instead of the whole JVM being killed."""
    return (f"-Xmx{max(16, memory_limit_bytes * 5 // 8 // (1024 * 1024))}m",) if memory_limit_bytes else ()


def build_java_compile_plan(
    jdk: JdkInfo,
    sources: Sequence[Path],
    out_dir: Path,
    *,
    cwd: Path,
    source_root: Optional[Path] = None,
    timeout_s: float = 60.0,
    memory_limit_bytes: Optional[int] = 1024 * 1024 * 1024,
    output_max_bytes: Optional[int] = 10 * 1024 * 1024,
) -> RunPlan:
    """Build a ``javac -d <out_dir> <sources...>`` compilation plan."""
    _validate_timeout(timeout_s)
    if not sources:
        raise ValidationError("NO_JAVA_SOURCES", "No Java source files specified.")
    # -sourcepath lets javac find the other files of the program by itself.
    lookup = ("-sourcepath", str(source_root)) if source_root is not None else ()
    args = ("-d", str(out_dir), "-encoding", "UTF-8", *_JAVAC_UTF8, *lookup, *(str(s) for s in sources))
    return RunPlan(
        executable=jdk.javac_path,
        args=args,
        cwd=str(cwd),
        env_overrides={},
        stdin_policy=InputPolicy.NONE,
        timeout_s=timeout_s,
        label="javac",
        memory_limit_bytes=memory_limit_bytes,
        output_max_bytes=output_max_bytes,
    )


def build_java_run_plan(
    jdk: JdkInfo,
    classpath: Path,
    main_class: str,
    *,
    cwd: Path,
    args: Sequence[str] = (),
    env: Optional[Mapping[str, str]] = None,
    stdin_policy: InputPolicy = InputPolicy.INTERACTIVE,
    timeout_s: float = 30.0,
    memory_limit_bytes: Optional[int] = 512 * 1024 * 1024,
    output_max_bytes: Optional[int] = 10 * 1024 * 1024,
) -> RunPlan:
    """Build a ``java -cp <classpath> <main_class>`` execution plan inside B9 limits."""
    _validate_timeout(timeout_s)
    return RunPlan(
        executable=jdk.java_path,
        args=(*_JAVA_UTF8, *_java_heap(memory_limit_bytes), "-cp", str(classpath), main_class, *args),
        cwd=str(cwd),
        env_overrides=dict(env or {}),
        stdin_policy=stdin_policy,
        timeout_s=timeout_s,
        label="java",
        memory_limit_bytes=memory_limit_bytes,
        output_max_bytes=output_max_bytes,
    )


def build_java_quick_run_plan(
    jdk: JdkInfo,
    source: Path,
    *,
    cwd: Path,
    stdin_policy: InputPolicy = InputPolicy.INTERACTIVE,
    timeout_s: float = 30.0,
    memory_limit_bytes: Optional[int] = 512 * 1024 * 1024,
    output_max_bytes: Optional[int] = 10 * 1024 * 1024,
) -> RunPlan:
    """Single-file JEP 330 quick-run plan (``java Main.java``, JDK 11+)."""
    _validate_timeout(timeout_s)
    return RunPlan(
        executable=jdk.java_path,
        args=(str(source),),
        cwd=str(cwd),
        env_overrides={},
        stdin_policy=stdin_policy,
        timeout_s=timeout_s,
        label="java",
        memory_limit_bytes=memory_limit_bytes,
        output_max_bytes=output_max_bytes,
    )


def build_node_run_plan(
    node: NodeInfo,
    source: Path,
    *,
    cwd: Path,
    args: Sequence[str] = (),
    env: Optional[Mapping[str, str]] = None,
    stdin_policy: InputPolicy = InputPolicy.INTERACTIVE,
    timeout_s: float = 30.0,
    memory_limit_bytes: Optional[int] = 512 * 1024 * 1024,
    output_max_bytes: Optional[int] = 10 * 1024 * 1024,
) -> RunPlan:
    """Build a ``node <source>`` execution plan inside B9 sandbox limits."""
    _validate_timeout(timeout_s)
    return RunPlan(
        executable=node.path,
        args=(str(source), *args),
        cwd=str(cwd),
        env_overrides=dict(env or {}),
        stdin_policy=stdin_policy,
        timeout_s=timeout_s,
        label="node",
        memory_limit_bytes=memory_limit_bytes,
        output_max_bytes=output_max_bytes,
    )
