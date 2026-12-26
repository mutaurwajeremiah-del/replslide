"""Presenter Rehearsal & AV Preflight (P1-4). Qt-free and fully testable with fakes.

A guided check of about two minutes before class. Each check returns green / amber /
red with a fix-it card (what's wrong, how to fix it, and optionally a command the UI
can run). OS facts come in through ``PreflightFacts`` so nothing here touches Qt,
PowerPoint or the screen directly.
"""
from __future__ import annotations

import logging
from contextlib import nullcontext
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Iterable, Iterator, Mapping, Optional, Sequence

from application.compiler_name import compiler_name
from application.keyboard_router import (
    EscapeAction,
    RoutingContext,
    effective_bindings,
    escape_action,
)
from contracts.enums import BackendMode, FocusZone, SessionState
from contracts.view_states import EnvironmentViewState, PresentationViewState

logger = logging.getLogger(__name__)


class Severity(str, Enum):
    GREEN = "green"
    AMBER = "amber"
    RED = "red"


@dataclass(frozen=True)
class CheckResult:
    id: str
    title: str
    severity: Severity
    detail: str
    fix: str = ""
    fix_command: str = ""  # a COMMAND_TABLE id the fix-it card can run


@dataclass(frozen=True)
class Display:
    name: str
    width: int
    height: int
    dpr: float = 1.0
    is_primary: bool = False


@dataclass(frozen=True)
class StepReport:
    slides_checked: int
    steps_checked: int
    error: str = ""
    failed_slide: int = 0
    builds_skipped: bool = False  # builds can only be stepped while a live show runs
    not_run_reason: str = ""
    builds_found: int = 0  # build steps seen in the deck but not stepped


@dataclass(frozen=True)
class PreflightFacts:
    presentation: PresentationViewState
    environment: EnvironmentViewState
    displays: Sequence[Display]
    project_languages: frozenset[str]  # subset of {"c", "c++", "python"}
    keyboard_overrides: Mapping[str, str] = field(default_factory=dict)
    timer_target_min: Optional[float] = None
    stage_on_external: bool = True
    powerpoint_check: Optional[CheckResult] = None  # P1-7 diagnosis, when available
    cpp_ready: Optional[bool] = None  # P1-8: the C compiler's C++17 driver built a probe (None = not checked)
    cpp_note: str = ""


# ---------------------------------------------------------------- individual checks

def check_deck(f: PreflightFacts) -> CheckResult:
    st = f.presentation
    title = "Slides"
    if not st.deck_name:
        return CheckResult("deck", title, Severity.AMBER, "No presentation is attached to this project.",
                           "Attach your .pptx so slides show next to the code.", "file.attach_presentation")
    if st.session_state is SessionState.ERROR:
        msg = st.error.safe_message if st.error else "The presentation backend reported an error."
        return CheckResult("deck", title, Severity.RED, f"{st.deck_name}: {msg}",
                           "Try again, or show slide pictures or the outline instead.")
    mode = st.backend_mode
    if mode is BackendMode.NONE:
        return CheckResult("deck", title, Severity.RED, f"{st.deck_name} is attached, but nothing on this PC can show it.",
                           "Install PowerPoint or LibreOffice, or teach from the outline.", "tools.machine_readiness")
    names = {
        BackendMode.COM_LIVE: "PowerPoint shows them, with animations",
        BackendMode.COM_STILLS: "Shown as pictures, without animations",
        BackendMode.LIBREOFFICE_PDF: "Shown as pictures from LibreOffice, without animations",
        BackendMode.OUTLINE_ONLY: "Outline only: titles and points",
    }
    sev = Severity.GREEN if mode is BackendMode.COM_LIVE else Severity.AMBER
    fix = "" if sev is Severity.GREEN else "Animations will not play this way. They need PowerPoint on this PC."
    return CheckResult("deck", title, sev, f"{st.deck_name}, {st.slide_count} slide{'' if st.slide_count == 1 else 's'}. {names.get(mode, mode.value)}.", fix)


def check_displays(f: PreflightFacts) -> CheckResult:
    title = "Projector"
    if not f.displays:
        return CheckResult("displays", title, Severity.RED, "No display was detected.", "Check the display cable.")
    desc = ", ".join(f"{d.name} {d.width}×{d.height}" for d in f.displays)
    if len(f.displays) == 1:
        return CheckResult("displays", title, Severity.AMBER, f"One display: {desc}.",
                           "Connect the projector if you will use one, then check again. "
                           "Presenter View needs two screens.")
    small = [d for d in f.displays if not d.is_primary and (d.width < 1024 or d.height < 720)]
    if small:
        d = small[0]
        return CheckResult("displays", title, Severity.AMBER, f"{len(f.displays)} displays: {desc}.",
                           f"{d.name} is only {d.width}×{d.height}. Turn on larger text for it (Alt+Shift+P).",
                           "view.projector_preset")
    return CheckResult("displays", title, Severity.GREEN, f"{len(f.displays)} displays: {desc}.")


def check_scaling(f: PreflightFacts) -> CheckResult:
    title = "Screen scaling"
    scales = {round(d.dpr, 2) for d in f.displays}
    if len(f.displays) < 2:
        return CheckResult("scaling", title, Severity.GREEN, "Only one display; nothing to compare.")
    if len(scales) > 1:
        detail = ", ".join(f"{d.name} {int(round(d.dpr * 100))} %" for d in f.displays)
        return CheckResult("scaling", title, Severity.AMBER, f"Displays use different scaling: {detail}.",
                           "Live slides can sit slightly off between them. "
                           "Set both to the same scale in Windows Display settings, or present on the projector (F11).")
    return CheckResult("scaling", title, Severity.GREEN, f"All displays use {int(round(next(iter(scales)) * 100))} % scaling.")


def check_steps(report: Optional[StepReport]) -> CheckResult:
    title = "Every slide opens"
    if report is None:
        return CheckResult("steps", title, Severity.AMBER, "Skipped: no deck is open.")
    if report.not_run_reason:
        return CheckResult("steps", title, Severity.AMBER, report.not_run_reason,
                           "Start the show (F5), then check again to go through every slide.",
                           "present.start")
    if report.error:
        return CheckResult("steps", title, Severity.RED,
                           f"Slide {report.failed_slide} failed: {report.error}",
                           "Open the deck in PowerPoint and check that slide, or show slide pictures or the outline instead.")
    detail = f"{report.slides_checked} slides opened without errors"
    if report.steps_checked:
        detail += f" ({report.steps_checked} animation steps tried)"
    if report.builds_skipped:
        found = f"{report.builds_found} animation steps were not tried. " if report.builds_found else ""
        return CheckResult("steps", title, Severity.GREEN, detail + f". {found}Animations are checked once the show runs.")
    return CheckResult("steps", title, Severity.GREEN, detail + ".")


def check_timer(f: PreflightFacts) -> CheckResult:
    title = "Lecture timer"
    if f.timer_target_min:
        return CheckResult("timer", title, Severity.GREEN, f"The class is {f.timer_target_min:g} min. The time turns amber at 5 min left and red at 1.")
    return CheckResult("timer", title, Severity.AMBER, "No class length is set, so there is no warning near the end.",
                       "Set one in Settings, under Presentation.", "file.settings")


def check_escape(f: PreflightFacts) -> CheckResult:
    """Esc must leave Stage Mode, then end the show, and no override may steal it."""
    title = "Esc key"
    try:
        bindings = effective_bindings(dict(f.keyboard_overrides))
    except Exception as exc:  # a broken override file
        return CheckResult("escape", title, Severity.RED, f"Your own shortcuts could not be read ({exc}).",
                           "Reset keyboard shortcuts in Settings.", "file.settings")
    stolen = bindings.get("Esc")
    stage_mode = escape_action(RoutingContext(zone=FocusZone.STAGE, stage_mode=True, show_running=True))
    stage = escape_action(RoutingContext(zone=FocusZone.STAGE, show_running=True))
    ok = stage_mode is EscapeAction.EXIT_STAGE_MODE and stage is EscapeAction.END_SHOW
    if not ok or (stolen not in (None, "edit.dismiss", "present.exit")):
        return CheckResult("escape", title, Severity.RED,
                           f"Esc is set to do something else ({stolen})." if stolen else "Esc does not end the show as expected.",
                           "Give Esc back its own job in Settings, under Keyboard.", "file.settings")
    return CheckResult("escape", title, Severity.GREEN, "Esc on the projector closes it first, then ends the show.")


def check_toolchain(f: PreflightFacts) -> CheckResult:
    title = "Compiler and Python"
    env = f.environment
    langs = set(f.project_languages)
    if not langs:
        return CheckResult("toolchain", title, Severity.GREEN, "There is no code in this lesson yet.")
    missing = []
    if langs & {"c", "c++"} and not env.c_compiler.found:
        missing.append("a C/C++ compiler")
    elif "c++" in langs and f.cpp_ready is False:
        missing.append("a working C++17 compiler" + (f" ({f.cpp_note})" if f.cpp_note else ""))
    if "python" in langs and not env.python.found:
        missing.append("Python")
    have = []
    if env.c_compiler.found and langs & {"c", "c++"}:
        have.append(compiler_name(env.c_compiler.name, env.c_compiler.version))
    if env.python.found and "python" in langs:
        have.append(f"Python {env.python.version}".strip())
    if missing:
        return CheckResult("toolchain", title, Severity.RED, f"Missing {' and '.join(missing)} for this project.",
                           "Install it, or choose one that is already here.", "run.select_toolchain")
    return CheckResult("toolchain", title, Severity.GREEN, " and ".join(have))


def check_unplug(f: PreflightFacts) -> CheckResult:
    """Simulate unplugging the projector: the show must fall back to the laptop screen.

    Stage Mode re-selects its screen on every topology change and falls back to the
    primary display; with a single display left, Presenter View (P1-2) never opens."""
    title = "If the projector is unplugged"
    primary = next((d for d in f.displays if d.is_primary), f.displays[0] if f.displays else None)
    if primary is None:
        return CheckResult("unplug", title, Severity.RED, "No display to fall back to.")
    if len(f.displays) < 2:
        return CheckResult("unplug", title, Severity.GREEN,
                           f"Single display: the show already runs on {primary.name}; nothing to fall back from.")
    return CheckResult("unplug", title, Severity.GREEN,
                       f"If the projector is unplugged, the slides move to {primary.name} and Presenter View closes.")


# ---------------------------------------------------------------- runner

CHECK_ORDER = ("powerpoint", "deck", "displays", "scaling", "steps", "timer", "escape", "toolchain", "unplug")


def run_preflight(
    facts: PreflightFacts,
    *,
    step_through: Callable[[], Optional[StepReport]],
) -> Iterator[CheckResult]:
    """Yield results one at a time so the dialog can show progress."""
    if facts.powerpoint_check is not None:
        yield facts.powerpoint_check
    yield check_deck(facts)
    yield check_displays(facts)
    yield check_scaling(facts)
    try:
        report = step_through() if facts.presentation.deck_name else None
    except Exception as exc:  # stepping must never crash the checklist
        report = StepReport(0, 0, error=str(exc) or type(exc).__name__)
    yield check_steps(report)
    yield check_timer(facts)
    yield check_escape(facts)
    yield check_toolchain(facts)
    yield check_unplug(facts)


def overall(results: Iterable[CheckResult]) -> Severity:
    worst = Severity.GREEN
    for r in results:
        if r.severity is Severity.RED:
            return Severity.RED
        if r.severity is Severity.AMBER:
            worst = Severity.AMBER
    return worst


def step_through_presentation(presentation) -> StepReport:
    """Visit every slide via ``PresentationService`` and come back to where we were.

    Static backends (stills / PDF / outline) can be browsed without a show. Live
    PowerPoint isn't started here (that would take over the screen); its builds are
    reported as checked-when-running.
    """
    st = presentation.view_state()
    if st.slide_count <= 0:
        return StepReport(0, 0)
    if st.backend_mode is BackendMode.COM_LIVE and st.session_state is not SessionState.RUNNING:
        return StepReport(0, 0, builds_skipped=True,
                          not_run_reason="PowerPoint slides can only be gone through while the show runs.")
    start = st.slide_index or 1
    checked = 0
    builds = sum(s.build_steps for s in st.slides)
    # Probe quietly: visiting slides must not fire Auto-Sync cues, clear ink or release a
    # pinned Spotlight on the way.
    quiet = getattr(presentation, "quietly", None)
    with (quiet() if quiet is not None else nullcontext()):
        try:
            for i in range(1, st.slide_count + 1):
                presentation.goto_slide(i)
                now = presentation.view_state()
                if now.session_state is SessionState.ERROR:
                    msg = now.error.safe_message if now.error else "backend error"
                    return StepReport(checked, 0, error=msg, failed_slide=i)
                checked += 1
        finally:
            try:
                presentation.goto_slide(start)
            except Exception as exc:  # returning is best-effort; the checks already ran
                logger.debug("Could not return to slide %s after preflight: %s", start, exc)
    # goto_slide lands on build 0: builds were found, not stepped; they run with the show.
    return StepReport(checked, 0, builds_skipped=builds > 0, builds_found=builds)
