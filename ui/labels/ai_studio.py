"""Canonical AI Studio & Skill Studio labels for ReplSlide v2.x (Build File sections 3.0 & 3.3).

Pure Python with zero Qt or infrastructure imports so both application logic
and UI widgets share one source of truth, and unit tests can assert that no
label collides with other navigation systems.
"""

from __future__ import annotations

from ui.labels import shell as shell_labels

# Mode names (internal code -> display label)
MODE_CREATE_LESSON: str = "Create a lesson"
MODE_FIND_TOOLS: str = "Find ReplSlide tools"
MODE_WEB_AI_ACCOUNT: str = "Use a web AI account"

MODE_SPECS: tuple[tuple[str, str], ...] = (
    ("build", MODE_CREATE_LESSON),
    ("ask", MODE_FIND_TOOLS),
    ("bridge", MODE_WEB_AI_ACCOUNT),
)
MODE_LABELS: tuple[str, ...] = tuple(label for _key, label in MODE_SPECS)

MODE_DESCRIPTIONS: dict[str, str] = {
    "build": "Plan, gather sources, and generate slides, code, diagrams, notes, and a poll.",
    "ask": "Recommend built-in ReplSlide tools and workflows for what you want to teach.",
    "bridge": "Copy a prompt into your own ChatGPT, Claude, or Gemini tab, then paste the reply back.",
}

# Left sidebar ("Lessons", not "Chats")
LESSONS_HEADING: str = "Lessons"
NEW_LESSON_LABEL: str = "New lesson"
SEARCH_LESSONS_PLACEHOLDER: str = "Search lessons…"
PIN_LESSON_LABEL: str = "Pin / Unpin lesson"
TOGGLE_SIDEBAR_TIP: str = "Toggle lessons sidebar"

# Fixed 3-line provider status block
PROVIDER_LINE_SELECTED: str = "Selected provider"
PROVIDER_LINE_WILL_RUN: str = "Will run on"
PROVIDER_LINE_NETWORK: str = "Network permission"

# Bridge card (R2-3)
BRIDGE_TITLE: str = "Use a web AI account"
BRIDGE_DESCRIBE_FIRST: str = "Describe the lesson first. Then you can copy the request."
BRIDGE_STEP_1: str = "1. Copy prompt"
BRIDGE_STEP_2: str = "2. Open provider"
BRIDGE_STEP_3: str = "3. Paste reply"
BRIDGE_BUILD_LABEL: str = "Build lesson from pasted reply"
BRIDGE_SHOW_TECH: str = "Show technical details"
BRIDGE_HIDE_TECH: str = "Hide technical details"
BRIDGE_EXPAND_LABEL: str = "Expand"
BRIDGE_PRIVACY_TEXT: str = (
    "ReplSlide sends nothing. When you paste this prompt into ChatGPT/Claude/Gemini, "
    "that website receives it, including excerpts from your attached files."
)

# Composer & skills (R2-4, R2-5)
TEACHING_CONTEXT_LABEL: str = "Teaching context"
ADVANCED_SETTINGS_LABEL: str = "Advanced settings"
WHY_SKILLS_LABEL: str = "Why these skills?"
SKILL_VIEW_SIMPLE: str = "Simple view"
SKILL_VIEW_ADVANCED: str = "Advanced view"

# Artifact Inspector & Two Validation Badges (R2-6, R2-7)
ARTIFACT_INSPECTOR_TITLE: str = "Artifact Inspector"
HANDOFF_ATTACH_DECK: str = "Attach deck"
HANDOFF_EXPORT_DIAGRAM: str = "Export diagram"
HANDOFF_START_POLL: str = "Start poll"
HANDOFF_COMPLEXITY: str = "Open Complexity Studio"
HANDOFF_PACKAGER: str = "Open Lesson Packager"

BADGE_STRUCTURE_NOT_CHECKED: str = "Structure: not checked yet"
BADGE_STRUCTURE_CHECKED: str = "Structure checked"
BADGE_STRUCTURE_ISSUES: str = "Structure: needs fixes"
BADGE_CONTENT_NEEDS_REVIEW: str = "Content: needs your review"
BADGE_CONTENT_APPROVED: str = "Content: approved by you"
APPROVE_CONTENT_LABEL: str = "Approve content"
REVOKE_APPROVAL_LABEL: str = "Revoke approval"

# Build progress stages (R2-9)
STAGE_SPECS: tuple[tuple[str, str], ...] = (
    ("plan", "Plan"),
    ("research", "Research"),
    ("build", "Build"),
    ("validate", "Validate"),
)


def ai_studio_label_collisions() -> list[tuple[str, str, str]]:
    """Return any AI Studio mode/nav label reused inside shell navigation systems."""
    disjoint_shell_systems: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("ribbon_tabs", shell_labels.RIBBON_TABS),
        ("workbench", shell_labels.WORKBENCH_MODES),
        ("layout", shell_labels.LAYOUT_OPTIONS),
        ("workspace_picker", shell_labels.WORKSPACE_PROFILES),
        ("students_see", shell_labels.STUDENTS_SEE_OPTIONS),
    )
    ai_nav = set(MODE_LABELS) | {LESSONS_HEADING, NEW_LESSON_LABEL}
    collisions: list[tuple[str, str, str]] = []
    for sys_name, labels in disjoint_shell_systems:
        for label in sorted(ai_nav & set(labels)):
            collisions.append(("ai_studio", sys_name, label))
    return collisions
