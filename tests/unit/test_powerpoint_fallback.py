"""P1-7: one-click fallback on PowerPoint 'access denied' + not-installed vs elevation diagnosis."""
from __future__ import annotations

from pathlib import Path

from application.powerpoint_diagnosis import (
    CheckSeverity,
    PowerPointAvailability,
    diagnose_powerpoint,
    fallback_mode_after_com_failure,
    is_fallback_error,
)
from application.workspace_controller import WorkspaceController, WorkspacePaths
from contracts.enums import BackendMode
from contracts.testing import FakeClock, FakeScheduler
from contracts.view_states import EnvItem, EnvironmentViewState
from infrastructure.powerpoint.com_worker import classify_com_error
from infrastructure.powerpoint.elevation import ElevationFacts, probe_elevation


# ---------------------------------------------------------------- diagnosis

def test_not_installed_is_amber_and_offers_fallback() -> None:
    d = diagnose_powerpoint(installed=False)
    assert d.availability is PowerPointAvailability.NOT_INSTALLED
    assert d.severity is CheckSeverity.AMBER
    assert d.offer_fallback


def test_not_registered_code_counts_as_not_installed() -> None:
    d = diagnose_powerpoint(installed=True, last_error_code="COM_NOT_REGISTERED")
    assert d.availability is PowerPointAvailability.NOT_INSTALLED


def test_elevation_mismatch_is_named_explicitly() -> None:
    d = diagnose_powerpoint(installed=True, app_elevated=False, powerpoint_elevated=True)
    assert d.availability is PowerPointAvailability.BLOCKED_BY_ELEVATION
    assert d.severity is CheckSeverity.RED
    assert "PowerPoint is running as administrator" in d.detail

    d2 = diagnose_powerpoint(installed=True, app_elevated=True, powerpoint_elevated=False)
    assert d2.availability is PowerPointAvailability.BLOCKED_BY_ELEVATION
    assert "this app is running as administrator" in d2.detail


def test_access_denied_without_known_elevation_is_generic_block() -> None:
    d = diagnose_powerpoint(installed=True, last_error_code="COM_ACCESS_DENIED")
    assert d.availability is PowerPointAvailability.ACCESS_DENIED
    assert d.offer_fallback


def test_matching_elevation_with_access_denied_is_not_blamed_on_elevation() -> None:
    d = diagnose_powerpoint(
        installed=True, last_error_code="COM_ACCESS_DENIED", app_elevated=False, powerpoint_elevated=False
    )
    assert d.availability is PowerPointAvailability.ACCESS_DENIED


def test_ready_and_unknown() -> None:
    assert diagnose_powerpoint(installed=True, probe_ok=True).availability is PowerPointAvailability.READY
    assert diagnose_powerpoint(installed=True).severity is CheckSeverity.GREEN
    assert diagnose_powerpoint(installed=True, probe_ok=False).availability is PowerPointAvailability.PROBE_FAILED


def test_classified_access_denied_error_triggers_fallback_button() -> None:
    class _ComError(Exception):
        hresult = -2147024891  # 0x80070005

    info = classify_com_error(_ComError("denied"))
    assert is_fallback_error(info.code, info.recovery_action)
    assert not is_fallback_error("COM_BACKEND_GONE", "restart")


# ---------------------------------------------------------------- fallback mode

def test_fallback_prefers_pdf_stills_then_outline() -> None:
    env_lo = EnvironmentViewState(
        powerpoint=EnvItem(found=True), libreoffice=EnvItem(found=True), qtpdf_available=True
    )
    assert fallback_mode_after_com_failure(env_lo) is BackendMode.LIBREOFFICE_PDF
    env_ppt_only = EnvironmentViewState(powerpoint=EnvItem(found=True))
    assert fallback_mode_after_com_failure(env_ppt_only) is BackendMode.OUTLINE_ONLY
    assert fallback_mode_after_com_failure(EnvironmentViewState(), outline_available=False) is BackendMode.OUTLINE_ONLY


# ---------------------------------------------------------------- elevation probe (fakes)

def test_probe_elevation_with_fakes() -> None:
    facts = probe_elevation(
        current_elevated=lambda: False,
        list_pids=lambda _name: [10, 11],
        pid_elevated=lambda pid: pid == 11,
    )
    assert facts == ElevationFacts(app_elevated=False, powerpoint_running=True, powerpoint_elevated=True)

    none_running = probe_elevation(current_elevated=lambda: True, list_pids=lambda _n: [], pid_elevated=lambda _p: None)
    assert none_running.powerpoint_running is False and none_running.powerpoint_elevated is None


# ---------------------------------------------------------------- controller integration

def _controller(tmp_path: Path) -> WorkspaceController:
    clock = FakeClock()
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg", data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache", log_dir=tmp_path / "logs",
    )
    ctrl = WorkspaceController(clock=clock, scheduler=FakeScheduler(clock), paths=paths, safe_mode=True)
    ctrl.probe_environment(run_com_probe=False)
    return ctrl


def test_controller_fallback_keeps_deck_open_in_non_com_mode(tmp_path: Path) -> None:
    ctrl = _controller(tmp_path)
    try:
        ctrl.create_or_open_sample_project(tmp_path / "samples")
        mode = ctrl.fallback_from_com_error()
        assert mode in (BackendMode.LIBREOFFICE_PDF, BackendMode.OUTLINE_ONLY)
        st = ctrl.presentation.view_state()
        assert st.backend_mode is mode
        assert st.slide_count > 0
    finally:
        ctrl.shutdown()


def test_controller_diagnosis_uses_injected_elevation(tmp_path: Path) -> None:
    ctrl = _controller(tmp_path)
    try:
        ctrl._environment = EnvironmentViewState(powerpoint=EnvItem(found=True))
        d = ctrl.diagnose_powerpoint(ElevationFacts(app_elevated=False, powerpoint_running=True, powerpoint_elevated=True))
        assert d.availability is PowerPointAvailability.BLOCKED_BY_ELEVATION
        ctrl._environment = EnvironmentViewState()
        assert ctrl.diagnose_powerpoint(ElevationFacts()).availability is PowerPointAvailability.NOT_INSTALLED
    finally:
        ctrl.shutdown()


def test_transient_com_open_failure_retries_once_before_outline(tmp_path: Path) -> None:
    """A cold/busy PowerPoint that times out once gets a fresh instance, not Outline mode."""
    from contracts.enums import SessionState
    from contracts.errors import ComBackendError
    from infrastructure.powerpoint.fake_backend import FakePresentationBackend

    class _TimesOut(FakePresentationBackend):
        def open_deck(self, path: Path):  # type: ignore[override]
            raise ComBackendError("COM_TIMEOUT", "PowerPoint isn't responding.", "retry")

    ctrl = _controller(tmp_path)
    try:
        ctrl.create_or_open_sample_project(tmp_path / "samples")
        built: list[object] = []

        def _build(*, forced_mode=None):
            backend = _TimesOut() if not built else FakePresentationBackend(mode=forced_mode or BackendMode.COM_LIVE)
            built.append(backend)
            return backend, None

        ctrl.build_presentation_backend = _build  # type: ignore[method-assign]
        ctrl._load_attached_presentation()
        st = ctrl.presentation.view_state()
        assert len(built) == 2, "exactly one retry with a fresh backend"
        assert st.backend_mode is BackendMode.COM_LIVE
        assert st.session_state is SessionState.READY
    finally:
        ctrl.shutdown()
