from __future__ import annotations

# NOTE: RunEnd and Severity are imported from contracts.enums as referenced by contracts.view_states and section 3.4.

from dataclasses import dataclass, replace
from types import MappingProxyType

from contracts.enums import (
    AnnotationTool,
    BackendMode,
    BlankKind,
    CapabilityStatus,
    Correctness,
    DiagnosticCategory,
    ErrorClass,
    RunEnd,
    RunState,
    SaveState,
    SessionState,
    SettingScope,
    Severity,
    StreamTag,
    TargetPane,
    WindowMode,
)
from contracts.errors import ErrorInfo, ValidationError
from contracts.view_states import (
    AnnotationViewState,
    BenchmarkRow,
    BenchmarkViewState,
    Capability,
    Caret,
    CompilerEnv,
    EditorViewState,
    EnvItem,
    EnvironmentViewState,
    Location,
    OpenFile,
    OutputLine,
    PresentationViewState,
    ProblemItem,
    ProblemsViewState,
    ProjectViewState,
    Provenance,
    PythonEnv,
    RunSummary,
    RunViewState,
    SettingEntry,
    SettingsViewState,
    SuggestionView,
    TimerState,
    ToolchainInfo,
)

SCENARIOS: tuple[str, ...] = (
    "all_ok",
    "no_powerpoint",
    "no_compiler",
    "powerpoint_closed",
    "compile_error",
    "input_wait",
    "timeout",
    "recovery_available",
)


@dataclass(frozen=True)
class DemoState:
    """Static, deterministic aggregate of all view states for a UI demo scenario."""

    project: ProjectViewState
    presentation: PresentationViewState
    editor: EditorViewState
    run: RunViewState
    problems: ProblemsViewState
    benchmark: BenchmarkViewState
    annotation: AnnotationViewState
    environment: EnvironmentViewState
    settings: SettingsViewState


def _base_all_ok() -> DemoState:
    problems_items = (
        ProblemItem(
            id="demo-p1",
            category=DiagnosticCategory.COMPILER_ERROR,
            message="Sample: expected ';' before 'return'.",
            why="A statement terminator is missing on the previous line.",
            file="sort_demo.c",
            line=18,
            col=5,
            severity=Severity.ERROR,
        ),
        ProblemItem(
            id="demo-p2",
            category=DiagnosticCategory.WARNING,
            message="Sample: unused variable 'temp'.",
            why="The variable is declared but never read.",
            file="sort_demo.c",
            line=12,
            col=9,
            severity=Severity.WARNING,
        ),
        ProblemItem(
            id="demo-p3",
            category=DiagnosticCategory.INCOMPLETE,
            message="Sample: TODO placeholder in partition helper.",
            why="An unfinished step remains in the teaching snippet.",
            file="sort_demo.c",
            line=27,
            col=1,
            severity=Severity.WARNING,
        ),
        ProblemItem(
            id="demo-p4",
            category=DiagnosticCategory.DIFFERS_FROM_REFERENCE,
            message="Sample: loop bound differs from reference solution.",
            why="The inner loop stops at n - 1 instead of n - i - 1.",
            file="sort_demo.c",
            line=21,
            col=9,
            reference_location=Location(file="sort_ref.c", line=42),
            severity=Severity.INFO,
        ),
        ProblemItem(
            id="demo-p5",
            category=DiagnosticCategory.POSSIBLY_OMITTED,
            message="Sample: early-exit swap flag not present.",
            why="The reference file includes an already-sorted short circuit.",
            file="sort_demo.c",
            line=16,
            col=1,
            reference_location=Location(file="sort_ref.c", line=35),
            severity=Severity.INFO,
        ),
    )
    counts = MappingProxyType(
        {
            DiagnosticCategory.COMPILER_ERROR: 1,
            DiagnosticCategory.WARNING: 1,
            DiagnosticCategory.INCOMPLETE: 1,
            DiagnosticCategory.DIFFERS_FROM_REFERENCE: 1,
            DiagnosticCategory.POSSIBLY_OMITTED: 1,
        }
    )

    project = ProjectViewState(
        name="Sample Sorting Lesson",
        path="Sample/SortingLesson",
        save_state=SaveState.SAVED,
        dirty_count=0,
        recovery_available=False,
    )
    presentation = PresentationViewState(
        deck_name="Sample deck",
        backend_mode=BackendMode.COM_LIVE,
        session_state=SessionState.RUNNING,
        capabilities=MappingProxyType(
            {
                "live_show": Capability(CapabilityStatus.SUPPORTED),
                "build_steps": Capability(CapabilityStatus.SUPPORTED),
                "aligned_window": Capability(CapabilityStatus.SUPPORTED),
            }
        ),
        window_mode=WindowMode.ALIGNED,
        slide_index=3,
        slide_count=12,
        step_index=2,
        step_count=4,
        end_of_show=False,
        blank=BlankKind.NONE,
        timer=TimerState(elapsed_s=185.0, running=True),
    )
    editor = EditorViewState(
        open_files=(
            OpenFile(
                path="sort_demo.c",
                display_name="sort_demo.c",
                dirty=False,
                read_only=False,
                language="c",
            ),
        ),
        active_path="sort_demo.c",
        caret=Caret(line=21, col=9),
        suggestion=SuggestionView(
            text="swap(&arr[j], &arr[j + 1]);",
            provenance=Provenance(file="sort_ref.c", line=42),
            reason="Matches Sample reference implementation",
            token="sample-suggestion-1",
        ),
        reference_files=("sort_ref.c",),
        diagnostics_summary=counts,
    )
    run = RunViewState(
        state=RunState.IDLE,
        command_preview="gcc sort_demo.c -o sort_demo",
        cwd="Sample/SortingLesson",
        toolchain=ToolchainInfo(name="gcc", version="13.2.0", path="gcc"),
        output_stream=(
            OutputLine(seq=1, stream=StreamTag.STDOUT, text="Sample output: 1 2 3 4 5"),
        ),
    )
    problems = ProblemsViewState(items=problems_items, counts_by_category=counts)
    benchmark = BenchmarkViewState(
        rows=(
            BenchmarkRow(
                implementation_id="sample_bubble_c",
                language="C",
                toolchain="gcc 13.2.0",
                flags="-O2",
                input_size=1000,
                repetitions=5,
                median_ns=420_000,
                min_ns=405_000,
                max_ns=450_000,
                iqr_ns=18_000,
                correctness=Correctness.PASSED,
                notes="Sample benchmark row",
            ),
        ),
        caption="Sample sorting comparison (n=1000)",
        running=False,
    )
    annotation = AnnotationViewState(
        armed=False,
        tool=AnnotationTool.RED_CIRCLE,
        duration_s=2.5,
        target_pane=TargetPane.STAGE,
        mark_count=0,
    )
    environment = EnvironmentViewState(
        powerpoint=EnvItem(found=True, version="16.0", note="Sample Microsoft PowerPoint"),
        python=PythonEnv(found=True, version="3.12.0", path="python", note="Sample Python"),
        c_compiler=CompilerEnv(found=True, name="gcc", version="13.2.0", path="gcc", note="Sample GCC"),
        libreoffice=EnvItem(found=False, note="Not installed"),
        qtpdf_available=True,
    )
    settings = SettingsViewState(
        entries=(
            SettingEntry(
                key="editor.font_size",
                category="Editor",
                label="Font Size",
                value=14,
                default=14,
                scope=SettingScope.APP,
            ),
        )
    )
    return DemoState(
        project=project,
        presentation=presentation,
        editor=editor,
        run=run,
        problems=problems,
        benchmark=benchmark,
        annotation=annotation,
        environment=environment,
        settings=settings,
    )


def banner_variants() -> dict[str, PresentationViewState]:
    """Return the six D6.2 capability-banner PresentationViewState snapshots."""
    base = _base_all_ok().presentation
    return {
        "aligned": base,
        "separate_window": replace(
            base,
            backend_mode=BackendMode.COM_LIVE,
            session_state=SessionState.RUNNING,
            window_mode=WindowMode.SEPARATE,
            capabilities=MappingProxyType(
                {
                    "live_show": Capability(CapabilityStatus.SUPPORTED),
                    "aligned_window": Capability(
                        CapabilityStatus.UNSUPPORTED,
                        "Window alignment is unavailable in separate-window mode.",
                    ),
                }
            ),
        ),
        "stills_only": replace(
            base,
            backend_mode=BackendMode.COM_STILLS,
            session_state=SessionState.READY,
            window_mode=WindowMode.IN_PANE_STILLS,
            step_index=None,
            step_count=None,
            capabilities=MappingProxyType(
                {
                    "live_show": Capability(
                        CapabilityStatus.UNSUPPORTED,
                        "Showing exported slide images only.",
                    ),
                }
            ),
        ),
        "static_pdf": replace(
            base,
            backend_mode=BackendMode.LIBREOFFICE_PDF,
            session_state=SessionState.READY,
            window_mode=WindowMode.IN_PANE_STILLS,
            step_index=None,
            step_count=None,
            capabilities=MappingProxyType(
                {
                    "live_show": Capability(
                        CapabilityStatus.UNSUPPORTED,
                        "Using static PDF preview via LibreOffice.",
                    ),
                }
            ),
        ),
        "none": PresentationViewState(
            deck_name="Sample deck",
            backend_mode=BackendMode.NONE,
            session_state=SessionState.CLOSED,
            window_mode=WindowMode.SEPARATE,
            slide_index=0,
            slide_count=0,
            capabilities=MappingProxyType(
                {
                    "live_show": Capability(
                        CapabilityStatus.UNSUPPORTED,
                        "No presentation backend is available.",
                    ),
                }
            ),
        ),
        "closed_unexpectedly": replace(
            base,
            backend_mode=BackendMode.COM_LIVE,
            session_state=SessionState.ERROR,
            error=ErrorInfo(
                error_class=ErrorClass.COM_BACKEND,
                code="COM_BACKEND_GONE",
                safe_message="PowerPoint closed unexpectedly during the Sample deck show.",
                recovery_action="restart",
            ),
        ),
    }


def demo_state(scenario: str) -> DemoState:
    """Return a static, deterministic DemoState snapshot for the requested scenario."""
    if scenario not in SCENARIOS:
        raise ValidationError(
            "UNKNOWN_SCENARIO",
            f"The demo scenario '{scenario}' is not recognized.",
        )

    base = _base_all_ok()
    if scenario == "all_ok":
        return base

    if scenario == "no_powerpoint":
        return replace(
            base,
            presentation=replace(
                base.presentation,
                backend_mode=BackendMode.OUTLINE_ONLY,
                session_state=SessionState.READY,
                window_mode=WindowMode.IN_PANE_STILLS,
                step_index=None,
                step_count=None,
                capabilities=MappingProxyType(
                    {
                        "live_show": Capability(
                            CapabilityStatus.UNSUPPORTED,
                            "Microsoft PowerPoint was not found.",
                        ),
                    }
                ),
            ),
            environment=replace(
                base.environment,
                powerpoint=EnvItem(found=False, note="Sample: PowerPoint not installed"),
            ),
        )

    if scenario == "no_compiler":
        return replace(
            base,
            run=replace(base.run, toolchain=ToolchainInfo()),
            environment=replace(
                base.environment,
                c_compiler=CompilerEnv(found=False, note="Sample: no C compiler detected"),
            ),
        )

    if scenario == "powerpoint_closed":
        return replace(
            base,
            presentation=banner_variants()["closed_unexpectedly"],
        )

    if scenario == "compile_error":
        err_items = (
            ProblemItem(
                id="demo-ce1",
                category=DiagnosticCategory.COMPILER_ERROR,
                message="Sample: expected ';' before '}' token.",
                why="A semicolon is missing at the end of the statement.",
                file="sort_demo.c",
                line=14,
                col=12,
                severity=Severity.ERROR,
            ),
            ProblemItem(
                id="demo-ce2",
                category=DiagnosticCategory.COMPILER_ERROR,
                message="Sample: 'n' undeclared (first use in this function).",
                why="The loop variable limit 'n' was not declared in scope.",
                file="sort_demo.c",
                line=17,
                col=20,
                severity=Severity.ERROR,
            ),
        )
        err_counts = MappingProxyType({DiagnosticCategory.COMPILER_ERROR: 2})
        return replace(
            base,
            run=replace(
                base.run,
                state=RunState.FINISHED,
                summary=RunSummary(
                    kind=RunEnd.BUILD_FAILED,
                    exit_code=1,
                    message="Sample build failed with 2 compiler errors.",
                ),
                output_stream=(
                    OutputLine(seq=1, stream=StreamTag.STDERR, text="sort_demo.c:14:12: error: expected ';'"),
                ),
            ),
            problems=ProblemsViewState(items=err_items, counts_by_category=err_counts),
            editor=replace(base.editor, diagnostics_summary=err_counts),
        )

    if scenario == "input_wait":
        return replace(
            base,
            run=replace(
                base.run,
                state=RunState.RUNNING,
                summary=None,
                pending_text="Enter n: ",
                waiting_hint="The program is waiting for input.",
                output_stream=(
                    OutputLine(seq=1, stream=StreamTag.SYSTEM, text="Running Sample sort_demo..."),
                ),
            ),
        )

    if scenario == "timeout":
        return replace(
            base,
            run=replace(
                base.run,
                state=RunState.FINISHED,
                elapsed_s=30.0,
                summary=RunSummary(
                    kind=RunEnd.TIMED_OUT,
                    exit_code=None,
                    message="The program timed out after 30 s.",
                ),
            ),
        )

    return replace(
        base,
        project=replace(
            base.project,
            save_state=SaveState.UNSAVED,
            dirty_count=2,
            recovery_available=True,
        ),
    )
