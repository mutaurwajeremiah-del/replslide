from __future__ import annotations

import dataclasses
import logging
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from application.benchmark_service import (
    ImplementationRunner,
    ImplementationSpec,
    PreparedImpl,
    RunOutcome,
)
from application.execution_service import ProcessHandle, ProcessHandlers, ProcessPort
from contracts.enums import ErrorClass, InputPolicy
from contracts.errors import ErrorInfo, MissingDependencyError, ProcessExecutionError
from contracts.view_states import ProblemItem
from infrastructure.execution.diagnostics_parsers import summarise_build_failure, to_problem_items
from infrastructure.execution.process_memory import peak_memory_bytes
from infrastructure.execution.job_object import (
    JobObject,
    job_objects_available,
    taskkill_tree_argv,
)
from infrastructure.execution.run_plan import (
    CompilerInfo,
    InterpreterInfo,
    RunPlan,
    build_c_compile_plan,
    build_c_run_plan,
    build_cpp_compile_plan,
    build_output_path,
    build_python_plan,
    command_preview,
    derive_cpp_compiler,
)

logger = logging.getLogger(__name__)

_CREATE_NO_WINDOW = 0x08000000
_CREATE_SUSPENDED = 0x00000004


def _resume_process(proc: "subprocess.Popen[bytes]") -> bool:
    """Resume every thread of a process created with CREATE_SUSPENDED (Windows only)."""
    handle = getattr(proc, "_handle", None)
    if handle is None:
        return False
    try:
        import ctypes

        ntdll = ctypes.WinDLL("ntdll")
        ntdll.NtResumeProcess.argtypes = [ctypes.c_void_p]
        ntdll.NtResumeProcess.restype = ctypes.c_long
        return ntdll.NtResumeProcess(ctypes.c_void_p(int(handle))) == 0
    except (OSError, AttributeError, ValueError) as exc:
        logger.warning("Could not resume suspended process: %s", exc)
        return False


def launch_contained(
    kwargs: dict[str, object],
    *,
    memory_limit_bytes: Optional[int] = None,
) -> "tuple[subprocess.Popen[bytes], Optional[JobObject]]":
    """Start a process whose whole tree is contained before any of its code runs.

    On Windows the process is created suspended, assigned to a kill-on-close Job
    Object (with optional memory limit), and only then resumed, so it cannot spawn
    children outside the job.
    """
    if os.name != "nt" or not job_objects_available():
        return subprocess.Popen(**kwargs), None  # type: ignore[call-overload]

    flags = int(kwargs.get("creationflags", 0) or 0)  # type: ignore[arg-type]
    kwargs = dict(kwargs)
    kwargs["creationflags"] = flags | _CREATE_SUSPENDED
    proc: subprocess.Popen[bytes] = subprocess.Popen(**kwargs)  # type: ignore[call-overload]
    job: Optional[JobObject] = None
    try:
        job = JobObject(kill_on_close=True, memory_limit_bytes=memory_limit_bytes)
        job.assign_pid(proc.pid)
    except Exception as exc:
        logger.warning(
            "Process %s could not join a Job Object; Stop will use taskkill /T instead: %s",
            proc.pid,
            exc,
        )
        if job is not None:
            try:
                job.close()
            except Exception as close_exc:
                logger.debug("JobObject close ignored: %s", close_exc)
            job = None
    if not _resume_process(proc):
        # A process that cannot be resumed must not linger suspended.
        try:
            proc.kill()
        except OSError:
            pass
        if job is not None:
            try:
                job.close()
            except Exception as exc:
                logger.debug("Job close after failed resume ignored: %s", exc)
        raise OSError("The program was created but could not be started.")
    return proc, job


class _SubprocessHandle:
    """ProcessHandle backed by subprocess.Popen + Windows JobObject / taskkill fallback."""

    def __init__(
        self,
        proc: "subprocess.Popen[bytes]",
        job: Optional[JobObject],
    ) -> None:
        self._proc = proc
        self._job = job
        self.peak_memory: Optional[int] = None  # filled in just before on_exit
        self._stdin_lock = threading.Lock()
        self._stdin_closed = proc.stdin is None

    @property
    def pid(self) -> Optional[int]:
        return self._proc.pid

    def write_stdin(self, data: bytes) -> None:
        with self._stdin_lock:
            if self._stdin_closed or self._proc.stdin is None:
                return
            try:
                self._proc.stdin.write(data)
                self._proc.stdin.flush()
            except OSError as exc:
                logger.debug("write_stdin failed: %s", exc)

    def close_stdin(self) -> None:
        with self._stdin_lock:
            if self._stdin_closed or self._proc.stdin is None:
                return
            self._stdin_closed = True
            try:
                self._proc.stdin.close()
            except OSError as exc:
                logger.debug("close_stdin failed: %s", exc)

    def terminate(self) -> None:
        try:
            if self._proc.poll() is None:
                self._proc.terminate()
        except OSError as exc:
            logger.debug("terminate failed: %s", exc)

    def close_job(self) -> None:
        """Close the Job Object immediately, killing the process and all descendants."""
        job = self._job
        if job is not None:
            try:
                job.close()
                return
            except ProcessExecutionError as exc:
                logger.warning("JobObject close_job failed, falling back to kill_tree: %s", exc)
        self.kill_tree()

    def kill_tree(self) -> None:
        if self._job is not None:
            try:
                self._job.terminate(1)
                self._job.close()
                return
            except ProcessExecutionError as exc:
                logger.warning("JobObject terminate failed, falling back to taskkill: %s", exc)
        pid = self._proc.pid
        if os.name == "nt" and pid and pid > 0:
            try:
                subprocess.run(
                    taskkill_tree_argv(pid),
                    capture_output=True,
                    timeout=5.0,
                    shell=False,
                    creationflags=_CREATE_NO_WINDOW,
                )
                return
            except Exception as exc:
                logger.debug("taskkill fallback failed: %s", exc)
        try:
            self._proc.kill()
        except OSError as exc:
            logger.debug("proc.kill failed: %s", exc)


class SubprocessProcessPort(ProcessPort):
    """Shell-free OS process launcher with Job Object tree control and optional thread dispatch."""

    def __init__(
        self,
        *,
        dispatch: Callable[[Callable[[], None]], None] = lambda fn: fn(),
    ) -> None:
        self._dispatch = dispatch

    def start(self, plan: RunPlan, handlers: ProcessHandlers) -> ProcessHandle:
        """Spawn plan.argv without a shell and stream stdout/stderr asynchronously."""
        env = os.environ.copy()
        env.update(plan.env_overrides)

        stdin_pipe = (
            subprocess.PIPE
            if plan.stdin_policy in (InputPolicy.INTERACTIVE, InputPolicy.FILE)
            else subprocess.DEVNULL
        )
        kwargs: dict[str, object] = {
            "args": plan.argv,
            "cwd": plan.cwd or None,
            "env": env,
            "stdin": stdin_pipe,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "shell": False,
        }
        if os.name == "nt":
            kwargs["creationflags"] = _CREATE_NO_WINDOW

        try:
            proc, job = launch_contained(kwargs, memory_limit_bytes=plan.memory_limit_bytes)
        except OSError as exc:
            err = ErrorInfo(
                error_class=ErrorClass.PROCESS_EXECUTION,
                code="LAUNCH_FAILED",
                safe_message=f"Could not start '{plan.executable}': {exc}",
                recovery_action="choose_another_interpreter",
                detail=repr(exc),
            )
            self._dispatch(lambda: handlers.on_error(err))
            raise ProcessExecutionError(
                err.code,
                err.safe_message,
                recovery_action=err.recovery_action,
                detail=err.detail,
                cause=exc,
            ) from exc

        handle = _SubprocessHandle(proc, job)
        self._dispatch(lambda pid=proc.pid: handlers.on_started(pid))
        output_cap = int(plan.output_max_bytes) if getattr(plan, "output_max_bytes", None) else 0
        output_lock = threading.Lock()
        output_state = {"bytes": 0, "capped": False}

        def _pump_stream(pipe, cb: Callable[[bytes], None]) -> None:
            if pipe is None:
                return
            lock = threading.Lock()
            cond = threading.Condition(lock)
            pending = bytearray()
            scheduled = False

            def _deliver() -> None:
                nonlocal scheduled
                with cond:
                    data = bytes(pending)
                    pending.clear()
                    scheduled = False
                    cond.notify_all()
                if data:
                    cb(data)

            try:
                while True:
                    chunk = pipe.read1(4096) if hasattr(pipe, "read1") else pipe.read(4096)
                    if not chunk:
                        break
                    if output_cap > 0:
                        with output_lock:
                            if output_state["capped"]:
                                continue
                            remaining = output_cap - output_state["bytes"]
                            if len(chunk) > remaining:
                                part = chunk[: max(0, remaining)]
                                chunk = part + b"\n[ReplSlide: output limit reached; further output truncated]\n"
                                output_state["bytes"] = output_cap
                                output_state["capped"] = True
                            else:
                                output_state["bytes"] += len(chunk)
                    with cond:
                        # Backpressure, never dropping: the run buffer behind cb feeds the
                        # Output tab and diagnostics. While the GUI thread is behind, stop
                        # reading so the child blocks on its full pipe. The bounded wait
                        # keeps a lost dispatch from hanging the reader.
                        waited = 0.0
                        while scheduled and len(pending) >= 262_144 and waited < 5.0:
                            cond.wait(timeout=0.05)
                            waited += 0.05
                        pending.extend(chunk)
                        need_dispatch = not scheduled
                        scheduled = True
                    if need_dispatch:
                        self._dispatch(_deliver)
            except Exception as exc:
                logger.debug("Stream reader stopped: %s", exc)
            finally:
                try:
                    pipe.close()
                except Exception as exc:
                    logger.debug("Pipe close ignored: %s", exc)

        t_out = threading.Thread(
            target=_pump_stream,
            args=(proc.stdout, handlers.on_stdout),
            name=f"pw-stdout-{proc.pid}",
            daemon=True,
        )
        t_err = threading.Thread(
            target=_pump_stream,
            args=(proc.stderr, handlers.on_stderr),
            name=f"pw-stderr-{proc.pid}",
            daemon=True,
        )
        t_out.start()
        t_err.start()

        def _waiter() -> None:
            rc = proc.wait()
            t_out.join(timeout=2.0)
            t_err.join(timeout=2.0)
            peak: Optional[int] = None
            if job is not None:
                try:
                    peak = job.peak_memory_bytes()
                except Exception as exc:
                    logger.debug("Job peak memory query ignored: %s", exc)
            own = peak_memory_bytes(proc)
            handle.peak_memory = max(v for v in (peak, own, 0) if v is not None) or None
            if job is not None:
                try:
                    job.close()
                except Exception as exc:
                    logger.debug("JobObject close after exit ignored: %s", exc)
            # Negative exit codes on POSIX or Windows NTSTATUS >= 0xC0000000 indicate crash
            unsigned = rc & 0xFFFFFFFF
            crashed = rc < 0 or (os.name == "nt" and unsigned >= 0xC0000000)
            self._dispatch(lambda code=int(rc), cr=crashed: handlers.on_exit(code, cr))

        threading.Thread(
            target=_waiter,
            name=f"pw-wait-{proc.pid}",
            daemon=True,
        ).start()
        return handle


BuildProcess = Callable[[list, str, dict, float], "tuple[int, str, str]"]


def _relativise_problem(root: Path, cwd: Path, item: ProblemItem) -> ProblemItem:
    """Compiler paths are absolute or cwd-relative; Problems wants project-relative paths."""
    if not item.file:
        return item
    candidate = Path(item.file)
    if not candidate.is_absolute():
        candidate = root / candidate if (root / candidate).is_file() else cwd / candidate
    try:
        rel = candidate.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return item
    return dataclasses.replace(item, file=rel.as_posix())


def _subprocess_build(argv: list, cwd: str, env: dict, timeout_s: float) -> "tuple[int, str, str]":
    """Run a compiler once (outside timed trials) and capture its text output."""
    kwargs: dict[str, object] = {
        "args": argv,
        "cwd": cwd,
        "env": env,
        "capture_output": True,
        "text": True,
        # Localised compilers (e.g. MSVC in another language) emit non-UTF-8 bytes.
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout_s,
        "shell": False,
    }
    if os.name == "nt":
        kwargs["creationflags"] = _CREATE_NO_WINDOW
    try:
        res = subprocess.run(**kwargs)  # type: ignore[call-overload]
    except subprocess.TimeoutExpired:
        return -1, "", "The compiler timed out."
    except OSError as exc:
        return 127, "", str(exc)
    return int(res.returncode), res.stdout or "", res.stderr or ""


class ProcessImplementationRunner(ImplementationRunner):
    """Real OS subprocess ImplementationRunner for BenchmarkService (C, C++, and Python)."""

    def __init__(
        self,
        *,
        project_root: Callable[[], Optional[Path]],
        interpreter: Callable[[], Optional[InterpreterInfo]],
        compiler: Callable[[], Optional[CompilerInfo]],
        extra_flags: Callable[[], str] = lambda: "",
        cancel: Callable[[], bool] = lambda: False,
        cpp_compiler: Optional[Callable[[CompilerInfo], CompilerInfo]] = None,
        build_process: Optional[BuildProcess] = None,
        on_build_problems: Optional[Callable[[str, list[ProblemItem]], None]] = None,
    ) -> None:
        self._project_root = project_root
        self._interpreter = interpreter
        self._compiler = compiler
        self._extra_flags = extra_flags
        self._cancel = cancel
        # P1-8: C++ driver resolution/verification, build execution and Problems hook are
        # injectable so the C/C++ benchmark path is testable without a compiler.
        self._cpp_compiler = cpp_compiler or derive_cpp_compiler
        self._build_process = build_process or _subprocess_build
        self._on_build_problems = on_build_problems

    def prepare(self, impl: ImplementationSpec) -> PreparedImpl:
        """Build C/C++ once with -O2 / /O2 outside timed trials, or validate Python interpreter."""
        root = self._project_root()
        if root is None:
            raise ProcessExecutionError("PROJECT_NOT_OPEN", "Open a project before benchmarking.")
        src = (root / impl.path).resolve()
        if not src.is_file():
            raise ProcessExecutionError("SOURCE_NOT_FOUND", f"Source file '{impl.path}' not found.")

        suffix = src.suffix.lower()
        if suffix == ".py":
            interp = self._interpreter()
            if interp is None or not interp.available:
                raise MissingDependencyError("NO_PYTHON", "No verified Python interpreter found.")
            plan = build_python_plan(
                interp,
                src,
                cwd=src.parent,
                stdin_policy=InputPolicy.FILE,
            )
            return PreparedImpl(
                impl=impl,
                toolchain="python",
                version=interp.version,
                flags="-u",
                handle=plan,
            )

        comp = self._compiler()
        if comp is None or not comp.available:
            raise MissingDependencyError("NO_C_COMPILER", "No verified C/C++ compiler found.")

        # Ids are project-relative paths (a/main.c, b/main.c, sort.cpp); flatten them into
        # a unique, filesystem-safe executable name so builds never overwrite each other.
        safe_id = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in impl.id)
        out_exe = build_output_path(
            root,
            src,
            exe_suffix=f".bench_{safe_id}.exe" if os.name == "nt" else f".bench_{safe_id}",
        )
        out_exe.parent.mkdir(parents=True, exist_ok=True)

        is_cpp = suffix in (".cpp", ".cc", ".cxx")
        if is_cpp:
            cpp_comp = self._cpp_compiler(comp)
            if not cpp_comp.available:
                raise MissingDependencyError(
                    "NO_CPP_COMPILER",
                    "No working C++17 compiler was found (install g++, clang++ or MSVC).",
                    detail=cpp_comp.note,
                )
            cplan = build_cpp_compile_plan(
                cpp_comp,
                src,
                out_exe,
                cwd=src.parent,
                extra_flags=self._extra_flags(),
                benchmark=True,
            )
            used_comp = cpp_comp
        else:
            cplan = build_c_compile_plan(
                comp,
                src,
                out_exe,
                cwd=src.parent,
                extra_flags=self._extra_flags(),
                benchmark=True,
            )
            used_comp = comp

        env = os.environ.copy()
        env.update(cplan.env_overrides)
        returncode, out_text, err_text = self._build_process(cplan.argv, cplan.cwd, env, cplan.timeout_s)
        if returncode != 0 or not out_exe.is_file():
            detail = (err_text or out_text or "").strip()
            headline, diags = summarise_build_failure(f"{out_text}\n{err_text}", used_comp.kind)
            if self._on_build_problems is not None:
                try:
                    items = [
                        _relativise_problem(root, src.parent, item)
                        for item in to_problem_items(diags, id_prefix=f"bench:{impl.id}")
                    ]
                    self._on_build_problems(impl.path, items)
                except Exception as exc:  # pragma: no cover - UI hook must never break a run
                    logger.debug("Benchmark build problems hook failed: %s", exc)
            lang = "C++" if is_cpp else "C"
            raise ProcessExecutionError(
                "BENCHMARK_BUILD_FAILED",
                f"{lang} build failed for '{impl.path}': {headline}",
                detail=detail,
            )
        if self._on_build_problems is not None:
            try:
                self._on_build_problems(impl.path, [])  # a clean build clears its old problems
            except Exception as exc:  # pragma: no cover - UI hook must never break a run
                logger.debug("Benchmark build problems hook failed: %s", exc)

        rplan = build_c_run_plan(
            out_exe,
            cwd=src.parent,
            env=used_comp.env_overrides,
            stdin_policy=InputPolicy.FILE,
        )
        flags_str = " ".join(arg for arg in cplan.args if arg.startswith(("-", "/")) and not arg.startswith(("-o", "/Fe:", "/Fo:")))
        return PreparedImpl(
            impl=impl,
            toolchain=used_comp.kind,
            version=used_comp.version,
            flags=flags_str or command_preview(cplan),
            handle=rplan,
        )

    def run_once(
        self,
        prepared: PreparedImpl,
        input_bytes: bytes,
        *,
        timeout_s: float,
    ) -> RunOutcome:
        """Execute prepared RunPlan once and measure wall-clock execution time in nanoseconds."""
        plan = prepared.handle
        if not isinstance(plan, RunPlan):
            raise ProcessExecutionError("BAD_PREPARED_HANDLE", "Prepared benchmark plan is invalid.")

        env = os.environ.copy()
        env.update(plan.env_overrides)
        kwargs: dict[str, object] = {
            "args": plan.argv,
            "cwd": plan.cwd,
            "env": env,
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "shell": False,
        }
        if os.name == "nt":
            kwargs["creationflags"] = _CREATE_NO_WINDOW

        # Same containment policy as normal runs: the tree joins a Job Object before
        # it executes, so timeout and Cancel stop every descendant.
        proc, job = launch_contained(kwargs)
        t0 = time.perf_counter_ns()
        deadline = time.monotonic() + max(0.0, float(timeout_s))
        pending_input: Optional[bytes] = input_bytes
        try:
            while True:
                remaining = deadline - time.monotonic()
                slice_s = max(0.0, min(0.1, remaining))
                try:
                    # communicate() may be retried after TimeoutExpired without losing
                    # output; input is only passed on the first call.
                    stdout, stderr = proc.communicate(input=pending_input, timeout=slice_s)
                    elapsed_ns = max(0, time.perf_counter_ns() - t0)
                    peak = job.peak_memory_bytes() if job is not None else None
                    return RunOutcome(
                        exit_status=int(proc.returncode or 0),
                        stdout=stdout or b"",
                        stderr=(stderr or b"")[:4096],
                        elapsed_ns=elapsed_ns,
                        timed_out=False,
                        peak_memory_bytes=peak or peak_memory_bytes(proc),
                    )
                except subprocess.TimeoutExpired:
                    pending_input = None
                    cancelled = bool(self._cancel())
                    if not cancelled and time.monotonic() < deadline:
                        continue
                    self._kill_tree(proc, job)
                    try:
                        proc.communicate(timeout=5.0)
                    except subprocess.TimeoutExpired:
                        logger.warning("Benchmark process %s did not exit after kill.", proc.pid)
                    elapsed_ns = max(0, time.perf_counter_ns() - t0)
                    return RunOutcome(
                        exit_status=-1,
                        stdout=b"",
                        elapsed_ns=elapsed_ns,
                        timed_out=not cancelled,
                    )
        finally:
            if job is not None:
                try:
                    job.close()
                except Exception as exc:
                    logger.debug("Benchmark JobObject close ignored: %s", exc)

    @staticmethod
    def _kill_tree(proc: "subprocess.Popen[bytes]", job: Optional[JobObject]) -> None:
        if job is not None:
            try:
                job.terminate(1)
                return
            except ProcessExecutionError as exc:
                logger.warning("Benchmark JobObject terminate failed: %s", exc)
        if os.name == "nt" and proc.pid:
            try:
                subprocess.run(
                    taskkill_tree_argv(proc.pid),
                    capture_output=True,
                    timeout=3.0,
                    shell=False,
                    creationflags=_CREATE_NO_WINDOW,
                )
            except Exception as exc:
                logger.debug("Benchmark taskkill ignored: %s", exc)
        try:
            proc.kill()
        except OSError as exc:
            logger.debug("Benchmark proc.kill ignored: %s", exc)
