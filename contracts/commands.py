"""Commands (UI -> services, E3.2) and the command catalogue (Part C 28). One implementation per command id.

Every command carries an operation id; repeated delivery of the same op_id must be dropped (idempotent).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Mapping, NamedTuple, Optional, Tuple

from contracts.enums import BlankKind, InputPolicy


def new_operation_id() -> str:
    return uuid.uuid4().hex


@dataclass(frozen=True, kw_only=True)
class Command:
    op_id: str = field(default_factory=new_operation_id)


@dataclass(frozen=True)
class ProjectSpec:
    name: str
    location: str  # parent folder; project folder = location/name
    presentation_path: Optional[str] = None
    presentation_mode: str = "link"  # "link" | "copy"
    workspace_type: str = "code_and_presentation"
    language: str = "c"  # "c" | "python" | ""


@dataclass(frozen=True)
class BenchmarkSpec:
    implementations: Tuple[str, ...]  # project-relative source paths
    input_path: Optional[str] = None
    input_size: Optional[int] = None
    repetitions: int = 15
    warmups: int = 2
    timeout_s: float = 30.0
    seed: Optional[int] = None
    baseline: Optional[str] = None  # implementation used as trusted output baseline; default = first
    expected_output_path: Optional[str] = None


@dataclass(frozen=True, kw_only=True)
class CreateProject(Command):
    spec: ProjectSpec


@dataclass(frozen=True, kw_only=True)
class OpenProject(Command):
    path: str


@dataclass(frozen=True, kw_only=True)
class CloseProject(Command):
    pass


@dataclass(frozen=True, kw_only=True)
class AttachPresentation(Command):
    path: str
    mode: str = "link"


@dataclass(frozen=True, kw_only=True)
class AttachReference(Command):
    path: str


@dataclass(frozen=True, kw_only=True)
class SaveFile(Command):
    path: str


@dataclass(frozen=True, kw_only=True)
class SaveAll(Command):
    pass


@dataclass(frozen=True, kw_only=True)
class RecoverProject(Command):
    choice: str  # "review" | "restore_all" | "discard"


@dataclass(frozen=True, kw_only=True)
class StartShow(Command):
    from_current: bool = False


@dataclass(frozen=True, kw_only=True)
class Next(Command):
    pass


@dataclass(frozen=True, kw_only=True)
class Previous(Command):
    pass


@dataclass(frozen=True, kw_only=True)
class GotoSlide(Command):
    n: int


@dataclass(frozen=True, kw_only=True)
class GotoFirst(Command):
    pass


@dataclass(frozen=True, kw_only=True)
class GotoLast(Command):
    pass


@dataclass(frozen=True, kw_only=True)
class Blank(Command):
    kind: BlankKind = BlankKind.BLACK


@dataclass(frozen=True, kw_only=True)
class EndShow(Command):
    pass


@dataclass(frozen=True, kw_only=True)
class ReloadPresentation(Command):
    pass


@dataclass(frozen=True, kw_only=True)
class RequestSuggestion(Command):
    token: str


@dataclass(frozen=True, kw_only=True)
class AcceptSuggestion(Command):
    token: str


@dataclass(frozen=True, kw_only=True)
class DismissSuggestion(Command):
    token: str


@dataclass(frozen=True, kw_only=True)
class DismissDifference(Command):
    id: str


@dataclass(frozen=True, kw_only=True)
class MarkIntentional(Command):
    id: str


@dataclass(frozen=True, kw_only=True)
class Build(Command):
    path: str


@dataclass(frozen=True, kw_only=True)
class Run(Command):
    path: str
    input_policy: InputPolicy = InputPolicy.INTERACTIVE


@dataclass(frozen=True, kw_only=True)
class Stop(Command):
    pass


@dataclass(frozen=True, kw_only=True)
class SendInput(Command):
    text: str


@dataclass(frozen=True, kw_only=True)
class CloseInput(Command):
    pass


@dataclass(frozen=True, kw_only=True)
class StartBenchmark(Command):
    spec: BenchmarkSpec


@dataclass(frozen=True, kw_only=True)
class CancelOperation(Command):
    target_op_id: str


@dataclass(frozen=True, kw_only=True)
class ApplySetting(Command):
    key: str
    value: Any


@dataclass(frozen=True, kw_only=True)
class CopyDiagnosticReport(Command):
    pass


@dataclass(frozen=True, kw_only=True)
class ToggleSpotlight(Command):
    pass


@dataclass(frozen=True, kw_only=True)
class PinSpotlight(Command):
    pass


@dataclass(frozen=True, kw_only=True)
class AdjustSpotlightRadius(Command):
    delta_pct: int = 2


# ---------------------------------------------------------------- command catalogue (Part C 28)
class CommandSpec(NamedTuple):
    id: str
    label: str
    shortcut: Optional[str]  # default accelerator, remappable; None = none
    scope: str  # App | Project | Editor | Active editor | Editor, Notes | Window | Stage | Global | Console | Overlay | Focused text view
    enabled_when: str  # human-readable predicate from the spec table


# ---- TABLE (omitted in prompts) ----
COMMAND_TABLE: Tuple[CommandSpec, ...] = (
    CommandSpec("file.new_project", "New Project…", "Ctrl+N", "App", "always"),
    CommandSpec("file.open_project", "Open Project…", "Ctrl+O", "App", "always"),
    CommandSpec("file.new_course", "New Course…", None, "App", "always"),  # R3-2
    CommandSpec("file.open_course", "Open Course…", None, "App", "always"),  # R3-2
    CommandSpec("file.close_project", "Close Project", "Ctrl+Shift+W", "Project", "project open"),
    CommandSpec("file.new_file", "New File", "Ctrl+Shift+N", "Project", "project open"),
    CommandSpec("file.save", "Save", "Ctrl+S", "Editor", "active buffer dirty"),
    CommandSpec("file.save_all", "Save All", "Ctrl+Shift+S", "Project", "any dirty"),
    CommandSpec("file.attach_presentation", "Attach Presentation…", None, "Project", "project open"),
    CommandSpec("file.attach_reference", "Attach Reference…", None, "Project", "project open"),
    CommandSpec("file.import_image", "Import Image…", None, "Project", "project open"),
    CommandSpec("file.export_project", "Export Project…", None, "Project", "project open"),
    CommandSpec("file.export_lesson", "Export Student Lesson Pack…", None, "Project", "project open"),  # P2-13
    CommandSpec("file.settings", "Settings…", "Ctrl+,", "App", "always"),
    CommandSpec("file.quit", "Quit", "Ctrl+Q", "App", "always"),
    CommandSpec("edit.undo", "Undo", "Ctrl+Z", "Active editor", "has history"),
    CommandSpec("edit.redo", "Redo", "Ctrl+Y", "Active editor", "has history"),
    CommandSpec("edit.find", "Find", "Ctrl+F", "Editor, Notes", "editor focus"),
    CommandSpec("edit.find_in_project", "Find in Project…", "Ctrl+Shift+F", "Project", "project open"),
    CommandSpec("edit.replace", "Replace", "Ctrl+H", "Editor, Notes", "editor focus"),
    CommandSpec("edit.goto_line", "Go to Line…", "Ctrl+G", "Editor", "editor focus"),
    CommandSpec("edit.pace_along", "Pace-Along: Type Next Reference Statement", "Ctrl+Shift+Space", "Editor", "writable code buffer"),  # P2-12
    CommandSpec("edit.toggle_comment", "Toggle Comment", "Ctrl+/", "Editor", "writable code buffer"),
    CommandSpec("edit.suggest", "Request / Accept Suggestion", "Tab", "Editor", "writable, no selection, reference attached"),
    CommandSpec("edit.dismiss", "Dismiss Suggestion", "Esc", "Editor", "suggestion shown"),
    CommandSpec("view.toggle_bottom_panel", "Bottom Panel", "Ctrl+J", "Window", "always"),
    CommandSpec("view.max_workbench", "Maximise Lab", "Ctrl+Shift+1", "Window", "project open"),
    CommandSpec("view.max_stage", "Maximise Stage", "Ctrl+Shift+2", "Window", "project open"),
    CommandSpec("view.restore_split", "Restore Split", "Ctrl+Shift+0", "Window", "project open"),
    # P2-15 layout presets (Workbench share of the width)
    CommandSpec("view.layout_presentation_focus", "Layout: Presentation Focus (44 %)", None, "Window", "project open"),
    CommandSpec("view.layout_balanced", "Layout: Balanced (50/50)", None, "Window", "project open"),
    CommandSpec("view.layout_slide_heavy", "Layout: Slide Heavy (36 %)", None, "Window", "project open"),
    CommandSpec("view.layout_live_coding", "Layout: Live Coding (62 %)", None, "Window", "project open"),
    CommandSpec("view.layout_chalk_talk", "Layout: Chalk Talk (54 %)", None, "Window", "project open"),
    CommandSpec("view.code_focus", "Full-Screen Code Focus", "Ctrl+Shift+C", "Window", "project open"),  # P2-16
    CommandSpec("view.presenter_view", "Back to Presenter View (while presenting)", "Ctrl+Alt+V", "Window", "project open"),
    CommandSpec("view.stage_mode", "Projector (ReplSlide Stage)", "F11", "Window", "project open"),
    CommandSpec("projector.next_source", "Projector: Next View", "Ctrl+Alt+P", "Window", "project open"),
    CommandSpec("projector.show_follow", "Projector Shows: Follow Me", None, "Window", "project open"),
    CommandSpec("projector.show_slides", "Back to slides (students see slides)", "Ctrl+Alt+S", "Window", "project open"),  # v2.1 A3
    CommandSpec("projector.show_code", "Projector Shows: Code", None, "Window", "project open"),
    CommandSpec("projector.code_larger", "Projector Code: Larger Text", "Ctrl+Alt+=", "Window", "project open"),
    CommandSpec("projector.code_smaller", "Projector Code: Smaller Text", "Ctrl+Alt+-", "Window", "project open"),
    CommandSpec("projector.show_code_output", "Projector Shows: Code + Output", None, "Window", "project open"),
    CommandSpec("projector.show_output", "Projector Shows: Output", None, "Window", "project open"),
    CommandSpec("projector.show_whiteboard", "Projector Shows: Whiteboard", None, "Window", "project open"),
    CommandSpec("projector.show_image", "Projector Shows: Image", None, "Window", "project open"),
    CommandSpec("projector.show_slides_code", "Projector Shows: Slides + Code", None, "Window", "project open"),
    CommandSpec("projector.show_slides_whiteboard", "Projector Shows: Slides + Whiteboard", None, "Window", "project open"),
    CommandSpec("view.zoom_in", "Zoom In", "Ctrl+=", "Focused text view", "editor/console focus"),
    CommandSpec("view.zoom_out", "Zoom Out", "Ctrl+-", "Focused text view", "editor/console focus"),
    CommandSpec("view.zoom_reset", "Reset Zoom", "Ctrl+0", "Focused text view", "editor/console focus"),
    CommandSpec("view.projector_preset", "Projector Preset", "Alt+Shift+P", "App", "always"),
    CommandSpec("view.slide_sorter", "Slide Sorter", "Alt+S", "Stage", "presentation attached"),
    CommandSpec("view.speaker_notes", "Speaker Notes", "Alt+N", "Stage", "notes available"),
    CommandSpec("present.start", "Start Slide Show", "F5", "Stage", "deck attached, backend available"),
    CommandSpec("present.start_current", "Start from Current Slide", "Shift+F5", "Stage", "deck attached, backend available"),
    CommandSpec("present.next", "Next Step", "Alt+Right", "Global", "show running and capability supported"),
    CommandSpec("present.prev", "Previous Step", "Alt+Left", "Global", "show running and capability supported"),
    CommandSpec("present.first", "First Slide", "Alt+Home", "Global", "show running"),
    CommandSpec("present.last", "Last Slide", "Alt+End", "Global", "show running"),
    CommandSpec("present.goto", "Go to Slide…", "Alt+G", "Global", "show running"),
    CommandSpec("present.blank_black", "Blank Black", "Alt+Shift+B", "Global", "show running (stage focus: B, W)"),
    CommandSpec("present.blank_white", "Blank White", "Alt+Shift+W", "Global", "show running (stage focus: B, W)"),
    CommandSpec("present.exit", "End Slide Show", "Esc", "Stage", "show running"),
    CommandSpec("present.clicker_mode", "Clicker Mode", None, "App", "show running"),
    CommandSpec("present.timer_toggle", "Start / Pause Timer", "Alt+Shift+T", "App", "always"),
    # P1-1 Lecture Cue Engine
    CommandSpec("cue.add_for_slide", "Add Cue for Current Slide…", "Ctrl+Shift+K", "Project", "presentation attached"),
    CommandSpec("cue.add_here", "Add Cue Here", None, "Editor", "project open"),
    CommandSpec("cue.apply", "Apply Cue", "Alt+Enter", "Global", "project open"),
    CommandSpec("cue.dismiss", "Dismiss Cue", None, "Global", "project open"),
    CommandSpec("cue.undo", "Undo Cue", "Alt+Shift+Z", "Global", "project open"),
    CommandSpec("cue.list", "Cue List…", None, "Project", "project open"),
    CommandSpec("annot.toggle", "Annotation Mode", "Ctrl+Shift+M", "Window", "a target pane exists"),
    CommandSpec("annot.spotlight_toggle", "Spotlight", "Ctrl+Shift+L", "Window", "a target pane exists"),
    CommandSpec("annot.tool_red", "Red Pen", "1", "Overlay", "annotation mode on"),
    CommandSpec("annot.tool_green", "Green Pen", "2", "Overlay", "annotation mode on"),
    CommandSpec("annot.tool_highlight", "Highlight", "3", "Overlay", "annotation mode on"),
    CommandSpec("annot.tool_spotlight", "Spotlight Tool", "4", "Overlay", "annotation mode on"),
    CommandSpec("annot.tool_box", "Highlight Box", "5", "Overlay", "annotation mode on"),  # P2-14
    CommandSpec("annot.tool_arrow", "Pointer Arrow", "6", "Overlay", "annotation mode on"),  # P2-14
    CommandSpec("annot.pin_last", "Pin / Unpin Last Mark", "Ctrl+Shift+P", "Window", "marks present"),  # P2-14
    CommandSpec("annot.spotlight_pin", "Pin / Unpin Spotlight", "F", "Overlay", "spotlight active"),
    CommandSpec("annot.spotlight_larger", "Spotlight Larger", "Alt+Shift+Up", "Global", "spotlight active"),
    CommandSpec("annot.spotlight_smaller", "Spotlight Smaller", "Alt+Shift+Down", "Global", "spotlight active"),
    CommandSpec("annot.clear", "Clear Annotations", "Ctrl+Shift+Delete", "Window", "marks present"),
    CommandSpec("notes.add_slide_section", "Add Notes Section for Current Slide", None, "Workbench", "project open"),  # P2-17
    CommandSpec("bench.mode_code", "Code Mode", "Alt+1", "Window", "project open"),
    CommandSpec("bench.mode_notes", "Notes Mode", "Alt+2", "Window", "project open"),
    CommandSpec("bench.mode_board", "Whiteboard Mode", "Alt+3", "Window", "project open"),
    CommandSpec("bench.mode_image", "Image Mode", "Alt+4", "Window", "project open"),
    CommandSpec("tabs.next", "Next Tab", "Ctrl+Tab", "Editor", "tabs open"),
    CommandSpec("tabs.prev", "Previous Tab", "Ctrl+Shift+Tab", "Editor", "tabs open"),
    CommandSpec("tabs.close", "Close Tab", "Ctrl+W", "Editor", "tabs open"),
    CommandSpec("focus.next_zone", "Next Zone", "F6", "Window", "always"),
    CommandSpec("focus.prev_zone", "Previous Zone", "Shift+F6", "Window", "always"),
    CommandSpec("edit.tab_moves_focus", "Tab Moves Focus", "Ctrl+M", "Editor", "editor focus"),
    CommandSpec("edit.insert_equation", "Insert Equation…", "Ctrl+Shift+E", "Notes", "project open"),  # P2-21
    CommandSpec("edit.math_ink", "Math Ink (Handwriting to LaTeX)…", None, "Notes", "project open"),  # P2-9
    CommandSpec("edit.formula_from_image", "Formula from Image…", None, "Notes", "project open"),  # P3-27
    CommandSpec("notes.equation_history", "Equation History…", None, "Notes", "project open"),  # P4-32
    CommandSpec("run.build", "Build", "Ctrl+Shift+B", "Editor", "C file, toolchain available"),
    CommandSpec("run.run", "Run", "Ctrl+F5", "Editor", "runnable file, no run in flight"),
    CommandSpec("run.stop", "Stop", "Ctrl+Shift+F5", "Console", "run in flight"),
    CommandSpec("run.clear_console", "Clear Console", "Ctrl+L", "Console", "console focus"),
    CommandSpec("run.select_toolchain", "Select Compiler/Interpreter…", None, "Project", "always"),
    CommandSpec("session.record", "Start / Stop Session Recording", None, "Project", "project open"),  # P3-22
    CommandSpec("session.add_chapter", "Add Replay Chapter…", None, "Project", "project open"),  # P3-22
    CommandSpec("session.replay", "Session Replay…", None, "Project", "project open"),  # P3-22
    CommandSpec("run.trace", "Trace with Execution Lens", None, "Run", "project open"),  # P3-23
    CommandSpec("run.toggle_breakpoint", "Toggle Breakpoint", "F9", "Editor", "project open"),  # R3-6
    CommandSpec("share.start", "Start Classroom Share…", None, "Project", "project open"),  # P3-24
    CommandSpec("share.stop", "Stop Classroom Share", None, "App", "always"),  # P3-24
    CommandSpec("share.join_slide", "Show / Hide Class Join Slide", "Ctrl+Alt+J", "App", "always"),  # QR on the projector
    CommandSpec("share.poll", "Start Poll…", None, "Project", "project open"),  # P3-25
    CommandSpec("share.predict", "Pause & Predict…", "Ctrl+Shift+Q", "App", "always"),  # v2.1 A11 (3.1.13)
    CommandSpec("share.submissions", "Student Code…", None, "Project", "project open"),  # R3-7
    CommandSpec("share.quiz", "Class Quiz…", None, "Project", "project open"),  # R3-7
    CommandSpec("share.remote", "Connect Presenter Phone…", None, "Project", "project open"),  # presenter remote
    CommandSpec("share.remote_revoke", "Disconnect Presenter Phone", None, "App", "always"),  # presenter remote
    CommandSpec("tools.language_services", "Language Services…", None, "App", "always"),  # P3-28
    CommandSpec("edit.lsp_complete", "Language Server Completions…", None, "Editor", "editor focus"),  # P3-28
    CommandSpec("tools.clip_studio", "Lesson-to-Clip Studio…", None, "Project", "project open"),  # P4-31
    CommandSpec("tools.ai_studio", "AI Studio…", "Ctrl+Shift+A", "App", "always"),  # AI Studio
    CommandSpec("tools.skill_studio", "Skill Studio…", None, "App", "always"),  # AI Studio skills
    CommandSpec("help.focus_tip", "Tip: Silence Notifications Before Presenting", None, "App", "always"),  # P4-33
    CommandSpec("tools.environment", "Environment Check", None, "App", "always"),
    CommandSpec("tools.preflight", "Rehearsal and Preflight…", None, "App", "always"),  # P1-4
    CommandSpec("tools.complexity_studio", "Empirical Complexity Studio…", None, "Project", "project open"),  # P2-10
    CommandSpec("tools.benchmark", "Benchmark…", None, "Project", "project open"),
    CommandSpec("tools.visualizer", "Visualizer", None, "Project", "project open"),  # v2.0 Lab tool tab
    CommandSpec("tools.execution_lens", "Execution Lens", None, "Project", "project open"),  # v2.0 Lab tool tab
    CommandSpec("tools.extensions", "Extensions…", None, "App", "always"),
    CommandSpec("tools.diagnostic_report", "Copy Diagnostic Report", None, "App", "always"),
    CommandSpec("help.help", "Help and Shortcuts", "F1", "App", "always"),
    CommandSpec("help.check_updates", "Check for Updates…", None, "App", "always"),  # R3-8
    CommandSpec("help.about", "About and Licences", None, "App", "always"),
    # v2.0 UI pass (spec Part 3): welcome screen, samples and Machine Readiness entry points.
    CommandSpec("file.new_from_template", "New from Template…", None, "App", "always"),
    CommandSpec("help.restore_samples", "Restore Sample Projects", None, "App", "always"),
    CommandSpec("tools.machine_readiness", "Machine Readiness", None, "App", "always"),
    # v2.0 Slice C: Ctrl+F1 toggles the ribbon between pinned and tabs only (spec 2.4).
    CommandSpec("view.toggle_ribbon", "Collapse or Pin the Ribbon", "Ctrl+F1", "App", "always"),
    # v2.0 Slice I: Part 2B Office & VS Code gaps (spec 2.11-2.20).
    CommandSpec("view.command_palette", "Command Palette…", "Alt+Q", "App", "always"),
    CommandSpec("file.quick_open", "Quick Open File…", "Ctrl+P", "Project", "project open"),
    CommandSpec("view.toggle_explorer", "Toggle Explorer Sidebar", "Ctrl+B", "Project", "project open"),
    CommandSpec("view.search_view", "Search in Project Sidebar", None, "Project", "project open"),
    CommandSpec("view.notifications", "Notifications", None, "App", "always"),
    CommandSpec("view.keyboard_shortcuts", "Keyboard Shortcuts…", "Ctrl+K", "App", "always"),
    CommandSpec("editor.next_problem", "Next Problem", "F8", "Project", "project open"),
    CommandSpec("editor.prev_problem", "Previous Problem", "Shift+F8", "Project", "project open"),
    CommandSpec("view.word_wrap", "Toggle Word Wrap", "Alt+Z", "Editor", "project open"),
)

ALL_COMMAND_IDS = frozenset(c.id for c in COMMAND_TABLE)
COMMAND_BY_ID: Mapping[str, CommandSpec] = {c.id: c for c in COMMAND_TABLE}


class CommandId:
    """String constants for every command id, e.g. CommandId.PRESENT_NEXT == "present.next"."""


for _c in COMMAND_TABLE:
    setattr(CommandId, _c.id.replace(".", "_").upper(), _c.id)
del _c
