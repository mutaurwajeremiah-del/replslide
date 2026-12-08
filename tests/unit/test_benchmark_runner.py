from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from application.benchmark_service import ImplementationSpec
from contracts.errors import MissingDependencyError, ProcessExecutionError
from infrastructure.analysis.benchmark_runner import SubprocessImplementationRunner
from infrastructure.execution.run_plan import CompilerInfo, InterpreterInfo


def compiler() -> CompilerInfo:
    return CompilerInfo("gcc", "gcc.exe", "13.2", available=True)


def interpreter() -> InterpreterInfo:
    return InterpreterInfo("python.exe", "3.13", "test", available=True)


def test_c_build_is_outside_timing_and_uses_argv_lists(tmp_path: Path) -> None:
    source = tmp_path / "src" / "a.c"
    source.parent.mkdir()
    source.write_text("int main(void) { return 0; }", encoding="utf-8")
    commands: list[list[str]] = []
    counter_values: Iterator[int] = iter((100, 160))

    def fake_process(argv: list[str], input_bytes: bytes, timeout_s: float, cwd: str, env: object) -> tuple[int, bytes, bool]:
        assert isinstance(argv, list)
        commands.append(argv)
        if "-o" in argv:
            return 0, b"", False
        # Per-source-type output (a.c and a.cpp must not share .build/a.exe).
        exe = "a.c.bench.exe" if os.name == "nt" else "a.c.bench"
        assert argv == [str(tmp_path / ".build" / exe)]
        assert input_bytes == b"input"
        return 0, b"answer\n", False

    runner = SubprocessImplementationRunner(
        project_root=tmp_path,
        compiler=compiler,
        interpreter=interpreter,
        perf_counter_ns=lambda: next(counter_values),
        run_process=fake_process,
    )
    prepared = runner.prepare(ImplementationSpec("a", "src/a.c", "c"))
    assert prepared.toolchain == "gcc"
    assert prepared.version == "13.2"
    assert "-O2" in prepared.flags
    assert commands[0][0] == "gcc.exe"
    assert "-O2" in commands[0]
    result = runner.run_once(prepared, b"input", timeout_s=4.0)
    assert result.elapsed_ns == 60
    assert result.stdout == b"answer\n"
    assert len(commands) == 2


def test_build_failure_reports_first_compiler_error_line(tmp_path: Path) -> None:
    source = tmp_path / "a.c"
    source.write_text("int main(void) { return 0; }", encoding="utf-8")
    def failed_build(argv: list[str], input_bytes: bytes, timeout_s: float, cwd: str, env: object) -> tuple[int, bytes, bool]:
        return 1, b"first compiler error\nsecond detail\n", False

    runner = SubprocessImplementationRunner(
        project_root=tmp_path,
        compiler=compiler,
        interpreter=interpreter,
        run_process=failed_build,
    )
    with pytest.raises(ProcessExecutionError) as exc_info:
        runner.prepare(ImplementationSpec("a", "a.c", "c"))
    assert exc_info.value.info.code == "BUILD_FAILED"
    assert "first compiler error" in exc_info.value.info.safe_message
    assert "second detail" in (exc_info.value.info.detail or "")


def test_python_argv_and_timeout_result(tmp_path: Path) -> None:
    calls: list[list[str]] = []
    counter_values: Iterator[int] = iter((1_000, 1_025))

    def timed_out(argv: list[str], input_bytes: bytes, timeout_s: float, cwd: str, env: object) -> tuple[int, bytes, bool]:
        calls.append(argv)
        return -1, b"partial", True

    runner = SubprocessImplementationRunner(
        project_root=tmp_path,
        compiler=compiler,
        interpreter=interpreter,
        perf_counter_ns=lambda: next(counter_values),
        run_process=timed_out,
    )
    prepared = runner.prepare(ImplementationSpec("script", "src/main.py", "python"))
    result = runner.run_once(prepared, b"data", timeout_s=0.25)
    assert calls == [["python.exe", "-u", str(tmp_path / "src" / "main.py")]]
    assert result.timed_out is True
    assert result.elapsed_ns == 25
    assert result.stdout == b"partial"


def test_missing_compiler_and_interpreter_are_clear_dependency_errors(tmp_path: Path) -> None:
    runner = SubprocessImplementationRunner(
        project_root=tmp_path,
        compiler=lambda: None,
        interpreter=lambda: None,
        run_process=lambda *args: (0, b"", False),
    )
    with pytest.raises(MissingDependencyError) as compiler_error:
        runner.prepare(ImplementationSpec("a", "a.c", "c"))
    assert compiler_error.value.info.code == "NO_C_COMPILER"
    with pytest.raises(MissingDependencyError) as interpreter_error:
        runner.prepare(ImplementationSpec("p", "p.py", "python"))
    assert interpreter_error.value.info.code == "NO_PYTHON_INTERPRETER"
