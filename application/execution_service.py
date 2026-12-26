from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Mapping, Optional, Protocol, Sequence, Tuple

from contracts.enums import InputPolicy, RunEnd, RunState, StreamTag
from contracts.errors import (
    AppError,
    ErrorInfo,
    MissingDependencyError,
    ProcessExecutionError,
    ValidationError,
)
from contracts.ports import Clock, Scheduler, StatePublisher
from domain.stdin_usage import reads_stdin
from contracts.view_states import (
    OutputLine,
    ProblemItem,
    RunSummary,
    RunViewState,
)
from infrastructure.execution.diagnostics_parsers import (
    count_errors,
    parse_output,
    summarise_build_failure,
    to_problem_items,
)
from infrastructure.execution.output_pipeline import (
    BatchThrottle,
    IdleHint,
    IncrementalDecoder,
    OutputRingBuffer,
    AnsiStripper,
)
from infrastructure.execution.run_plan import (
    CompilerInfo,
    InterpreterInfo,
    JdkInfo,
    NodeInfo,
    RunPlan,
    build_c_compile_plan,
    build_c_run_plan,
    build_cpp_compile_plan,
    build_java_compile_plan,
    build_java_run_plan,
    build_node_run_plan,
    build_output_path,
    build_python_plan,
    command_preview,
    derive_cpp_compiler,
    detect_java_main_class,
    java_source_root,
)
from infrastructure.execution.run_state import (
    RunStateMachine,
    TimeoutWatch,
    describe_summary,
)
from infrastructure.execution.toolchain import ToolchainDetector

logger = logging.getLogger(__name__)

C_SUFFIXES = (".c", ".cpp", ".cc", ".cxx")
JAVA_SUFFIXES = (".java",)
JS_SUFFIXES = (".js", ".mjs", ".cjs")
RUNNABLE_SUFFIXES = (".py", *C_SUFFIXES, *JAVA_SUFFIXES, *JS_SUFFIXES)
_MODE_PARSERS = {"python": "python", "java_run": "java", "node": "node"}  # run mode -> output parser


def program_reads_stdin(path: Optional[Path]) -> bool:
    """Lexical check of the source being run (best effort; unreadable files count as no)."""
    if path is None:
        return False
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return reads_stdin(text, Path(path).suffix)


@dataclass(frozen=True)
class ProcessHandlers:
    """Callbacks delivered by a process implementation."""

    on_started: Callable[[int], None]
    on_stdout: Callable[[bytes], None]
    on_stderr: Callable[[bytes], None]
    on_exit: Callable[[int, bool], None]
    on_error: Callable[[ErrorInfo], None]

class ProcessHandle(Protocol):
    """Control an individual running process."""

    @property
    def pid(self) -> Optional[int]:
        """Return the operating-system process ID."""
        ...

    def write_stdin(self, data: bytes) -> None:
        """Write bytes to standard input."""
        ...

    def close_stdin(self) -> None:
        """Close the standard input channel."""
        ...

    def terminate(self) -> None:
        """Request graceful process termination."""
        ...

    def kill_tree(self) -> None:
        """Forcefully terminate the process and its descendants."""
        ...

class ProcessPort(Protocol):
    """Abstract process-launching interface."""

    def start(
        self,
        plan: RunPlan,
        handlers: ProcessHandlers,
    ) -> ProcessHandle:
        """Start a process using the supplied execution plan."""
        ...

@dataclass(frozen=True)
class ExecutionSettings:
    """Immutable execution preferences."""

    timeout_s: float = 30.0
    grace_s: float = 3.0
    save_before_run: bool = True
    output_max_bytes: int = 5 * 1024 * 1024
    output_max_lines: int = 50_000
    memory_limit_bytes: int = 512 * 1024 * 1024
    encoding: str = "utf-8"
    extra_flags: str = ""
    args: Tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)

class ExecutionService:
    """Orchestrate compilation, execution, input, output and lifecycle events."""

    def __init__(
        self,
        *,
        port: ProcessPort,
        detector: ToolchainDetector,
        clock: Clock,
        scheduler: Scheduler,
        publisher: StatePublisher,
        project_root: Callable[[], Optional[Path]],
        settings: Callable[[], ExecutionSettings],
        interpreter: Callable[[], Optional[InterpreterInfo]],
        compiler: Callable[[], Optional[CompilerInfo]],
        jdk: Callable[[], Optional[JdkInfo]] = lambda: None,
        node: Callable[[], Optional[NodeInfo]] = lambda: None,
        before_run: Callable[[], None] = lambda: None,
        problems_sink: Callable[
            [str, Sequence[ProblemItem]], None
        ] = lambda source, items: None,
    ) -> None:
        self._port = port
        self._detector = detector
        self._clock = clock
        self._scheduler = scheduler
        self._publisher = publisher
        self._project_root = project_root
        self._settings = settings
        self._interpreter = interpreter
        self._compiler = compiler
        self._jdk_provider = jdk
        self._node_provider = node
        self._jdk: Optional[JdkInfo] = None  # the one this run was compiled with
        self._before_run = before_run
        self._problems_sink = problems_sink

        self._machine = RunStateMachine(clock)
        self._handle: Optional[ProcessHandle] = None
        self._active_plan: Optional[RunPlan] = None
        self._run_id = ""
        self._mode = ""
        self._source_path: Optional[Path] = None
        self._compiler_kind = ""
        self._input_policy = InputPolicy.NONE
        self._active_phase = ""
        self._run_started_mono: Optional[float] = None
        self._run_elapsed_s: Optional[float] = None
        self._peak_memory: Optional[int] = None

        self._buffer: Optional[OutputRingBuffer] = None
        self._throttle: Optional[BatchThrottle] = None
        self._idle = IdleHint(clock)
        self._decoders: dict[StreamTag, IncrementalDecoder] = {}
        self._strippers: dict[StreamTag, AnsiStripper] = {}
        self._last_published_seq = 0
        self._command_preview = ""

        self._timeout_watch: Optional[TimeoutWatch] = None
        self._timeout_handle = None
        self._grace_handle = None
        self._stop_requested = False
        self._timed_out = False
        self._timeout_while_waiting = False
        self._kill_requested = False
        self._idle_check_handle = None
        self._last_idle_hint: Optional[str] = None
        self._last_summary: Optional[RunSummary] = None
        self._pending_error: Optional[ErrorInfo] = None
        self._pending_lines: list[OutputLine] = []

    def _active(self) -> bool:
        """Check whether an execution lifecycle is active."""
        return self._machine.state in (
            RunState.COMPILING,
            RunState.RUNNING,
            RunState.STOPPING,
        )

    def _ensure_available(self) -> None:
        """Reject overlapping executions."""
        if self._active():
            raise ProcessExecutionError(
                "RUN_IN_FLIGHT",
                "Another program is already running or compiling.",
                recovery_action="stop_running_program",
            )

    def _prepare(
        self,
        path: Path,
        *,
        mode: str,
        input_policy: InputPolicy,
        toolchain_name: str = "",
    ) -> None:
        """Initialize buffers and metadata for a new execution."""
        self._ensure_available()

        if self._machine.state == RunState.FINISHED:
            self._machine.reset()

        settings = self._settings()
        self._run_id = uuid.uuid4().hex
        self._mode = mode
        self._source_path = path
        self._compiler_kind = toolchain_name
        self._input_policy = input_policy
        self._active_phase = ""
        self._handle = None
        self._active_plan = None

        self._buffer = OutputRingBuffer(
            max_bytes=settings.output_max_bytes,
            max_lines=settings.output_max_lines,
        )
        self._throttle = BatchThrottle(self._clock)
        self._idle = IdleHint(self._clock)
        self._decoders = {
            StreamTag.STDOUT: IncrementalDecoder(settings.encoding),
            StreamTag.STDERR: IncrementalDecoder(settings.encoding),
        }
        self._strippers = {StreamTag.STDOUT: AnsiStripper(), StreamTag.STDERR: AnsiStripper()}
        self._last_published_seq = 0
        self._command_preview = ""
        self._last_summary = None
        self._run_started_mono = None
        self._run_elapsed_s = None
        self._peak_memory = None
        self._pending_error = None
        self._pending_lines = []
        self._timeout_watch = None
        self._timeout_handle = None
        self._grace_handle = None
        self._stop_requested = False
        self._timed_out = False
        self._timeout_while_waiting = False
        self._kill_requested = False
        self._idle_check_handle = None
        self._last_idle_hint = None
        self._idle.reads_stdin = mode not in ("build", "java_build") and program_reads_stdin(path)

    def build(self, path: Path) -> None:
        """Compile a C, C++ or Java source file without executing it."""
        self._ensure_available()
        self._before_run()

        source = Path(path)
        suffix = source.suffix.lower()
        if suffix in JAVA_SUFFIXES:
            self._compile_java(source, mode="java_build", input_policy=InputPolicy.NONE)
            return
        if suffix not in C_SUFFIXES:
            raise ValidationError(
                "UNSUPPORTED_FILE",
                "Only C, C++ or Java source files can be built.",
                recovery_action="choose_another_file",
            )

        root = self._project_root()
        if root is None:
            raise ValidationError(
                "PROJECT_NOT_OPEN",
                "Open a project before building a source file.",
                recovery_action="open_project",
            )

        compiler = self._compiler()
        if compiler is None or not compiler.available:
            raise MissingDependencyError(
                "NO_C_COMPILER",
                "No C compiler found. Python still works. "
                "Choose a compiler in Settings > Run and build.",
                recovery_action="choose_another_compiler",
            )

        settings = self._settings()
        output = build_output_path(root, source)
        output.parent.mkdir(parents=True, exist_ok=True)
        is_cpp = suffix in (".cpp", ".cc", ".cxx")
        used_compiler = derive_cpp_compiler(compiler) if is_cpp else compiler

        self._prepare(
            source,
            mode="build",
            input_policy=InputPolicy.NONE,
            toolchain_name=used_compiler.kind,
        )

        if is_cpp:
            plan = build_cpp_compile_plan(
                used_compiler,
                source,
                output,
                cwd=source.parent,
                extra_flags=settings.extra_flags,
                benchmark=False,
                timeout_s=settings.timeout_s,
                unbuffered_stdout=True,
            )
        else:
            plan = build_c_compile_plan(
                used_compiler,
                source,
                output,
                cwd=source.parent,
                extra_flags=settings.extra_flags,
                benchmark=False,
                timeout_s=settings.timeout_s,
                unbuffered_stdout=True,
            )

        self._start_compile(plan, used_compiler)

    def run(
        self,
        path: Path,
        input_policy: InputPolicy = InputPolicy.INTERACTIVE,
    ) -> None:
        """Run Python or JavaScript directly, or compile and execute C, C++ or Java."""
        self._ensure_available()
        self._before_run()

        source = Path(path)
        suffix = source.suffix.lower()

        if suffix not in RUNNABLE_SUFFIXES:
            raise ValidationError(
                "UNSUPPORTED_FILE",
                "This file type cannot be executed.",
                recovery_action="choose_another_file",
            )

        if suffix in JAVA_SUFFIXES:
            self._compile_java(source, mode="java_run", input_policy=input_policy)
            return

        settings = self._settings()

        if suffix in JS_SUFFIXES:
            node = self._node_provider()
            if node is None or not node.available:
                raise MissingDependencyError(
                    "NO_NODE",
                    "No Node.js found. Install Node.js (the LTS version), then open the file again.",
                    recovery_action="install_node",
                )
            self._prepare(source, mode="node", input_policy=input_policy, toolchain_name="node")
            self._start_run(
                build_node_run_plan(
                    node,
                    source,
                    cwd=source.parent,
                    args=settings.args,
                    env=settings.env,
                    stdin_policy=input_policy,
                    timeout_s=settings.timeout_s,
                    memory_limit_bytes=settings.memory_limit_bytes,
                    output_max_bytes=settings.output_max_bytes,
                ),
                node.version,
            )
            return

        if suffix == ".py":
            interpreter = self._interpreter()

            if interpreter is None or not interpreter.available:
                raise MissingDependencyError(
                    "NO_PYTHON",
                    "No Python interpreter found. Choose an interpreter "
                    "in Settings > Run and build.",
                    recovery_action="choose_another_interpreter",
                )

            self._prepare(
                source,
                mode="python",
                input_policy=input_policy,
                toolchain_name="python",
            )

            plan = build_python_plan(
                interpreter,
                source,
                cwd=source.parent,
                args=settings.args,
                env=settings.env,
                timeout_s=settings.timeout_s,
                stdin_policy=input_policy,
                memory_limit_bytes=settings.memory_limit_bytes,
                output_max_bytes=settings.output_max_bytes,
            )

            self._start_run(plan, interpreter.version)
            return

        root = self._project_root()
        if root is None:
            raise ValidationError(
                "PROJECT_NOT_OPEN",
                "Open a project before running a C source file.",
                recovery_action="open_project",
            )

        compiler = self._compiler()

        if compiler is None or not compiler.available:
            raise MissingDependencyError(
                "NO_C_COMPILER",
                "No C compiler found. Python still works. "
                "Choose a compiler in Settings > Run and build.",
                recovery_action="choose_another_compiler",
            )

        output = build_output_path(root, source)
        output.parent.mkdir(parents=True, exist_ok=True)
        is_cpp = suffix in (".cpp", ".cc", ".cxx")
        used_compiler = derive_cpp_compiler(compiler) if is_cpp else compiler

        self._prepare(
            source,
            mode="c_run",
            input_policy=input_policy,
            toolchain_name=used_compiler.kind,
        )

        if is_cpp:
            compile_plan = build_cpp_compile_plan(
                used_compiler,
                source,
                output,
                cwd=source.parent,
                extra_flags=settings.extra_flags,
                timeout_s=settings.timeout_s,
                unbuffered_stdout=True,
            )
        else:
            compile_plan = build_c_compile_plan(
                used_compiler,
                source,
                output,
                cwd=source.parent,
                extra_flags=settings.extra_flags,
                timeout_s=settings.timeout_s,
                unbuffered_stdout=True,
            )

        self._start_compile(compile_plan, used_compiler)

    def _compile_java(self, source: Path, *, mode: str, input_policy: InputPolicy) -> None:
        """Compile with javac into ``.build/<name>.classes``; "java_run" then runs the program."""
        root = self._project_root()
        if root is None:
            raise ValidationError(
                "PROJECT_NOT_OPEN",
                "Open a project before running a Java source file.",
                recovery_action="open_project",
            )
        jdk = self._jdk_provider()
        if jdk is None or not jdk.available:
            raise MissingDependencyError(
                "NO_JDK",
                "No JDK found. Install a Java Development Kit (21 or newer), then open the file again.",
                recovery_action="install_jdk",
            )
        settings = self._settings()
        out_dir = build_output_path(root, source, exe_suffix=".classes")
        out_dir.mkdir(parents=True, exist_ok=True)
        self._prepare(source, mode=mode, input_policy=input_policy, toolchain_name="javac")
        self._jdk = jdk
        plan = build_java_compile_plan(
            jdk,
            [source],
            out_dir,
            cwd=source.parent,
            source_root=java_source_root(source),
            timeout_s=settings.timeout_s,
        )
        self._start_compile(
            plan, CompilerInfo(kind="javac", path=jdk.javac_path, version=jdk.version, available=True)
        )

    def _start_compile(
        self,
        plan: RunPlan,
        compiler: CompilerInfo,
    ) -> None:
        """Start a compiler process."""
        self._machine.begin_compile(
            self._run_id,
            plan,
            self._toolchain_info(compiler),
        )
        self._active_plan = plan
        self._active_phase = "compile"
        self._command_preview = command_preview(plan)
        self._launch(plan)

    def _start_run(
        self,
        plan: RunPlan,
        version: str = "",
    ) -> None:
        """Start a program execution process."""
        toolchain = self._toolchain_info(
            CompilerInfo(
                kind=self._compiler_kind or "python",
                path=plan.executable,
                version=version,
                available=True,
            )
        )

        if self._machine.state == RunState.IDLE:
            self._machine.begin_run(
                self._run_id,
                plan,
                toolchain,
            )
        elif self._machine.state == RunState.COMPILING:
            self._machine.begin_run(
                self._run_id,
                plan,
                toolchain,
            )
        else:
            raise ProcessExecutionError(
                "RUN_IN_FLIGHT",
                "The execution state cannot start another program.",
                recovery_action="restart",
            )

        self._active_plan = plan
        self._active_phase = "run"
        # A compiler's decoder was finalized at its exit; each child gets a fresh decoder.
        encoding = self._settings().encoding
        self._decoders = {
            StreamTag.STDOUT: IncrementalDecoder(encoding),
            StreamTag.STDERR: IncrementalDecoder(encoding),
        }
        self._strippers = {StreamTag.STDOUT: AnsiStripper(), StreamTag.STDERR: AnsiStripper()}
        self._command_preview = command_preview(plan)
        self._launch(plan)

    @staticmethod
    def _toolchain_info(
        compiler: CompilerInfo,
    ):
        """Create the immutable toolchain view representation."""
        from contracts.view_states import ToolchainInfo

        return ToolchainInfo(
            name=compiler.kind,
            version=compiler.version,
            path=compiler.path,
        )

    def _launch(self, plan: RunPlan) -> None:
        """Launch a process with the service's event callbacks."""
        # Callbacks are bound to this run: a late chunk or exit from a stopped or
        # timed-out process must never land in the run that replaced it.
        token = self._run_id

        def _current() -> bool:
            return token == self._run_id

        handlers = ProcessHandlers(
            on_started=lambda pid: self._on_started(pid) if _current() else None,
            on_stdout=lambda data: self._on_output(
                StreamTag.STDOUT,
                data,
            ) if _current() else None,
            on_stderr=lambda data: self._on_output(
                StreamTag.STDERR,
                data,
            ) if _current() else None,
            on_exit=lambda code, crashed: self._on_exit(code, crashed) if _current() else None,
            on_error=lambda info: self._on_error(info) if _current() else None,
        )

        try:
            self._handle = self._port.start(plan, handlers)
        except Exception:
            logger.exception("Process launch failed")
            self._finish_launch_failure()
            raise

    def _on_started(self, pid: int) -> None:
        """Initialize timeout and inactivity monitoring at process launch."""
        if not self._active():
            return

        settings = self._settings()

        if self._active_phase == "run":
            self._run_started_mono = self._clock.monotonic()
        self._idle.note_started()
        self._schedule_idle_check()
        self._timeout_watch = TimeoutWatch(
            self._clock,
            settings.timeout_s,
        )
        self._timeout_watch.start()

        self._timeout_handle = self._scheduler.call_later(
            settings.timeout_s,
            self._on_timeout,
        )

        self._publish()

    def _on_output(
        self,
        stream: StreamTag,
        data: bytes,
    ) -> None:
        """Decode, sanitize and queue a process output chunk."""
        if self._buffer is None or self._throttle is None:
            return

        decoder = self._decoders.get(stream)
        if decoder is None:
            return

        decoded = decoder.decode(data)
        stripper = self._strippers.setdefault(stream, AnsiStripper())
        cleaned = stripper.feed(decoded)

        if not cleaned:
            return

        self._idle.note_output()

        lines = self._buffer.append(stream, cleaned)
        self._throttle.add(lines)

    def _flush_decoders(self) -> None:
        """Flush incomplete multibyte sequences and stream tails."""
        if self._buffer is None or self._throttle is None:
            return

        for stream, decoder in self._decoders.items():
            stripper = self._strippers.setdefault(stream, AnsiStripper())
            remainder = stripper.feed(decoder.decode(b"", final=True), final=True)
            if remainder:
                self._throttle.add(
                    self._buffer.append(stream, remainder)
                )

            lines = self._buffer.flush_partial(stream)
            self._throttle.add(lines)

    def _on_exit(
        self,
        exit_code: int,
        crashed: bool,
    ) -> None:
        """Handle process completion and continue the lifecycle."""
        if self._machine.state == RunState.FINISHED:
            return

        phase = self._active_phase
        self._cancel_timers()
        self._flush_decoders()
        if phase == "run":
            if self._run_started_mono is not None:
                self._run_elapsed_s = max(0.0, self._clock.monotonic() - self._run_started_mono)
            self._peak_memory = getattr(self._handle, "peak_memory", None)

        if phase == "compile":
            if self._machine.state == RunState.STOPPING:
                # A stopped or timed-out compiler must not be mistaken for a build result.
                summary = self._machine.process_exited(
                    exit_code,
                    crashed=crashed,
                )
                self._finish(summary)
                return

            if self._machine.state == RunState.COMPILING:
                try:
                    self._handle_compile_exit(exit_code)
                except AppError as exc:
                    # Raised from a process callback, outside any command handler:
                    # end the run cleanly instead of escaping into the Qt event loop.
                    logger.warning("Could not continue after the build: %s", exc)
                    self._finish_launch_failure()
                return

        if self._machine.state not in (
            RunState.RUNNING,
            RunState.STOPPING,
        ):
            return

        summary = self._machine.process_exited(
            exit_code,
            crashed=crashed,
            stderr=self._all_stderr_text(),
        )

        if self._mode in _MODE_PARSERS:
            diagnostics = parse_output(
                self._all_output_text() if self._mode == "python" else self._all_stderr_text(),
                _MODE_PARSERS[self._mode],
            )
            if exit_code == 0 and self._mode != "python":
                diagnostics = []  # a stack trace the program caught and printed is not a failure
            diagnostics = [self._with_full_path(d) for d in diagnostics]
            self._problems_sink(
                "run",
                to_problem_items(diagnostics, id_prefix="run"),
            )
        elif exit_code == 0 and summary.kind == RunEnd.EXIT_CODE:
            self._problems_sink("run", [])

        self._finish(summary)

    def _with_full_path(self, diag):
        """Java stack traces name the file only ("Main.java"); give Problems a path it can open."""
        if self._source_path is None or Path(diag.file).name != diag.file:
            return diag
        candidate = self._source_path.parent / diag.file
        return replace(diag, file=str(candidate)) if candidate.is_file() else diag

    def _handle_compile_exit(self, exit_code: int) -> None:
        """Interpret compiler output and decide whether execution can proceed."""
        # Compile errors and link errors (an empty file has no main(); a missing function body):
        # counting only compile errors reported link failures as "0 errors".
        headline, diagnostics = summarise_build_failure(
            self._all_output_text(),
            self._compiler_kind,
        )

        problems = to_problem_items(
            diagnostics,
            id_prefix="build",
        )
        self._problems_sink("build", problems)

        errors = count_errors(diagnostics)

        success = self._machine.compile_finished(
            exit_code,
            error_count=errors,
            headline=(headline[:197] + "...") if len(headline) > 200 else headline,
        )

        if not success:
            self._finish(self._machine.summary())
            return

        if self._mode in ("build", "java_build"):
            self._finish(self._machine.finish_build())
            return

        if self._source_path is None:
            raise ProcessExecutionError(
                "SOURCE_UNAVAILABLE",
                "The source file is no longer available.",
                recovery_action="choose_another_file",
            )

        root = self._project_root()
        if root is None:
            raise ValidationError(
                "PROJECT_NOT_OPEN",
                "The project is no longer available.",
                recovery_action="open_project",
            )

        settings = self._settings()
        if self._mode == "java_run" and self._jdk is not None:
            self._compiler_kind = "java"
            self._start_run(
                build_java_run_plan(
                    self._jdk,
                    build_output_path(root, self._source_path, exe_suffix=".classes"),
                    detect_java_main_class(self._source_path),
                    cwd=self._source_path.parent,
                    args=settings.args,
                    env=settings.env,
                    stdin_policy=self._input_policy,
                    timeout_s=settings.timeout_s,
                    memory_limit_bytes=settings.memory_limit_bytes,
                    output_max_bytes=settings.output_max_bytes,
                ),
                self._jdk.version,
            )
            return

        output = build_output_path(root, self._source_path)

        plan = build_c_run_plan(
            output,
            cwd=self._source_path.parent,
            args=settings.args,
            env=settings.env,
            timeout_s=settings.timeout_s,
            stdin_policy=self._input_policy,
            memory_limit_bytes=settings.memory_limit_bytes,
            output_max_bytes=settings.output_max_bytes,
        )

        self._start_run(plan)

    def _all_stderr_text(self) -> str:
        """Combine retained stderr output for crash/exception classification."""
        if self._buffer is None:
            return ""
        parts = [line.text for line in self._buffer.lines_since(0) if line.stream == StreamTag.STDERR]
        tail = self._buffer.pending_text(StreamTag.STDERR)
        if tail:
            parts.append(tail)
        return "\n".join(parts)

    def _all_output_text(self) -> str:
        """Combine retained output for diagnostic parsing."""
        if self._buffer is None:
            return ""

        lines = self._buffer.lines_since(0)
        parts = [line.text for line in lines]

        for stream in (StreamTag.STDOUT, StreamTag.STDERR):
            tail = self._buffer.pending_text(stream)
            if tail:
                parts.append(tail)

        return "\n".join(parts)

    def _on_timeout(self) -> None:
        """Terminate a process after its configured phase timeout."""
        if self._machine.state not in (RunState.COMPILING, RunState.RUNNING):
            return

        self._timed_out = True
        self._timeout_while_waiting = self._idle.waiting_for_input(self._machine.state == RunState.RUNNING)
        summary = self._machine.mark_timed_out(waiting_for_input=self._timeout_while_waiting)
        self._last_summary = summary

        if self._handle is not None:
            if hasattr(self._handle, "close_job"):
                self._handle.close_job()
            else:
                self._handle.terminate()

        self._schedule_kill()

    def _schedule_kill(self) -> None:
        """Schedule forced process-tree termination after the grace period."""
        if self._grace_handle is not None:
            self._grace_handle.cancel()

        self._grace_handle = self._scheduler.call_later(
            self._settings().grace_s,
            self._kill_after_grace,
        )

    def _kill_after_grace(self) -> None:
        """Forcefully terminate the process if graceful termination failed."""
        if not self._active() or self._handle is None:
            return

        self._kill_requested = True
        self._handle.kill_tree()

        if self._machine.state == RunState.STOPPING:
            if self._timed_out:
                summary = self._machine.mark_killed()
                self._finish(
                    RunSummary(
                        kind=RunEnd.TIMED_OUT,
                        message=describe_summary(
                            RunSummary(kind=RunEnd.TIMED_OUT),
                            timeout_s=self._settings().timeout_s,
                            waiting_for_input=self._timeout_while_waiting,
                        ),
                    )
                )
            else:
                summary = self._machine.mark_killed()
                self._finish(summary)

    def stop(self) -> None:
        """Request graceful termination followed by forced termination."""
        if self._machine.state not in (
            RunState.COMPILING,
            RunState.RUNNING,
        ):
            return

        self._stop_requested = True
        self._machine.request_stop()

        if self._handle is not None:
            if hasattr(self._handle, "close_job"):
                self._handle.close_job()
            else:
                self._handle.terminate()

        self._schedule_kill()

    def send_input(self, text: str) -> None:
        """Send text to the active program and echo it into output."""
        if (
            self._machine.state != RunState.RUNNING
            or self._handle is None
        ):
            raise ProcessExecutionError(
                "NOT_RUNNING",
                "There is no running program to receive input.",
                recovery_action="start_program",
            )

        settings = self._settings()
        payload = (text + "\n").encode(
            settings.encoding,
            errors="replace",
        )

        self._handle.write_stdin(payload)

        if self._buffer is not None and self._throttle is not None:
            lines = self._buffer.append(
                StreamTag.STDIN_ECHO,
                text + "\n",
            )
            self._throttle.add(lines)

        self._idle.note_input()

    def close_input(self) -> None:
        """Close the active program's standard input stream."""
        if self._handle is not None:
            self._handle.close_stdin()

    def tick(self) -> None:
        """Drain output and publish the current execution view state."""
        if not self._active():
            return

        if self._throttle is not None:
            self._pending_lines.extend(
                self._throttle.drain_if_due()
            )

        self._publish()

    def _publish(self) -> None:
        """Publish an immutable snapshot containing only new output lines."""
        if self._buffer is None:
            return

        new_lines = tuple(self._pending_lines)
        self._pending_lines.clear()

        if new_lines:
            self._last_published_seq = new_lines[-1].seq

        state = self.view_state()
        state = RunViewState(
            state=state.state,
            command_preview=state.command_preview,
            cwd=state.cwd,
            started_at=state.started_at,
            elapsed_s=state.elapsed_s,
            summary=state.summary,
            waiting_hint=state.waiting_hint,
            toolchain=state.toolchain,
            output_stream=new_lines,
            pending_text=state.pending_text,
            output_truncated=state.output_truncated,
            peak_memory_bytes=state.peak_memory_bytes,
            run_phase_elapsed_s=state.run_phase_elapsed_s,
            run_id=state.run_id,
        )

        self._publisher.publish(state)

    def _finish(
        self,
        summary: Optional[RunSummary],
    ) -> None:
        """Finalize the run and publish its last output delta."""
        self._cancel_timers()

        if self._buffer is not None and self._throttle is not None:
            while True:
                batch = self._throttle.drain()
                if not batch:
                    break
                self._pending_lines.extend(batch)

        self._active_phase = ""
        self._last_summary = summary

        if self._buffer is not None:
            self._publish()

    def _finish_launch_failure(self) -> None:
        """Reset a lifecycle when the process could not be launched."""
        self._cancel_timers()

        if self._machine.state in (
            RunState.COMPILING,
            RunState.RUNNING,
        ):
            self._machine.request_stop()
            self._machine.mark_killed()

        self._last_summary = RunSummary(
            kind=RunEnd.BUILD_FAILED,
            message="The program could not be started.",
        )

        self._publish()

    def _on_error(self, info: ErrorInfo) -> None:
        """Handle an expected process-port error."""
        self._pending_error = info
        self._cancel_timers()
        self._flush_decoders()

        if self._machine.state in (
            RunState.COMPILING,
            RunState.RUNNING,
        ):
            self._machine.request_stop()

        if self._machine.state == RunState.STOPPING:
            self._machine.mark_killed()

        self._last_summary = RunSummary(
            kind=RunEnd.BUILD_FAILED,
            message=info.safe_message,
        )

        self._finish(self._last_summary)

    def _schedule_idle_check(self) -> None:
        """Re-publish once a second while running so a quiet program's hint actually shows."""
        if self._idle_check_handle is not None:
            self._idle_check_handle.cancel()
        self._idle_check_handle = self._scheduler.call_later(1.0, self._idle_check)

    def _idle_check(self) -> None:
        self._idle_check_handle = None
        if self._machine.state != RunState.RUNNING:
            return
        hint = self._idle.hint(True)
        if hint != self._last_idle_hint:
            self._last_idle_hint = hint
            self._publish()
        self._schedule_idle_check()

    def _cancel_timers(self) -> None:
        """Cancel every outstanding execution timer."""
        if getattr(self, "_idle_check_handle", None) is not None:
            self._idle_check_handle.cancel()
            self._idle_check_handle = None
        if self._timeout_handle is not None:
            self._timeout_handle.cancel()
            self._timeout_handle = None

        if self._grace_handle is not None:
            self._grace_handle.cancel()
            self._grace_handle = None

    def view_state(self) -> RunViewState:
        """Return the current immutable execution view."""
        record = self._machine.record()
        summary = (
            self._last_summary
            or self._machine.summary()
        )

        if record is None:
            return RunViewState(
                state=self._machine.state,
                summary=summary,
            )

        toolchain = record.toolchain

        return RunViewState(
            state=self._machine.state,
            command_preview=self._command_preview,
            cwd=record.cwd,
            elapsed_s=self._machine.elapsed_s(),
            summary=summary,
            waiting_hint=self._idle.hint(
                self._machine.state == RunState.RUNNING
            ),
            toolchain=toolchain
            if toolchain is not None
            else RunViewState().toolchain,
            output_stream=tuple(self._pending_lines),
            pending_text=(
                self._buffer.pending_text(StreamTag.STDOUT)
                if self._buffer is not None
                else ""
            ),
            output_truncated=(
                self._buffer.truncated
                if self._buffer is not None
                else False
            ),
            peak_memory_bytes=self._peak_memory,
            run_phase_elapsed_s=self._run_elapsed_s,
            run_id=self._run_id or "",
        )
