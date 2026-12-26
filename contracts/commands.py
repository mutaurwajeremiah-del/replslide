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
    CommandSpec("file.new_project", "New project…", "Ctrl+N", "App", "always"),
    CommandSpec("file.open_project", "Open project…", "Ctrl+O", "App", "always"),
    CommandSpec("file.new_course", "New course…", None, "App", "always"),  # R3-2
    CommandSpec("file.open_course", "Open course…", None, "App", "always"),  # R3-2
    CommandSpec("file.close_project", "Close project", "Ctrl+Shift+W", "Project", "project open"),
    CommandSpec("file.new_file", "New file", "Ctrl+Shift+N", "Project", "project open"),
    CommandSpec("file.save", "Save", "Ctrl+S", "Editor", "active buffer dirty"),
    CommandSpec("file.save_all", "Save all", "Ctrl+Shift+S", "Project", "any dirty"),
    CommandSpec("file.attach_presentation", "Attach slides…", None, "Project", "project open"),
    CommandSpec("file.attach_reference", "Attach finished code…", None, "Project", "project open"),
    CommandSpec("file.import_image", "Add a picture…", None, "Project", "project open"),
    CommandSpec("file.export_project", "Export project…", None, "Project", "project open"),
    CommandSpec("file.export_lesson", "Make a lesson pack…", None, "Project", "project open"),  # P2-13
    CommandSpec("file.settings", "Settings…", "Ctrl+,", "App", "always"),
    CommandSpec("file.quit", "Quit", "Ctrl+Q", "App", "always"),
    CommandSpec("edit.undo", "Undo", "Ctrl+Z", "Active editor", "has history"),
    CommandSpec("edit.redo", "Redo", "Ctrl+Y", "Active editor", "has history"),
    CommandSpec("edit.find", "Find", "Ctrl+F", "Editor, Notes", "editor focus"),
    CommandSpec("edit.find_in_project", "Find in all files…", "Ctrl+Shift+F", "Project", "project open"),
    CommandSpec("edit.replace", "Replace", "Ctrl+H", "Editor, Notes", "editor focus"),
    CommandSpec("edit.goto_line", "Go to line…", "Ctrl+G", "Editor", "editor focus"),
    CommandSpec("edit.pace_along", "Type the next line for me", "Ctrl+Shift+Space", "Editor", "writable code buffer"),  # P2-12
    CommandSpec("edit.toggle_comment", "Comment or uncomment", "Ctrl+/", "Editor", "writable code buffer"),
    CommandSpec("edit.suggest", "Suggest code, or accept it", "Tab", "Editor", "writable, no selection, reference attached"),
    CommandSpec("edit.dismiss", "Dismiss the suggestion", "Esc", "Editor", "suggestion shown"),
    CommandSpec("view.toggle_bottom_panel", "Show or hide the bottom panel", "Ctrl+J", "Window", "always"),
    CommandSpec("view.max_workbench", "Layout: Code only", "Ctrl+Shift+1", "Window", "project open"),
    CommandSpec("view.max_stage", "Layout: Slides only", "Ctrl+Shift+2", "Window", "project open"),
    CommandSpec("view.restore_split", "Layout: Split", "Ctrl+Shift+0", "Window", "project open"),
    # P2-15 layout presets (Workbench share of the width)
    CommandSpec("view.layout_presentation_focus", "Layout: Bigger slides", None, "Window", "project open"),
    CommandSpec("view.layout_balanced", "Layout: Half and half", None, "Window", "project open"),
    CommandSpec("view.layout_slide_heavy", "Layout: Biggest slides", None, "Window", "project open"),
    CommandSpec("view.layout_live_coding", "Layout: Bigger code", None, "Window", "project open"),
    CommandSpec("view.layout_chalk_talk", "Layout: Board and slides", None, "Window", "project open"),
    CommandSpec("view.code_focus", "Code full screen", "Ctrl+Shift+C", "Window", "project open"),  # P2-16
    CommandSpec("view.presenter_view", "Back to the presenter view", "Ctrl+Alt+V", "Window", "project open"),
    CommandSpec("view.stage_mode", "Show the projector window", "F11", "Window", "project open"),
    CommandSpec("projector.next_source", "Students see: Next view", "Ctrl+Alt+P", "Window", "project open"),
    CommandSpec("projector.show_follow", "Students see: Follow me", None, "Window", "project open"),
    CommandSpec("projector.show_slides", "Students see: Slides", "Ctrl+Alt+S", "Window", "project open"),  # v2.1 A3
    CommandSpec("projector.show_code", "Students see: Code", None, "Window", "project open"),
    CommandSpec("projector.code_larger", "Larger code on the projector", "Ctrl+Alt+=", "Window", "project open"),
    CommandSpec("projector.code_smaller", "Smaller code on the projector", "Ctrl+Alt+-", "Window", "project open"),
    CommandSpec("projector.show_code_output", "Students see: Code and output", None, "Window", "project open"),
    CommandSpec("projector.show_output", "Students see: Output", None, "Window", "project open"),
    CommandSpec("projector.show_whiteboard", "Students see: Whiteboard", None, "Window", "project open"),
    CommandSpec("projector.show_image", "Students see: Picture", None, "Window", "project open"),
    CommandSpec("projector.show_slides_code", "Students see: Slides and code", None, "Window", "project open"),
    CommandSpec("projector.show_slides_whiteboard", "Students see: Slides and whiteboard", None, "Window", "project open"),
    CommandSpec("view.zoom_in", "Zoom in", "Ctrl+=", "Focused text view", "editor/console focus"),
    CommandSpec("view.zoom_out", "Zoom out", "Ctrl+-", "Focused text view", "editor/console focus"),
    CommandSpec("view.zoom_reset", "Reset zoom", "Ctrl+0", "Focused text view", "editor/console focus"),
    CommandSpec("view.projector_preset", "Classroom sizing", "Alt+Shift+P", "App", "always"),
    CommandSpec("view.slide_sorter", "All slides", "Alt+S", "Stage", "presentation attached"),
    CommandSpec("view.speaker_notes", "Speaker notes", "Alt+N", "Stage", "notes available"),
    CommandSpec("present.start", "Present lesson", "F5", "Stage", "deck attached, backend available"),
    CommandSpec("present.start_current", "Present from this slide", "Shift+F5", "Stage", "deck attached, backend available"),
    CommandSpec("present.next", "Next step", "Alt+Right", "Global", "show running and capability supported"),
    CommandSpec("present.prev", "Previous step", "Alt+Left", "Global", "show running and capability supported"),
    CommandSpec("present.first", "First slide", "Alt+Home", "Global", "show running"),
    CommandSpec("present.last", "Last slide", "Alt+End", "Global", "show running"),
    CommandSpec("present.goto", "Go to slide…", "Alt+G", "Global", "show running"),
    CommandSpec("present.blank_black", "Black screen", "Alt+Shift+B", "Global", "show running (stage focus: B, W)"),
    CommandSpec("present.blank_white", "White screen", "Alt+Shift+W", "Global", "show running (stage focus: B, W)"),
    CommandSpec("present.exit", "End the slide show", "Esc", "Stage", "show running"),
    CommandSpec("present.clicker_mode", "Clicker keys", None, "App", "show running"),
    CommandSpec("present.timer_toggle", "Start or pause the timer", "Alt+Shift+T", "App", "always"),
    # P1-1 Lecture Cue Engine
    CommandSpec("cue.add_for_slide", "Add a cue for this slide…", "Ctrl+Shift+K", "Project", "presentation attached"),
    CommandSpec("cue.add_here", "Add a cue here", None, "Editor", "project open"),
    CommandSpec("cue.apply", "Run the cue", "Alt+Enter", "Global", "project open"),
    CommandSpec("cue.dismiss", "Skip the cue", None, "Global", "project open"),
    CommandSpec("cue.undo", "Undo the cue", "Alt+Shift+Z", "Global", "project open"),
    CommandSpec("cue.list", "Lecture cues…", None, "Project", "project open"),
    CommandSpec("annot.toggle", "Draw on the slide", "Ctrl+Shift+M", "Window", "a target pane exists"),
    CommandSpec("annot.spotlight_toggle", "Spotlight", "Ctrl+Shift+L", "Window", "a target pane exists"),
    CommandSpec("annot.tool_red", "Red pen", "1", "Overlay", "annotation mode on"),
    CommandSpec("annot.tool_green", "Green pen", "2", "Overlay", "annotation mode on"),
    CommandSpec("annot.tool_highlight", "Highlighter", "3", "Overlay", "annotation mode on"),
    CommandSpec("annot.tool_spotlight", "Spotlight pen", "4", "Overlay", "annotation mode on"),
    CommandSpec("annot.tool_box", "Box", "5", "Overlay", "annotation mode on"),  # P2-14
    CommandSpec("annot.tool_arrow", "Arrow", "6", "Overlay", "annotation mode on"),  # P2-14
    CommandSpec("annot.pin_last", "Pin or unpin the last mark", "Ctrl+Shift+P", "Window", "marks present"),  # P2-14
    CommandSpec("annot.spotlight_pin", "Pin or unpin the spotlight", "F", "Overlay", "spotlight active"),
    CommandSpec("annot.spotlight_larger", "Larger spotlight", "Alt+Shift+Up", "Global", "spotlight active"),
    CommandSpec("annot.spotlight_smaller", "Smaller spotlight", "Alt+Shift+Down", "Global", "spotlight active"),
    CommandSpec("annot.clear", "Clear the drawing", "Ctrl+Shift+Delete", "Window", "marks present"),
    CommandSpec("notes.add_slide_section", "Add a notes heading for this slide", None, "Workbench", "project open"),  # P2-17
    CommandSpec("bench.mode_code", "Go to Code", "Alt+1", "Window", "project open"),
    CommandSpec("bench.mode_notes", "Go to Notes", "Alt+2", "Window", "project open"),
    CommandSpec("bench.mode_board", "Go to Whiteboard", "Alt+3", "Window", "project open"),
    CommandSpec("bench.mode_image", "Go to Image", "Alt+4", "Window", "project open"),
    CommandSpec("tabs.next", "Next tab", "Ctrl+Tab", "Editor", "tabs open"),
    CommandSpec("tabs.prev", "Previous tab", "Ctrl+Shift+Tab", "Editor", "tabs open"),
    CommandSpec("tabs.close", "Close tab", "Ctrl+W", "Editor", "tabs open"),
    CommandSpec("focus.next_zone", "Next part of the window", "F6", "Window", "always"),
    CommandSpec("focus.prev_zone", "Previous part of the window", "Shift+F6", "Window", "always"),
    CommandSpec("edit.tab_moves_focus", "Tab moves between controls", "Ctrl+M", "Editor", "editor focus"),
    CommandSpec("edit.insert_equation", "Equation…", "Ctrl+Shift+E", "Notes", "project open"),  # P2-21
    CommandSpec("edit.math_ink", "Math Ink…", None, "Notes", "project open"),  # P2-9
    CommandSpec("edit.formula_from_image", "Formula from a picture…", None, "Notes", "project open"),  # P3-27
    CommandSpec("notes.equation_history", "Equation history…", None, "Notes", "project open"),  # P4-32
    CommandSpec("run.build", "Build program", "Ctrl+Shift+B", "Editor", "C file, toolchain available"),
    CommandSpec("run.run", "Run program", "Ctrl+F5", "Editor", "runnable file, no run in flight"),
    CommandSpec("run.stop", "Stop program", "Ctrl+Shift+F5", "Console", "run in flight"),
    CommandSpec("run.clear_console", "Clear the terminal", "Ctrl+L", "Console", "console focus"),
    CommandSpec("run.select_toolchain", "Compiler and Python…", None, "Project", "always"),
    CommandSpec("session.record", "Start or stop recording", None, "Project", "project open"),  # P3-22
    CommandSpec("session.add_chapter", "Mark this moment…", None, "Project", "project open"),  # P3-22
    CommandSpec("session.replay", "Session replay…", None, "Project", "project open"),  # P3-22
    CommandSpec("run.trace", "Run line by line", None, "Run", "project open"),  # P3-23
    CommandSpec("run.toggle_breakpoint", "Pause at this line", "F9", "Editor", "project open"),  # R3-6
    CommandSpec("share.start", "Share with the class…", None, "Project", "project open"),  # P3-24
    CommandSpec("share.stop", "Stop sharing", None, "App", "always"),  # P3-24
    CommandSpec("share.join_slide", "Show or hide the join slide", "Ctrl+Alt+J", "App", "always"),  # QR on the projector
    CommandSpec("share.poll", "Start a poll…", None, "Project", "project open"),  # P3-25
    CommandSpec("share.predict", "Pause and predict…", "Ctrl+Shift+Q", "App", "always"),  # v2.1 A11 (3.1.13)
    CommandSpec("share.submissions", "Student work…", None, "Project", "project open"),  # R3-7
    CommandSpec("share.quiz", "Class quiz…", None, "Project", "project open"),  # R3-7
    CommandSpec("share.remote", "Use a phone as remote…", None, "Project", "project open"),  # presenter remote
    CommandSpec("share.remote_revoke", "Disconnect the phone", None, "App", "always"),  # presenter remote
    CommandSpec("tools.language_services", "Language services…", None, "App", "always"),  # P3-28
    CommandSpec("edit.lsp_complete", "Complete the word…", None, "Editor", "editor focus"),  # P3-28
    CommandSpec("tools.clip_studio", "Clip Studio…", None, "Project", "project open"),  # P4-31
    CommandSpec("tools.ai_studio", "AI Studio…", "Ctrl+Shift+A", "App", "always"),  # AI Studio
    CommandSpec("tools.skill_studio", "Skills…", None, "App", "always"),  # AI Studio skills
    CommandSpec("help.focus_tip", "Silence notifications before class", None, "App", "always"),  # P4-33
    CommandSpec("tools.preflight", "Rehearsal and check…", None, "App", "always"),  # P1-4
    CommandSpec("tools.complexity_studio", "Complexity Studio…", None, "Project", "project open"),  # P2-10
    CommandSpec("tools.benchmark", "Benchmark…", None, "Project", "project open"),
    CommandSpec("tools.visualizer", "Visualizer", None, "Project", "project open"),  # v2.0 Lab tool tab
    CommandSpec("tools.execution_lens", "Execution Lens", None, "Project", "project open"),  # v2.0 Lab tool tab
    CommandSpec("tools.extensions", "Extensions…", None, "App", "always"),
    CommandSpec("tools.diagnostic_report", "Copy the problem report", None, "App", "always"),
    CommandSpec("help.help", "Help", "F1", "App", "always"),
    CommandSpec("help.check_updates", "Check for updates…", None, "App", "always"),  # R3-8
    CommandSpec("help.about", "About ReplSlide", None, "App", "always"),
    # v2.0 UI pass (spec Part 3): welcome screen, samples and Machine Readiness entry points.
    CommandSpec("file.new_from_template", "New from a template…", None, "App", "always"),
    CommandSpec("help.restore_samples", "Restore the sample lessons", None, "App", "always"),
    CommandSpec("tools.machine_readiness", "Machine readiness", None, "App", "always"),
    # v2.0 Slice C: Ctrl+F1 toggles the ribbon between pinned and tabs only (spec 2.4).
    CommandSpec("view.toggle_ribbon", "Show or hide the toolbar", "Ctrl+F1", "App", "always"),
    # v2.0 Slice I: Part 2B Office & VS Code gaps (spec 2.11-2.20).
    CommandSpec("view.command_palette", "Search everything…", "Alt+Q", "App", "always"),
    CommandSpec("file.quick_open", "Open a file by name…", "Ctrl+P", "Project", "project open"),
    CommandSpec("view.toggle_explorer", "Show or hide the files", "Ctrl+B", "Project", "project open"),
    CommandSpec("view.search_view", "Search beside the files", None, "Project", "project open"),
    CommandSpec("view.notifications", "Notifications", None, "App", "always"),
    CommandSpec("view.keyboard_shortcuts", "Keyboard shortcuts…", "Ctrl+K", "App", "always"),
    CommandSpec("editor.next_problem", "Next problem", "F8", "Project", "project open"),
    CommandSpec("editor.prev_problem", "Previous problem", "Shift+F8", "Project", "project open"),
    CommandSpec("view.word_wrap", "Wrap long lines", "Alt+Z", "Editor", "project open"),
)

#: What a command was called before v2.9.1, so that searching for the old name still finds it.
FORMER_NAMES: dict[str, str] = {
    "file.attach_presentation": "Attach Presentation",
    "file.attach_reference": "Attach Reference",
    "file.import_image": "Import Image",
    "file.export_lesson": "Export Student Lesson Pack",
    "edit.find_in_project": "Find in Project",
    "edit.pace_along": "Pace-Along: Type Next Reference Statement",
    "edit.toggle_comment": "Toggle Comment",
    "edit.suggest": "Request / Accept Suggestion",
    "edit.dismiss": "Dismiss Suggestion",
    "view.toggle_bottom_panel": "Bottom Panel",
    "view.max_workbench": "Maximise Lab",
    "view.max_stage": "Maximise Stage",
    "view.restore_split": "Restore Split",
    "view.layout_presentation_focus": "Layout: Presentation Focus (44 %)",
    "view.layout_balanced": "Layout: Balanced (50/50)",
    "view.layout_slide_heavy": "Layout: Slide Heavy (36 %)",
    "view.layout_live_coding": "Layout: Live Coding (62 %)",
    "view.layout_chalk_talk": "Layout: Chalk Talk (54 %)",
    "view.code_focus": "Full-Screen Code Focus",
    "view.presenter_view": "Back to Presenter View (while presenting)",
    "view.stage_mode": "Projector (ReplSlide Stage)",
    "projector.show_follow": "Projector Shows: Follow Me",
    "projector.show_slides": "Back to slides (students see slides)",
    "projector.show_code": "Projector Shows: Code",
    "projector.code_larger": "Projector Code: Larger Text",
    "projector.code_smaller": "Projector Code: Smaller Text",
    "projector.show_code_output": "Projector Shows: Code + Output",
    "projector.show_output": "Projector Shows: Output",
    "projector.show_whiteboard": "Projector Shows: Whiteboard",
    "projector.show_image": "Projector Shows: Image",
    "projector.show_slides_code": "Projector Shows: Slides + Code",
    "projector.show_slides_whiteboard": "Projector Shows: Slides + Whiteboard",
    "view.projector_preset": "Projector Preset",
    "view.slide_sorter": "Slide Sorter",
    "present.start": "Start Slide Show",
    "present.start_current": "Start from Current Slide",
    "present.blank_black": "Blank Black",
    "present.blank_white": "Blank White",
    "present.exit": "End Slide Show",
    "present.clicker_mode": "Clicker Mode",
    "present.timer_toggle": "Start / Pause Timer",
    "cue.add_for_slide": "Add Cue for Current Slide",
    "cue.add_here": "Add Cue Here",
    "cue.apply": "Apply Cue",
    "cue.dismiss": "Dismiss Cue",
    "cue.undo": "Undo Cue",
    "cue.list": "Cue List",
    "annot.toggle": "Annotation Mode",
    "annot.tool_spotlight": "Spotlight Tool",
    "annot.tool_box": "Highlight Box",
    "annot.tool_arrow": "Pointer Arrow",
    "annot.tool_highlight": "Highlight",
    "annot.pin_last": "Pin / Unpin Last Mark",
    "annot.spotlight_pin": "Pin / Unpin Spotlight",
    "annot.spotlight_larger": "Spotlight Larger",
    "annot.spotlight_smaller": "Spotlight Smaller",
    "annot.clear": "Clear Annotations",
    "notes.add_slide_section": "Add Notes Section for Current Slide",
    "bench.mode_code": "Code Mode",
    "bench.mode_notes": "Notes Mode",
    "bench.mode_board": "Whiteboard Mode",
    "bench.mode_image": "Image Mode",
    "focus.next_zone": "Next Zone",
    "focus.prev_zone": "Previous Zone",
    "edit.tab_moves_focus": "Tab Moves Focus",
    "edit.insert_equation": "Insert Equation",
    "edit.math_ink": "Math Ink (Handwriting to LaTeX)",
    "edit.formula_from_image": "Formula from Image",
    "run.build": "Build",
    "run.run": "Run",
    "run.stop": "Stop",
    "run.clear_console": "Clear Console",
    "run.select_toolchain": "Select Compiler/Interpreter",
    "session.record": "Start / Stop Session Recording",
    "session.add_chapter": "Add Replay Chapter",
    "run.trace": "Trace with Execution Lens",
    "run.toggle_breakpoint": "Toggle Breakpoint",
    "share.start": "Start Classroom Share",
    "share.stop": "Stop Classroom Share",
    "share.join_slide": "Show / Hide Class Join Slide",
    "share.poll": "Start Poll",
    "share.predict": "Pause & Predict",
    "share.submissions": "Student Code",
    "share.remote": "Connect Presenter Phone",
    "share.remote_revoke": "Disconnect Presenter Phone",
    "edit.lsp_complete": "Language Server Completions",
    "tools.clip_studio": "Lesson-to-Clip Studio",
    "tools.skill_studio": "Skill Studio",
    "help.focus_tip": "Tip: Silence Notifications Before Presenting",
    "tools.preflight": "Rehearsal and Preflight",
    "tools.complexity_studio": "Empirical Complexity Studio",
    "tools.diagnostic_report": "Copy Diagnostic Report",
    "help.help": "Help and Shortcuts",
    "help.about": "About and Licences",
    "file.new_from_template": "New from Template",
    "help.restore_samples": "Restore Sample Projects",
    "view.toggle_ribbon": "Collapse or Pin the Ribbon",
    "view.command_palette": "Command Palette",
    "file.quick_open": "Quick Open File",
    "view.toggle_explorer": "Toggle Explorer Sidebar",
    "view.search_view": "Search in Project Sidebar",
    "view.word_wrap": "Toggle Word Wrap",
}

ALL_COMMAND_IDS = frozenset(c.id for c in COMMAND_TABLE)
COMMAND_BY_ID: Mapping[str, CommandSpec] = {c.id: c for c in COMMAND_TABLE}


class CommandId:
    """String constants for every command id, e.g. CommandId.PRESENT_NEXT == "present.next"."""


for _c in COMMAND_TABLE:
    setattr(CommandId, _c.id.replace(".", "_").upper(), _c.id)
del _c
