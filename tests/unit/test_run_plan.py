from __future__ import annotations

import os
from pathlib import Path

import pytest

from contracts.enums import InputPolicy
from contracts.errors import ValidationError
from infrastructure.execution.run_plan import (
    CompilerInfo,
    InterpreterInfo,
    RunPlan,
    build_c_compile_plan,
    build_c_run_plan,
    build_output_path,
    build_python_plan,
    command_preview,
    default_c_flags,
    split_extra_flags,
)

def test_python_plan_argv_and_environment(tmp_path: Path) -> None:
    """Python plans use explicit interpreter paths and UTF-8 settings."""
    source = tmp_path / "main.py"
    source.write_text("print('hello')", encoding="utf-8")

    plan = build_python_plan(
        InterpreterInfo("python-test", "3.12.3", "configured"),
        source,
        cwd=tmp_path,
        args=["one", "two"],
        env={"CUSTOM": "yes"},
    )

    assert plan.argv == [
        "python-test", "-u", str(source), "one", "two"
    ]
    assert plan.env_overrides == {
        "PYTHONUNBUFFERED": "1",
        "PYTHONUTF8": "1",
        "CUSTOM": "yes",
    }
    assert plan.stdin_policy == InputPolicy.INTERACTIVE

def test_caller_environment_overrides_defaults(tmp_path: Path) -> None:
    """Caller-provided Python environment values take precedence."""
    plan = build_python_plan(
        InterpreterInfo("python", "3.12.3", "configured"),
        tmp_path / "main.py",
        cwd=tmp_path,
        env={"PYTHONUTF8": "0"},
    )

    assert plan.env_overrides["PYTHONUTF8"] == "0"

def test_gcc_compile_plan(tmp_path: Path) -> None:
    """GCC plans use argument vectors and compiler defaults."""
    source = tmp_path / "main.c"
    output = tmp_path / ".build" / "main"

    compiler = CompilerInfo("gcc", "gcc", "13.2", True)

    plan = build_c_compile_plan(
        compiler,
        source,
        output,
        cwd=tmp_path,
    )

    assert plan.argv == [
        "gcc",
        "-std=c17",
        "-Wall",
        "-Wextra",
        "-g",
        "-O0",
        str(source),
        "-o",
        str(output),
    ]
    assert plan.label == "compile"

def test_msvc_compile_plan(tmp_path: Path) -> None:
    """MSVC plans use MSVC-specific output arguments."""
    source = tmp_path / "main.c"
    output = tmp_path / ".build" / "main.exe"

    plan = build_c_compile_plan(
        CompilerInfo("msvc", "cl.exe", "19.0"),
        source,
        output,
        cwd=tmp_path,
        extra_flags="/D DEBUG",
    )

    assert plan.argv == [
        "cl.exe",
        "/nologo",
        "/W4",
        "/Zi",
        "/Od",
        "/D",
        "DEBUG",
        str(source),
        f"/Fe:{output}",
        f"/Fo:{output.parent}{os.sep}",
    ]

def test_windows_flag_splitting() -> None:
    """Windows flag splitting preserves quoted paths."""
    assert split_extra_flags(
        '/I "C:\\Program Files\\SDK\\include" /D TEST',
        windows=True,
    ) == [
        "/I",
        "C:\\Program Files\\SDK\\include",
        "/D",
        "TEST",
    ]

def test_posix_flag_splitting() -> None:
    """POSIX flag splitting preserves grouped arguments."""
    assert split_extra_flags(
        '-I "/opt/my sdk/include" -DTEST',
        windows=False,
    ) == [
        "-I",
        "/opt/my sdk/include",
        "-DTEST",
    ]

def test_benchmark_flags() -> None:
    """Benchmark builds optimise without debug flags."""
    assert default_c_flags("gcc", benchmark=True) == (
        "-std=c17", "-Wall", "-Wextra", "-O2"
    )
    assert default_c_flags("msvc", benchmark=True) == (
        "/nologo", "/W4", "/O2"
    )
    assert "-g" not in default_c_flags("gcc", benchmark=True)
    assert "/Zi" not in default_c_flags("msvc", benchmark=True)

def test_output_path_rules(tmp_path: Path) -> None:
    """Build outputs remain under the project root."""
    source = tmp_path / "src" / "main.c"
    source.parent.mkdir()
    source.write_text("int main(void) { return 0; }")

    output = build_output_path(tmp_path, source, exe_suffix=".exe")

    assert output == tmp_path / ".build" / "main.exe"
    assert output != source

def test_output_path_rejects_external_source(tmp_path: Path) -> None:
    """Sources outside the project are rejected."""
    external = tmp_path.parent / "external.c"
    external.write_text("int main(void) { return 0; }")

    with pytest.raises(ValidationError) as error:
        build_output_path(tmp_path, external)

    assert error.value.info.code == "PATH_OUTSIDE_PROJECT"

def test_output_path_rejects_same_source(tmp_path: Path) -> None:
    """The output path can never overwrite the source."""
    source = tmp_path / "main.c"
    source.write_text("int main(void) { return 0; }")

    with pytest.raises(ValidationError) as error:
        build_output_path(tmp_path, source, exe_suffix=".c")

    assert error.value.info.code == "INVALID_BUILD_OUTPUT"

def test_preview_quoting() -> None:
    """Command previews quote arguments containing spaces and quotes."""
    plan = RunPlan(
        executable="C:\\Program Files\\Python\\python.exe",
        args=("-u", 'C:\\My Projects\\main.py', 'say "hello"'),
        cwd=".",
        env_overrides={},
        stdin_policy=InputPolicy.NONE,
        timeout_s=10,
    )

    preview = command_preview(plan)

    assert preview.startswith('"C:\\\\Program Files')
    assert '"C:\\\\My Projects' in preview
    assert '\\"hello\\"' in preview

def test_bad_extra_flags() -> None:
    """Unbalanced quotes produce a validation error."""
    with pytest.raises(ValidationError) as error:
        split_extra_flags('--include "unfinished', windows=False)

    assert error.value.info.code == "BAD_FLAGS"

def test_c_run_plan(tmp_path: Path) -> None:
    """Compiled programs receive their own run plan."""
    executable = tmp_path / "program"

    plan = build_c_run_plan(
        executable,
        cwd=tmp_path,
        args=["input.txt"],
        env={"MODE": "test"},
    )

    assert plan.argv == [str(executable), "input.txt"]
    assert plan.env_overrides == {"MODE": "test"}
    assert plan.label == "run"
