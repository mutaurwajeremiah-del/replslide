from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

from application.benchmark_service import ImplementationSpec, PreparedImpl, RunOutcome
from contracts.errors import MissingDependencyError, ProcessExecutionError
from core.pathsafe import resolve_inside
from infrastructure.execution.run_plan import (
    CompilerInfo,
    InterpreterInfo,
    build_c_compile_plan,
    build_cpp_compile_plan,
    build_output_path,
    default_c_flags,
    default_cpp_flags,
    derive_cpp_compiler,
)


ProcessResult = tuple[int, bytes, bool]
RunProcess = Callable[
    [list[str], bytes, float, str, Optional[Mapping[str, str]]], ProcessResult
]


def _as_bytes(value: object) -> bytes:
    if value is None:
        return b""
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        return value.encode("utf-8", errors="replace")
    return bytes(value)  # type: ignore[arg-type]


class SubprocessImplementationRunner:
    """Build C programs once and time only their argument-vector executions."""

    def __init__(
        self,
        *,
        project_root: Path,
        compiler: Callable[[], Optional[CompilerInfo]],
        interpreter: Callable[[], Optional[InterpreterInfo]],
        perf_counter_ns: Optional[Callable[[], int]] = None,
        run_process: Optional[RunProcess] = None,
    ) -> None:
        self._project_root = project_root.resolve()
        self._compiler = compiler
        self._interpreter = interpreter
        self._perf_counter_ns = perf_counter_ns or time.perf_counter_ns
        self._custom_run_process = run_process
        self._run_process = run_process or self._default_run_process

    @staticmethod
    def _run_subprocess(
        argv: list[str],
        input_bytes: bytes,
        timeout_s: float,
        cwd: str,
        env: Optional[Mapping[str, str]],
        *,
        include_stderr: bool,
    ) -> ProcessResult:
        options: dict[str, object] = {
            "input": input_bytes,
            "capture_output": True,
            "timeout": timeout_s,
            "cwd": cwd,
            "env": dict(env) if env is not None else None,
            "shell": False,
        }
        if os.name == "nt":
            options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            completed = subprocess.run(argv, **options)  # type: ignore[arg-type]
            output = _as_bytes(completed.stdout)
            if include_stderr:
                output += _as_bytes(completed.stderr)
            return int(completed.returncode), output, False
        except subprocess.TimeoutExpired as exc:
            output = _as_bytes(exc.stdout)
            if include_stderr:
                output += _as_bytes(exc.stderr)
            return -1, output, True
        except OSError as exc:
            return 127, str(exc).encode("utf-8", errors="replace"), False

    @staticmethod
    def _default_run_process(
        argv: list[str],
        input_bytes: bytes,
        timeout_s: float,
        cwd: str,
        env: Optional[Mapping[str, str]],
    ) -> ProcessResult:
        return SubprocessImplementationRunner._run_subprocess(
            argv,
            input_bytes,
            timeout_s,
            cwd,
            env,
            include_stderr=False,
        )

    def _invoke(
        self,
        argv: list[str],
        input_bytes: bytes,
        timeout_s: float,
        cwd: str,
        env: Optional[Mapping[str, str]],
        *,
        include_stderr: bool = False,
    ) -> ProcessResult:
        if self._custom_run_process is not None:
            return self._custom_run_process(argv, input_bytes, timeout_s, cwd, env)
        return self._run_subprocess(
            argv,
            input_bytes,
            timeout_s,
            cwd,
            env,
            include_stderr=include_stderr,
        )

    def _source_path(self, implementation: ImplementationSpec) -> Path:
        return resolve_inside(self._project_root, implementation.path)

    def prepare(self, impl: ImplementationSpec) -> PreparedImpl:
        """Compile C with optimized benchmark flags or prepare a Python script."""
        language = impl.language.casefold()
        source = self._source_path(impl)
        if language in ("c", "c++", "cpp"):
            is_cpp = language != "c"
            compiler = self._compiler()
            if compiler is None or not compiler.available or not compiler.path:
                raise MissingDependencyError(
                    "NO_C_COMPILER",
                    "No C compiler is available for this benchmark.",
                    recovery_action="choose_another_compiler",
                )
            if is_cpp:
                compiler = derive_cpp_compiler(compiler, which=shutil.which)
            # sort.c and sort.cpp must not share .build/sort.exe: name the output per source type.
            tag = source.suffix.lstrip(".").lower() or "bin"
            executable = build_output_path(
                self._project_root, source,
                exe_suffix=f".{tag}.bench.exe" if os.name == "nt" else f".{tag}.bench",
            )
            plan = (build_cpp_compile_plan if is_cpp else build_c_compile_plan)(
                compiler,
                source,
                executable,
                cwd=self._project_root,
                benchmark=True,
            )
            environment: Optional[Mapping[str, str]] = None
            if plan.env_overrides:
                merged = os.environ.copy()
                merged.update(plan.env_overrides)
                environment = merged
            returncode, output, timed_out = self._invoke(
                plan.argv,
                b"",
                plan.timeout_s,
                plan.cwd,
                environment,
                include_stderr=True,
            )
            if timed_out or returncode != 0:
                first_line = next(
                    (line.strip() for line in output.decode("utf-8", errors="replace").splitlines() if line.strip()),
                    "The compiler did not produce an error message.",
                )
                raise ProcessExecutionError(
                    "BUILD_FAILED",
                    f"Build failed: {first_line}",
                    recovery_action="review_build_errors",
                    detail=output.decode("utf-8", errors="replace"),
                )
            flags = " ".join(
                (default_cpp_flags if is_cpp else default_c_flags)(compiler.kind, benchmark=True)
            )
            return PreparedImpl(
                impl=impl,
                toolchain=compiler.kind,
                version=compiler.version,
                flags=flags,
                handle=str(executable),
            )

        if language == "python":
            interpreter = self._interpreter()
            if interpreter is None or not interpreter.available or not interpreter.path:
                raise MissingDependencyError(
                    "NO_PYTHON_INTERPRETER",
                    "A Python interpreter is not available for this benchmark.",
                    recovery_action="choose_another_interpreter",
                )
            return PreparedImpl(
                impl=impl,
                toolchain="Python",
                version=interpreter.version,
                flags="python -u",
                handle=(interpreter.path, str(source)),
            )

        raise ProcessExecutionError(
            "UNSUPPORTED_LANGUAGE",
            f"The language '{impl.language}' cannot be benchmarked.",
            recovery_action="choose_another_implementation",
        )

    def run_once(
        self,
        prepared: PreparedImpl,
        input_bytes: bytes,
        *,
        timeout_s: float,
    ) -> RunOutcome:
        """Time only the process call; argument preparation is outside the interval."""
        if isinstance(prepared.handle, tuple) and len(prepared.handle) == 2:
            interpreter, script = prepared.handle
            argv = [str(interpreter), "-u", str(script)]
        elif isinstance(prepared.handle, (str, Path)):
            argv = [str(prepared.handle)]
        else:
            raise ProcessExecutionError(
                "BAD_BENCHMARK_HANDLE",
                "The prepared implementation cannot be started.",
            )
        t0 = self._perf_counter_ns()
        returncode, stdout, timed_out = self._run_process(
            argv,
            input_bytes,
            timeout_s,
            str(self._project_root),
            None,
        )
        t1 = self._perf_counter_ns()
        return RunOutcome(
            exit_status=returncode,
            stdout=stdout,
            elapsed_ns=t1 - t0,
            timed_out=timed_out,
        )
