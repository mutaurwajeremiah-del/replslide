from __future__ import annotations

from pathlib import Path

import pytest

from contracts.view_states import EnvItem
from infrastructure.execution.run_plan import CompilerInfo, InterpreterInfo
from infrastructure.execution.toolchain import (
    ProbeResult,
    ToolchainDetector,
    is_store_alias,
    parse_py_launcher_list,
    parse_set_output,
    validate_vcvars_path,
)

def test_parse_py_launcher_list() -> None:
    """Windows launcher output produces version and path pairs."""
    output = (
        "Installed Pythons found by py Launcher for Windows\n"
        " -V:3.12 * C:\\Python312\\python.exe\n"
        " -V:3.11 C:\\Python311\\python.exe\n"
    )

    assert parse_py_launcher_list(output) == [
        ("3.12", "C:\\Python312\\python.exe"),
        ("3.11", "C:\\Python311\\python.exe"),
    ]

def test_store_alias_identification() -> None:
    """Windows Store aliases are identified without executing them."""
    assert is_store_alias(
        r"C:\Users\Test\AppData\Local\Microsoft\WindowsApps\python.exe"
    )
    assert not is_store_alias(r"C:\Python312\python.exe")

def test_store_alias_accepted_when_version_verified() -> None:
    """A Store alias is accepted when it returns a valid Python version."""
    alias = (
        r"C:\Users\Test\AppData\Local\Microsoft\WindowsApps\python.exe"
    )

    def probe(argv, timeout, env, cwd):
        return ProbeResult(True, 0, "Python 3.12.1\n", "")

    detector = ToolchainDetector(
        probe,
        which=lambda name: alias if name == "python" else None,
        is_windows=False,
    )

    results = detector.detect_python()

    assert len(results) == 1
    assert results[0].version == "3.12.1"

def test_store_alias_skipped_when_version_invalid() -> None:
    """A Store alias that does not report a Python version is skipped."""
    alias = (
        r"C:\Users\Test\AppData\Local\Microsoft\WindowsApps\python.exe"
    )

    def probe(argv, timeout, env, cwd):
        return ProbeResult(False, 1, "", "Application not found")

    detector = ToolchainDetector(
        probe,
        which=lambda name: alias if name == "python" else None,
        is_windows=False,
    )

    assert detector.detect_python() == []

def test_venv_candidate_preferred(tmp_path: Path) -> None:
    """A verified project virtual environment is considered first."""
    venv = tmp_path / ".venv" / "bin" / "python"
    venv.parent.mkdir(parents=True)
    venv.touch()

    calls: list[list[str]] = []

    def probe(argv, timeout, env, cwd):
        calls.append(list(argv))
        return ProbeResult(True, 0, "Python 3.12.3", "")

    detector = ToolchainDetector(
        probe,
        exists=lambda path: path == str(venv),
        which=lambda name: "/usr/bin/python",
        is_windows=False,
    )

    results = detector.detect_python(project_root=tmp_path)

    assert results[0].path == str(venv)
    assert calls[0] == [str(venv), "--version"]

def test_parse_set_output_preserves_equals() -> None:
    """Environment values can contain additional equals signs."""
    result = parse_set_output(
        "PATH=C:\\Windows\\System32\n"
        "CUSTOM=a=b=c\n"
        "=C:=C:\\Windows\n"
    )

    assert result["PATH"] == "C:\\Windows\\System32"
    assert result["CUSTOM"] == "a=b=c"
    assert result[""] == "C:=C:\\Windows"

@pytest.mark.parametrize(
    "path",
    [
        r"C:\Visual Studio\VC\vcvarsall.bat&echo",
        r"C:\Visual Studio\VC\vcvarsall.bat|echo",
        r"C:\Visual Studio\VC\vcvarsall.bat^",
        r"C:\Visual Studio\VC\vcvarsall.bat%",
        r'C:\Visual Studio\VC\vcvarsall".bat',
        "C:\\Visual Studio\\vcvarsall.bat\n",
        "C:\\Visual Studio\\vcvarsall.txt",
    ],
)
def test_validate_vcvars_rejects_unsafe_paths(path: str) -> None:
    """Unsafe command characters and invalid extensions are rejected."""
    from contracts.errors import ValidationError

    with pytest.raises(ValidationError) as error:
        validate_vcvars_path(path)

    assert error.value.info.code == "UNSAFE_PATH"

def test_validate_vcvars_accepts_safe_path() -> None:
    """A normal Visual Studio batch-file path is accepted."""
    path = r"C:\VS\VC\Auxiliary\Build\vcvarsall.bat"
    assert validate_vcvars_path(path) == path

def test_gcc_detection_with_fake_probe() -> None:
    """GCC is available only after successful test compilation."""
    def probe(argv, timeout, env, cwd):
        if argv[-1] == "--version":
            return ProbeResult(True, 0, "gcc (GCC) 13.2.0", "")

        return ProbeResult(True, 0, "", "")

    detector = ToolchainDetector(
        probe,
        which=lambda name: "/usr/bin/gcc" if name == "gcc" else None,
        is_windows=False,
    )

    results = detector.detect_c_compilers()

    assert len(results) == 1
    assert results[0].kind == "gcc"
    assert results[0].version == "gcc (GCC) 13.2.0"
    assert results[0].available is True

def test_failed_test_compile_keeps_compiler_unavailable() -> None:
    """A compiler that reports its version but cannot compile is unavailable."""
    def probe(argv, timeout, env, cwd):
        if argv[-1] == "--version":
            return ProbeResult(True, 0, "gcc 13.2", "")

        return ProbeResult(False, 1, "", "fatal error: test compilation failed")

    detector = ToolchainDetector(
        probe,
        which=lambda name: "/usr/bin/gcc" if name == "gcc" else None,
        is_windows=False,
    )

    results = detector.detect_c_compilers()

    assert len(results) == 1
    assert results[0].available is False
    assert "test compilation failed" in results[0].note

def test_pick_python_preferred() -> None:
    """An explicitly preferred verified interpreter takes precedence."""
    infos = [
        InterpreterInfo("/usr/bin/python", "3.11.0", "where"),
        InterpreterInfo("/opt/python", "3.12.0", "configured"),
    ]

    detector = ToolchainDetector(is_windows=False)

    assert detector.pick_python(
        infos,
        preferred="/opt/python",
    ) == infos[1]

def test_pick_compiler_preferred() -> None:
    """Compiler selection ignores compilers that failed test compilation."""
    infos = [
        CompilerInfo("gcc", "/usr/bin/gcc", "13", True),
        CompilerInfo("clang", "/usr/bin/clang", "17", False),
    ]

    detector = ToolchainDetector(is_windows=False)

    assert detector.pick_compiler(
        infos,
        preferred="/usr/bin/clang",
    ) == infos[0]

def test_environment_view_mapping() -> None:
    """Detected tools map correctly into the environment view state."""
    detector = ToolchainDetector(is_windows=False)

    interpreters = [
        InterpreterInfo("/usr/bin/python", "3.12.3", "where")
    ]
    compilers = [
        CompilerInfo("gcc", "/usr/bin/gcc", "13.2", True)
    ]

    powerpoint = EnvItem(found=True, version="16")
    libreoffice = EnvItem(found=True, version="24")

    state = detector.environment_view(
        interpreters,
        compilers,
        powerpoint=powerpoint,
        libreoffice=libreoffice,
        qtpdf_available=True,
    )

    assert state.python.found is True
    assert state.python.version == "3.12.3"
    assert state.c_compiler.found is True
    assert state.c_compiler.name == "gcc"
    assert state.powerpoint == powerpoint
    assert state.libreoffice == libreoffice
    assert state.qtpdf_available is True


def test_parse_set_output_preserves_drive_current_directory() -> None:
    """cmd.exe drive-current-directory pseudo-variables retain their empty key."""
    result = parse_set_output("=C:=C:\\Windows\nPATH=C:\\Windows\\System32")

    assert result[""] == "C:=C:\\Windows"
    assert result["PATH"] == "C:\\Windows\\System32"
