"""Settings catalogue (Part C 27). Every setting has a default, a scope and validation rules."""
from __future__ import annotations

from typing import Any, NamedTuple, Optional, Tuple

from contracts.enums import SettingScope

APP = SettingScope.APP
PROJECT = SettingScope.PROJECT


class SettingSpec(NamedTuple):
    key: str  # "<category>.<name>"
    category: str  # General | Appearance | Editor | Presentation | Annotation | Run & Build | Keyboard | Display | Advanced & Privacy
    label: str
    default: Any
    scope: SettingScope
    kind: str  # bool | int | float | str | enum | str_list | dict | action
    choices: Optional[Tuple[Any, ...]] = None  # for kind == enum
    minimum: Optional[float] = None  # for int / float
    maximum: Optional[float] = None


# ---- TABLE (omitted in prompts) ----
SETTINGS_TABLE: Tuple[SettingSpec, ...] = (
    # General
    SettingSpec("general.open_last_project", "General", "Open last project on start", False, APP, "bool"),
    SettingSpec("general.recent_projects_length", "General", "Recent projects length", 10, APP, "int", minimum=1, maximum=30),
    SettingSpec("general.check_external_changes", "General", "Check external file changes", True, APP, "bool"),
    SettingSpec("general.detect_math_tools", "General", "Detect R, LaTeX and Python maths libraries on start", True, APP, "bool"),  # P3-31
    SettingSpec("general.check_updates", "General", "Check for a new version on start (asks GitHub)", False, APP, "bool"),  # R3-8
    SettingSpec("general.language", "General", "Language", "en", APP, "enum", choices=("en",)),
    SettingSpec("general.samples_seeded", "General", "Built-in sample projects seeded on first run", False, APP, "bool"),
    SettingSpec("general.pinned_projects", "General", "Pinned project paths on Welcome screen", (), APP, "str_list"),
    SettingSpec("general.home_menu_collapsed", "General", "Home menu shows icons only", False, APP, "bool"),
    # Appearance
    SettingSpec("appearance.theme", "Appearance", "Theme", "system", APP, "enum", choices=("system", "light", "dark")),
    SettingSpec("appearance.accent", "Appearance", "Accent colour", "blue", APP, "enum", choices=("blue", "purple", "green", "amber", "coral", "ivory")),
    SettingSpec("appearance.background_glow", "Appearance", "Background glow", True, APP, "bool"),
    SettingSpec("appearance.touch_friendly", "Appearance", "Touch-friendly sizing", False, APP, "bool"),
    SettingSpec("appearance.ribbon_layout", "Appearance", "Ribbon layout", "classic", APP, "enum", choices=("classic", "single")),
    SettingSpec("appearance.ribbon_show", "Appearance", "Show ribbon", "auto", APP, "enum", choices=("always", "tabs_only", "auto")),
    SettingSpec("appearance.bottom_panel_state", "Appearance", "Terminal panel on start", "minimised", APP, "enum", choices=("minimised", "compact", "expanded", "max")),
    SettingSpec("appearance.file_list", "Appearance", "File list beside the code", "auto", APP, "enum", choices=("auto", "open", "closed")),
    SettingSpec("appearance.file_list_width", "Appearance", "File list width (px)", 196, APP, "int", minimum=180, maximum=700),
    SettingSpec("appearance.ui_scale", "Appearance", "UI scale override", "system", APP, "str"),
    SettingSpec("appearance.projector_preset", "Appearance", "Projector preset (apply/revert)", None, APP, "action"),
    # Editor
    SettingSpec("editor.code_font_family", "Editor", "Code font family", "Cascadia Mono", APP, "str"),
    SettingSpec("editor.code_font_size", "Editor", "Code font size (px)", 16, APP, "int", minimum=10, maximum=40),
    SettingSpec("editor.console_font_size", "Editor", "Console font size (px)", 14, APP, "int", minimum=10, maximum=40),
    SettingSpec("editor.tab_width", "Editor", "Tab width", 4, PROJECT, "int", minimum=1, maximum=8),
    SettingSpec("editor.tab_use_spaces", "Editor", "Insert spaces for Tab", True, PROJECT, "bool"),
    SettingSpec("editor.auto_close_brackets", "Editor", "Auto-close brackets and quotes", True, APP, "bool"),
    SettingSpec("editor.show_line_numbers", "Editor", "Show line numbers", True, APP, "bool"),
    SettingSpec("editor.show_current_line", "Editor", "Highlight current line", True, APP, "bool"),
    SettingSpec("editor.show_indent_guides", "Editor", "Show indent guides", True, APP, "bool"),
    SettingSpec("editor.autosave_interval_s", "Editor", "Autosave to file interval (s)", 30, APP, "int", minimum=5, maximum=600),
    SettingSpec("editor.recovery_debounce_s", "Editor", "Recovery snapshot debounce (s)", 1.5, APP, "float", minimum=0.2, maximum=30),
    SettingSpec("editor.max_highlight_file_mb", "Editor", "Max file size for full highlighting (MB)", 0.25, APP, "float", minimum=0.05, maximum=50),
    SettingSpec("editor.default_encoding", "Editor", "Default encoding", "utf-8", PROJECT, "str"),
    SettingSpec("notes.follow_slides", "Editor", "Notes scroll to the '## Slide N' section when the slide changes", True, APP, "bool"),
    SettingSpec("editor.line_ending", "Editor", "Line ending", "preserve", PROJECT, "enum", choices=("preserve", "lf", "crlf")),
    SettingSpec("editor.notes_math_typesetting", "Editor", "Typeset LaTeX maths in the Notes preview", True, APP, "bool"),
    SettingSpec("editor.word_wrap", "Editor", "Wrap long lines in code editor", False, APP, "bool"),
    SettingSpec("editor.render_whitespace", "Editor", "Show whitespace characters", "none", APP, "enum", choices=("none", "selection", "all")),
    SettingSpec("editor.font_ligatures", "Editor", "Enable programming font ligatures", False, APP, "bool"),
    SettingSpec("editor.line_height", "Editor", "Line height (%)", 125, APP, "int", minimum=100, maximum=200),
    SettingSpec("editor.cursor_style", "Editor", "Cursor style", "line", APP, "enum", choices=("line", "block", "underline")),
    SettingSpec("notifications.dnd_while_presenting", "Presentation", "Silence toast notifications while presenting", True, APP, "bool"),
    # Presentation
    SettingSpec("presentation.backend_order", "Presentation", "Backend preference order", "auto", APP, "enum", choices=("auto", "com_live", "com_stills", "libreoffice_pdf", "outline_only")),
    SettingSpec("presentation.link_or_copy", "Presentation", "Link or copy new decks", "link", APP, "enum", choices=("link", "copy")),
    SettingSpec("presentation.honour_timings", "Presentation", "Honour slide timings", False, PROJECT, "bool"),
    SettingSpec("presentation.show_presenter_view", "Presentation", "Show Presenter View", False, APP, "bool"),
    SettingSpec("presentation.focus_tip_shown", "Presentation", "The 'silence notifications' tip has been shown (untick to see it again)", False, APP, "bool"),  # P4-33
    SettingSpec("presentation.prevent_sleep", "Presentation", "Prevent sleep while presenting", True, APP, "bool"),
    SettingSpec("presentation.clicker_mode_default", "Presentation", "Clicker mode default", False, APP, "bool"),
    SettingSpec("presentation.timer_mode", "Presentation", "Presenter timer mode", "elapsed", PROJECT, "enum", choices=("elapsed", "countdown")),
    SettingSpec("presentation.timer_target_min", "Presentation", "Presenter timer target length (min)", None, PROJECT, "float", minimum=1, maximum=600),
    SettingSpec("view.layout_preset", "Appearance", "Workspace layout preset (empty = keep my split)", "", APP, "enum", choices=("", "presentation_focus", "balanced", "slide_heavy", "live_coding", "chalk_talk")),
    SettingSpec("view.custom_workspace_profiles", "Appearance", "Saved custom 'Set up for:' arrangements", {}, APP, "dict"),  # v2x-neon:
    SettingSpec("view.active_workspace_profile", "Appearance", "Active 'Set up for:' arrangement", "", APP, "str"),  # v2x-neon:
    SettingSpec("whiteboard.board_theme", "Appearance", "Whiteboard background (follow app / light / dark)", "auto", APP, "enum", choices=("auto", "light", "dark")),
    SettingSpec("whiteboard.ink_refine", "Appearance", "Whiteboard: auto-tidy handwriting", False, APP, "bool"),
    SettingSpec("whiteboard.ink_refine_size", "Appearance", "Whiteboard: tidied writing size (px)", 24, APP, "enum", choices=(16, 20, 24, 32, 40)),
    SettingSpec("whiteboard.ink_refine_strength", "Appearance", "Whiteboard: tidy strength", "balanced", APP, "enum", choices=("conservative", "balanced", "enhanced")),
    SettingSpec("presentation.stage_display", "Presentation", "Stage display preference", "primary", APP, "str"),
    SettingSpec("presenter.notes_font_px", "Presentation", "Presenter View notes text size (px)", 16, APP, "int", minimum=11, maximum=28),  # v2.1 A7
    SettingSpec("presenter.splitter_state", "Presentation", "Presenter View preview / notes split", "", APP, "str"),  # v2.1 A7
    SettingSpec("cues.mode", "Presentation", "Lecture cues (Prompt / Auto-Sync / Off)", "prompt", APP, "enum", choices=("prompt", "auto", "off")),
    # Annotation
    SettingSpec("annotation.duration_s", "Annotation", "Drawings fade after (seconds, 0 = stay until cleared or the slide changes)", 0.0, APP, "float", minimum=0, maximum=60),
    SettingSpec("annotation.mark_width_px", "Annotation", "Mark width (px)", 4, APP, "int", minimum=1, maximum=16),
    SettingSpec("annotation.palette", "Annotation", "Palette", ("red", "green", "yellow"), APP, "str_list"),
    SettingSpec("annotation.palm_rejection", "Annotation", "Palm rejection", True, APP, "bool"),
    SettingSpec("annotation.pen_pressure", "Annotation", "Pen pressure changes width", False, APP, "bool"),
    SettingSpec("annotation.spotlight_radius_pct", "Annotation", "Spotlight radius (% of shorter side)", 14, APP, "int", minimum=5, maximum=35),
    SettingSpec("annotation.spotlight_dim_pct", "Annotation", "Spotlight dim level (%)", 75, APP, "int", minimum=30, maximum=90),
    SettingSpec("annotation.spotlight_feather_px", "Annotation", "Spotlight edge feather (px, 0 = hard)", 200, APP, "int", minimum=0, maximum=240),
    SettingSpec("annotation.spotlight_input_mode", "Annotation", "Spotlight input mode", "mouse_follow", APP, "enum", choices=("mouse_follow", "touch_pen")),
    SettingSpec("annotation.spotlight_click_mode", "Annotation", "Spotlight click behaviour", "pass_through", APP, "enum", choices=("pass_through", "capture_spotlight")),
    SettingSpec("annotation.spotlight_linger_s", "Annotation", "Spotlight linger after touch/pen lift (s)", 1.5, APP, "float", minimum=0.0, maximum=10.0),
    SettingSpec("annotation.spotlight_release_pin_on_slide_change", "Annotation", "Release pinned spotlight when slide changes", True, APP, "bool"),
    SettingSpec("annotation.spotlight_idle_off_s", "Annotation", "Spotlight auto-off after idle (s, 0 = never)", 0, APP, "int", minimum=0, maximum=600),
    SettingSpec("annotation.spotlight_ring", "Annotation", "Spotlight halo ring around cutout", False, APP, "bool"),
    # Run & Build
    SettingSpec("run.python_interpreter", "Run & Build", "Python interpreter", "auto", PROJECT, "str"),
    SettingSpec("run.c_compiler", "Run & Build", "C compiler", "auto", PROJECT, "str"),
    SettingSpec("run.extra_flags", "Run & Build", "Extra compiler flags", "", PROJECT, "str"),
    SettingSpec("lens.max_steps", "Run & Build", "Execution Lens: most steps to record", 5000, APP, "int", minimum=100, maximum=100000),  # P3-23
    SettingSpec("lens.max_mb", "Run & Build", "Execution Lens: largest trace (MB)", 20, APP, "int", minimum=1, maximum=200),  # P3-23
    SettingSpec("run.visualizer", "Run & Build", "Animate @viz output in the Visualizer (and hide those lines from the Terminal)", True, APP, "bool"),
    SettingSpec("lsp.enabled", "Run & Build", "Use installed language servers (clangd, pyright, pylsp) for extra diagnostics", False, APP, "bool"),  # P3-28
    SettingSpec("lsp.completions", "Run & Build", "Show language-server completions in a separate list", False, APP, "bool"),  # P3-28
    SettingSpec("clip.ffmpeg_path", "Clip Studio", "ffmpeg program (auto = find it)", "auto", APP, "str"),  # P4-31
    SettingSpec("clip.narration", "Clip Studio", "Speak the narration with the Windows voice", True, APP, "bool"),  # P4-31
    SettingSpec("notes.equation_history", "Notes", "Keep equation history (source ink or picture, edits, final LaTeX)", True, PROJECT, "bool"),  # P4-32
    SettingSpec("run.timeout_s", "Run & Build", "Run timeout (s)", 30, PROJECT, "int", minimum=1, maximum=3600),
    SettingSpec("run.memory_limit_mb", "Run & Build", "Process memory limit (MB)", 512, PROJECT, "int", minimum=64, maximum=8192),  # v2x-neon:
    SettingSpec("run.save_before_run", "Run & Build", "Save before run", True, APP, "bool"),
    SettingSpec("run.output_limit_mb", "Run & Build", "Output buffer limit (MB)", 5, APP, "int", minimum=1, maximum=100),
    SettingSpec("run.output_limit_lines", "Run & Build", "Output buffer limit (lines)", 50000, APP, "int", minimum=1000, maximum=1000000),
    SettingSpec("run.output_encoding", "Run & Build", "Output encoding", "utf-8", PROJECT, "enum", choices=("utf-8", "oem", "ansi")),
    # Keyboard
    SettingSpec("keyboard.overrides", "Keyboard", "Shortcut overrides (command id -> shortcut)", {}, APP, "dict"),
    SettingSpec("keyboard.scopes", "Keyboard", "Shortcut scope overrides (command id -> global|presenter|editor)", {}, APP, "dict"),  # v2x-neon:
    # Display
    SettingSpec("display.stage_on_external", "Display", "Stage on external display when available", True, APP, "bool"),
    SettingSpec("display.projector_source", "Display", "Students see (Follow = whatever you are working in)", "follow", APP, "enum", choices=("follow", "slides", "code", "code_output", "output", "whiteboard", "image", "slides_code", "slides_whiteboard")),
    SettingSpec("display.projector_code_size", "Display", "Code size on the projector (%)", 100, APP, "int", minimum=60, maximum=200),
    SettingSpec("display.projector_on_present", "Display", "Open the projector view when a show starts and a second display is connected", True, APP, "bool"),
    SettingSpec("display.restore_window_placement", "Display", "Restore window placement", True, APP, "bool"),
    # Advanced & Privacy
    SettingSpec("advanced.log_level", "Advanced & Privacy", "Log level", "info", APP, "enum", choices=("debug", "info", "warning", "error")),
    SettingSpec("advanced.log_retention_files", "Advanced & Privacy", "Log files kept", 5, APP, "int", minimum=1, maximum=20),
    SettingSpec("advanced.log_max_mb", "Advanced & Privacy", "Log file size (MB)", 2, APP, "int", minimum=1, maximum=20),
    SettingSpec("advanced.show_first_run_notices_again", "Advanced & Privacy", "Show first-run notices again", None, APP, "action"),
    SettingSpec("advanced.copy_diagnostic_report", "Advanced & Privacy", "Copy diagnostic report", None, APP, "action"),
    SettingSpec("advanced.reset_all", "Advanced & Privacy", "Reset all settings", None, APP, "action"),
    SettingSpec("extensions.disabled_ids", "Advanced & Privacy", "Disabled classroom extensions", (), APP, "str_list"),
    # AI Studio
    SettingSpec("ai_studio.provider", "AI Studio", "AI provider adapter", "local_offline", APP, "enum", choices=("local_offline", "openai_compatible", "anthropic", "gemini", "ollama_local")),
    SettingSpec("ai_studio.model", "AI Studio", "Provider model ID", "", APP, "str"),
    SettingSpec("ai_studio.endpoint", "AI Studio", "Custom endpoint URL (optional)", "", APP, "str"),
    SettingSpec("ai_studio.fallback_provider", "AI Studio", "If the AI provider fails, try", "none", APP, "enum", choices=("none", "local_offline", "gemini", "openai_compatible", "anthropic", "ollama_local")),
    SettingSpec("ai_studio.image_provider", "AI Studio", "Picture service", "same_as_text", APP, "enum", choices=("same_as_text", "cloudflare", "pollinations", "openai_compatible", "gemini")),
    SettingSpec("ai_studio.image_fallback", "AI Studio", "If the picture service fails, try", "none", APP, "enum", choices=("none", "pollinations", "cloudflare", "openai_compatible", "gemini")),
    SettingSpec("ai_studio.allow_external_transmission", "AI Studio", "Allow sending content to external AI providers (requires confirmation)", False, APP, "bool"),
    SettingSpec("ai_studio.allow_external_research", "AI Studio", "Allow external research lookups", False, APP, "bool"),
    SettingSpec("ai_studio.audience", "AI Studio", "Default target audience", "First-year university students", APP, "str"),
    SettingSpec("ai_studio.class_notes", "AI Studio", "About your class (sent with AI requests)", "", APP, "str"),
    SettingSpec("ai_studio.learner_band", "AI Studio", "Default learner level", "novice", APP, "enum", choices=("novice", "intermediate", "advanced")),
    SettingSpec("ai_studio.teaching_mode", "AI Studio", "Default teaching approach", "intuition_first", APP, "enum", choices=("intuition_first", "formal_first", "worked_example", "socratic", "demonstration", "problem_based", "retrieval", "technical_workshop")),
    SettingSpec("ai_studio.duration_min", "AI Studio", "Default lesson duration (min)", 50, APP, "int", minimum=5, maximum=240),
    SettingSpec("ai_studio.deck_theme", "AI Studio", "Presentation theme", "studio_light", APP, "enum", choices=("studio_light", "slate_clean", "high_contrast", "chalk_dark")),
    SettingSpec("ai_studio.technical_depth", "AI Studio", "Technical detail", "balanced", APP, "enum", choices=("light", "balanced", "deep")),
    SettingSpec("ai_studio.tone", "AI Studio", "Tone", "clear_academic", APP, "enum", choices=("clear_academic", "conversational", "formal", "energetic")),
    SettingSpec("ai_studio.interactivity_level", "AI Studio", "Interactivity", "high", APP, "enum", choices=("low", "medium", "high")),
    SettingSpec("ai_studio.presentation_style", "AI Studio", "Presentation style", "auto", APP, "enum", choices=("auto", "academic_lecture", "technical", "product", "research", "tutorial", "workshop", "demonstration", "concise_reference")),
    # What the teacher wrote under "Custom" in AI Studio's menus; edited there, not in Settings.
    SettingSpec("ai_studio.level_note", "AI Studio", "Own words for the level", "", APP, "str"),
    SettingSpec("ai_studio.approach_note", "AI Studio", "Own words for the teaching approach", "", APP, "str"),
    SettingSpec("ai_studio.style_note", "AI Studio", "Own words for the lesson style", "", APP, "str"),
    SettingSpec("ai_studio.depth_note", "AI Studio", "Own words for the technical depth", "", APP, "str"),
    SettingSpec("ai_studio.tone_note", "AI Studio", "Own words for the tone", "", APP, "str"),
    SettingSpec("ai_studio.activity_note", "AI Studio", "Own words for the activity in class", "", APP, "str"),
    SettingSpec("ai_studio.math_ink_stage5_enabled", "AI Studio", "Enable Math Ink Stage 5 offline recogniser & geometry cleanup", True, APP, "bool"),
    SettingSpec("ai_studio.privacy_banner_dismissed", "AI Studio", "Dismissed AI Studio privacy banner", False, APP, "bool"),
    SettingSpec("ai_studio.onboarded", "AI Studio", "AI Studio setup guide already shown", False, APP, "bool"),
    SettingSpec("ai_studio.math_ink_keep_original", "AI Studio", "Math Ink: retain raw handwriting strokes without geometry smoothing", False, APP, "bool"),
)

SETTINGS_BY_KEY = {s.key: s for s in SETTINGS_TABLE}
