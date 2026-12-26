"""P1-4: Presenter Rehearsal & AV Preflight checks (Qt-free, fakes only)."""
from __future__ import annotations

from pathlib import Path

from application.preflight_service import (
    CheckResult,
    Display,
    PreflightFacts,
    Severity,
    StepReport,
    check_deck,
    check_displays,
    check_escape,
    check_scaling,
    check_steps,
    check_timer,
    check_toolchain,
    check_unplug,
    overall,
    run_preflight,
    step_through_presentation,
)
from application.workspace_controller import WorkspaceController, WorkspacePaths
from contracts.enums import BackendMode, ErrorClass, SessionState
from contracts.errors import ErrorInfo
from contracts.testing import FakeClock, FakeScheduler
from contracts.view_states import (
    CompilerEnv,
    EnvironmentViewState,
    PresentationViewState,
    PythonEnv,
)

LAPTOP = Display("Laptop", 1920, 1080, 1.5, True)
PROJ = Display("Projector", 1280, 720, 1.0, False)


def _facts(**kw) -> PreflightFacts:
    base = dict(
        presentation=PresentationViewState(deck_name="w3.pptx", backend_mode=BackendMode.COM_LIVE,
                                           session_state=SessionState.READY, slide_count=12),
        environment=EnvironmentViewState(
            c_compiler=CompilerEnv(found=True, name="gcc", version="13.2"),
            python=PythonEnv(found=True, version="3.12.1"),
        ),
        displays=(LAPTOP, PROJ),
        project_languages=frozenset({"c", "python"}),
        timer_target_min=50.0,
    )
    base.update(kw)
    return PreflightFacts(**base)


def test_deck_check_variants() -> None:
    assert check_deck(_facts()).severity is Severity.GREEN
    no_deck = check_deck(_facts(presentation=PresentationViewState()))
    assert no_deck.severity is Severity.AMBER and no_deck.fix_command == "file.attach_presentation"
    outline = check_deck(_facts(presentation=PresentationViewState(deck_name="d", backend_mode=BackendMode.OUTLINE_ONLY)))
    assert outline.severity is Severity.AMBER and "Outline" in outline.detail
    err = PresentationViewState(deck_name="d", session_state=SessionState.ERROR,
                                error=ErrorInfo(ErrorClass.COM_BACKEND, "X", "PowerPoint closed."))
    assert check_deck(_facts(presentation=err)).severity is Severity.RED


def test_displays_and_scaling() -> None:
    assert check_displays(_facts()).severity is Severity.GREEN
    one = check_displays(_facts(displays=(LAPTOP,)))
    assert one.severity is Severity.AMBER and "Presenter View needs two screens" in one.fix
    tiny = check_displays(_facts(displays=(LAPTOP, Display("Old", 800, 600, 1.0))))
    assert tiny.severity is Severity.AMBER and tiny.fix_command == "view.projector_preset"
    assert check_displays(_facts(displays=())).severity is Severity.RED
    mismatch = check_scaling(_facts())
    assert mismatch.severity is Severity.AMBER and "150 %" in mismatch.detail and "100 %" in mismatch.detail
    same = check_scaling(_facts(displays=(LAPTOP, Display("P", 1920, 1080, 1.5))))
    assert same.severity is Severity.GREEN


def test_steps_timer_escape_toolchain_unplug() -> None:
    assert check_steps(StepReport(12, 5, builds_skipped=True)).severity is Severity.GREEN
    bad = check_steps(StepReport(3, 0, error="RPC failed", failed_slide=4))
    assert bad.severity is Severity.RED and "Slide 4" in bad.detail
    live = check_steps(StepReport(0, 0, not_run_reason="Live PowerPoint slides can only be stepped while the show runs."))
    assert live.severity is Severity.AMBER and live.fix_command == "present.start"

    assert check_timer(_facts()).severity is Severity.GREEN
    assert check_timer(_facts(timer_target_min=None)).fix_command == "file.settings"

    assert check_escape(_facts()).severity is Severity.GREEN
    stolen = check_escape(_facts(keyboard_overrides={"annot.clear": "Esc"}))
    assert stolen.severity is Severity.RED and "annot.clear" in stolen.detail

    assert check_toolchain(_facts()).severity is Severity.GREEN
    no_cc = check_toolchain(_facts(environment=EnvironmentViewState(python=PythonEnv(found=True))))
    assert "GCC 13.2" in check_toolchain(_facts()).detail
    assert no_cc.severity is Severity.RED and "C/C++ compiler" in no_cc.detail
    assert check_toolchain(_facts(project_languages=frozenset())).severity is Severity.GREEN

    assert "slides move to Laptop" in check_unplug(_facts()).detail
    assert check_unplug(_facts(displays=(LAPTOP,))).severity is Severity.GREEN


def test_runner_order_overall_and_stepper_crash_is_contained() -> None:
    pp = CheckResult("powerpoint", "PowerPoint", Severity.RED, "Blocked by elevation")

    def boom():
        raise RuntimeError("stepper exploded")

    results = list(run_preflight(_facts(powerpoint_check=pp), step_through=boom))
    assert [r.id for r in results] == ["powerpoint", "deck", "displays", "scaling", "steps", "timer", "escape", "toolchain", "unplug"]
    assert results[4].severity is Severity.RED and "stepper exploded" in results[4].detail
    assert overall(results) is Severity.RED
    assert overall([r for r in results if r.severity is Severity.GREEN]) is Severity.GREEN


def test_step_through_real_outline_deck_returns_to_start(tmp_path: Path) -> None:
    clock = FakeClock()
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    ctrl = WorkspaceController(clock=clock, scheduler=FakeScheduler(clock), paths=paths, safe_mode=True)
    ctrl.probe_environment(run_com_probe=False)
    try:
        ctrl.create_or_open_sample_project(tmp_path / "samples")
        ctrl.presentation.goto_slide(2)
        report = step_through_presentation(ctrl.presentation)
        st = ctrl.presentation.view_state()
        assert report.error == "" and report.slides_checked == st.slide_count > 0
        assert st.slide_index == 2
        facts = ctrl.preflight_facts([LAPTOP])
        assert facts.project_languages >= {"c", "python"}
        assert [r.id for r in run_preflight(facts, step_through=lambda: report)][0] == "deck"
    finally:
        ctrl.shutdown()
