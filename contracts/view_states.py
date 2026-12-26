"""Read-only view-state objects (Part E, E3.1). Services publish them; the UI only renders them.
Field names follow E3.1. Fields marked (additive) extend it; nothing was removed or renamed."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Mapping, Optional, Tuple

from contracts.enums import (
    AnnotationTool,
    BackendMode,
    BlankKind,
    CapabilityStatus,
    Correctness,
    DiagnosticCategory,
    RunEnd,
    RunState,
    SaveState,
    SessionState,
    SettingScope,
    Severity,
    StreamTag,
    TargetPane,
    TimerMode,
    WindowMode,
)
from contracts.errors import ErrorInfo



# v2.0 (spec 2.7): RunViewState.waiting_hint when a stdin-reading program has gone quiet.
WAITING_FOR_INPUT_HINT = "Waiting for input. Type below and press Enter."

@dataclass(frozen=True)
class Location:
    file: str
    line: int = 0


@dataclass(frozen=True)
class Capability:
    status: CapabilityStatus = CapabilityStatus.UNKNOWN
    reason: str = ""


# ---------------------------------------------------------------- project
@dataclass(frozen=True)
class ProjectViewState:
    name: str
    path: str  # display path
    save_state: SaveState = SaveState.SAVED
    dirty_count: int = 0
    recovery_available: bool = False
    missing_assets: Tuple[str, ...] = ()
    read_only_reason: Optional[str] = None


# ---------------------------------------------------------------- presentation
@dataclass(frozen=True)
class TimerState:
    mode: TimerMode = TimerMode.ELAPSED
    elapsed_s: float = 0.0
    target_s: Optional[float] = None
    running: bool = False


@dataclass(frozen=True)
class SlideSummary:
    index: int  # 1-based
    title: str = ""
    bullets: Tuple[str, ...] = ()
    notes: str = ""
    thumbnail_path: str = ""
    hidden: bool = False
    has_media: bool = False
    has_timings: bool = False
    build_steps: int = 0  # (additive) on-click animation steps found in the slide's timing XML


@dataclass(frozen=True)
class PresentationViewState:
    deck_name: str = ""
    deck_changed_on_disk: bool = False
    backend_mode: BackendMode = BackendMode.NONE
    session_state: SessionState = SessionState.CLOSED
    capabilities: Mapping[str, Capability] = field(default_factory=dict)  # key = CapabilityName value
    window_mode: WindowMode = WindowMode.SEPARATE
    slide_index: int = 0  # 1-based show position; 0 = none
    slide_count: int = 0
    step_index: Optional[int] = None  # 0 = start of slide; None = unknown
    step_count: Optional[int] = None  # None = unknown; 0 = no builds
    end_of_show: bool = False
    blank: BlankKind = BlankKind.NONE
    timer: TimerState = field(default_factory=TimerState)
    error: Optional[ErrorInfo] = None
    no_response: bool = False  # (additive) last navigation got no acknowledgement
    badges: Tuple[str, ...] = ()  # (additive) e.g. "Contains media", "Hidden", "Timed"
    slides: Tuple[SlideSummary, ...] = ()  # (additive) slide sorter / static outline summaries
    current_notes: str = ""  # (additive) speaker notes for active slide
    current_still_path: str = ""  # (additive) exported PNG/PDF page path when in stills mode
    clicker_mode: bool = False  # (additive) whether clicker shortcut interception is active
    ended_outside_on_slide: int = 0  # (additive) the show closed outside ReplSlide on this slide


# ---------------------------------------------------------------- editor
@dataclass(frozen=True)
class OpenFile:
    path: str
    display_name: str
    dirty: bool = False
    read_only: bool = False
    language: str = ""


@dataclass(frozen=True)
class Caret:
    line: int = 1  # 1-based for display
    col: int = 1


@dataclass(frozen=True)
class Selection:
    start_line: int
    start_col: int
    end_line: int
    end_col: int


@dataclass(frozen=True)
class Provenance:
    file: str
    line: int


@dataclass(frozen=True)
class SuggestionView:
    text: str
    provenance: Provenance
    reason: str
    token: str


@dataclass(frozen=True)
class EditorViewState:
    open_files: Tuple[OpenFile, ...] = ()
    active_path: Optional[str] = None
    caret: Caret = field(default_factory=Caret)
    selection: Optional[Selection] = None
    suggestion: Optional[SuggestionView] = None
    tab_moves_focus: bool = False
    reference_files: Tuple[str, ...] = ()
    diagnostics_summary: Mapping[DiagnosticCategory, int] = field(default_factory=dict)
    # (additive) bumped whenever buffer text is replaced from outside the editor (project
    # switch, crash recovery, checkpoint restore) so the view reloads the same path.
    buffer_epoch: int = 0


# ---------------------------------------------------------------- run
@dataclass(frozen=True)
class OutputLine:
    seq: int  # strictly increasing per run
    stream: StreamTag
    text: str  # no trailing newline


@dataclass(frozen=True)
class RunSummary:
    kind: RunEnd
    exit_code: Optional[int] = None
    message: str = ""  # plain-language line, e.g. "The program exited with code 1."


@dataclass(frozen=True)
class ToolchainInfo:
    name: str = ""
    version: str = ""
    path: str = ""


@dataclass(frozen=True)
class RunViewState:
    state: RunState = RunState.IDLE
    command_preview: str = ""
    cwd: str = ""
    started_at: Optional[datetime] = None
    elapsed_s: float = 0.0
    summary: Optional[RunSummary] = None
    waiting_hint: Optional[str] = None
    toolchain: ToolchainInfo = field(default_factory=ToolchainInfo)
    # Append-only: this is the DELTA of new lines since the previous publish. UI appends seq > last seen.
    output_stream: Tuple[OutputLine, ...] = ()
    pending_text: str = ""  # (additive) text after the last newline, e.g. a prompt without "\n"
    output_truncated: bool = False  # (additive) ring buffer dropped old lines
    peak_memory_bytes: Optional[int] = None  # (additive) peak memory of the last program run
    run_phase_elapsed_s: Optional[float] = None  # (additive) runtime of the program itself (not the build)
    run_id: str = ""  # (additive) changes once per Run/Build so views can reset per-run cursors


# ---------------------------------------------------------------- problems
@dataclass(frozen=True)
class ProblemItem:
    id: str
    category: DiagnosticCategory
    message: str
    why: str = ""  # one-sentence reasoning
    file: str = ""
    line: int = 0
    col: int = 0
    reference_location: Optional[Location] = None
    dismissed: bool = False
    intentional: bool = False
    severity: Severity = Severity.ERROR  # (additive)


@dataclass(frozen=True)
class ProblemsViewState:
    items: Tuple[ProblemItem, ...] = ()
    counts_by_category: Mapping[DiagnosticCategory, int] = field(default_factory=dict)


# ---------------------------------------------------------------- benchmark
@dataclass(frozen=True)
class BenchmarkRow:
    implementation_id: str
    language: str = ""
    toolchain: str = ""
    flags: str = ""
    input_size: Optional[int] = None
    repetitions: int = 0
    median_ns: Optional[int] = None
    min_ns: Optional[int] = None
    max_ns: Optional[int] = None
    iqr_ns: Optional[int] = None
    correctness: Correctness = Correctness.NOT_CHECKED
    notes: str = ""
    peak_memory_bytes: Optional[int] = None  # (additive) highest peak memory across timed trials


@dataclass(frozen=True)
class BenchmarkViewState:
    rows: Tuple[BenchmarkRow, ...] = ()
    caption: str = ""
    running: bool = False
    progress: Optional[float] = None  # 0..1, only when truly known
    warnings: Tuple[str, ...] = ()  # (additive)
    # v2.0 live progress (spec 2.7): what runs now, run k of m, elapsed and ETA.
    current_file: str = ""
    input_size: Optional[int] = None
    completed: int = 0
    total: int = 0
    elapsed_s: Optional[float] = None
    eta_s: Optional[float] = None


# ---------------------------------------------------------------- annotation
@dataclass(frozen=True)
class SpotlightViewState:
    active: bool = False
    pinned: bool = False
    radius_pct: int = 14
    dim_pct: int = 75
    feather_px: int = 200
    ring: bool = False
    input_mode: str = "mouse_follow"
    click_mode: str = "pass_through"
    idle_off_s: int = 0


@dataclass(frozen=True)
class AnnotationViewState:
    armed: bool = False
    tool: AnnotationTool = AnnotationTool.RED_CIRCLE
    duration_s: Optional[float] = 2.5  # None = until cleared
    target_pane: TargetPane = TargetPane.STAGE
    mark_count: int = 0
    spotlight: SpotlightViewState = field(default_factory=SpotlightViewState)  # (additive v3)


# ---------------------------------------------------------------- environment
@dataclass(frozen=True)
class EnvItem:
    found: bool = False
    version: str = ""
    note: str = ""


@dataclass(frozen=True)
class PythonEnv:
    found: bool = False
    version: str = ""
    path: str = ""
    note: str = ""


def plain_version(text: str) -> str:
    """The number alone: a compiler's own version line can hold its file name and who built it."""
    numbers = re.findall(r"(?<![\w.-])\d+(?:\.\d+)+", text)
    return numbers[-1] if numbers else text


@dataclass(frozen=True)
class CompilerEnv:
    found: bool = False
    name: str = ""
    version: str = ""
    path: str = ""
    note: str = ""


@dataclass(frozen=True)
class MathToolItem:
    """One maths tool found (or not) on this machine (P3-31)."""

    key: str  # "r" | "latex" | "pystack"
    label: str  # "R", "MiKTeX", "TeX Live", "Anaconda", "Python"
    found: bool = False
    version: str = ""
    path: str = ""
    note: str = ""
    details: Tuple[str, ...] = ()  # e.g. ("NumPy 2.3.1", "SciPy 1.16.0")


@dataclass(frozen=True)
class MathToolsViewState:
    """R, LaTeX and the Python maths stack. Published separately from EnvironmentViewState
    because it is probed in the background and cached between launches."""

    items: Tuple[MathToolItem, ...] = ()
    probing: bool = False
    checked_at: str = ""  # ISO time of the last completed probe

    def get(self, key: str) -> Optional[MathToolItem]:
        return next((i for i in self.items if i.key == key), None)


@dataclass(frozen=True)
class RuntimeEnv:
    """A language runtime looked for only when a file needs it (Java, JavaScript)."""

    found: bool = False
    version: str = ""
    path: str = ""
    note: str = ""


@dataclass(frozen=True)
class EnvironmentViewState:
    powerpoint: EnvItem = field(default_factory=EnvItem)
    python: PythonEnv = field(default_factory=PythonEnv)
    c_compiler: CompilerEnv = field(default_factory=CompilerEnv)
    libreoffice: EnvItem = field(default_factory=EnvItem)
    qtpdf_available: bool = False
    jdk: Optional[RuntimeEnv] = None  # None = not looked for yet
    node: Optional[RuntimeEnv] = None


# ---------------------------------------------------------------- settings
@dataclass(frozen=True)
class SettingEntry:
    key: str
    category: str
    label: str
    value: object
    default: object
    scope: SettingScope
    validation_message: Optional[str] = None


@dataclass(frozen=True)
class SettingsViewState:
    entries: Tuple[SettingEntry, ...] = ()
