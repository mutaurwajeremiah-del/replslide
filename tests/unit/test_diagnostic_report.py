from __future__ import annotations

import pytest

from contracts.enums import CapabilityStatus
from contracts.view_states import Capability, CompilerEnv, EnvItem, EnvironmentViewState, PythonEnv
from core.diagnostic_report import build_report, collect_versions


def test_profile_path_replaced_and_no_env_vars_leaked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """build_report redacts profile paths and collect_versions does not expose env variables."""
    monkeypatch.setenv("PW_SUPER_SECRET_ENV", "should-never-appear-12345")
    versions = collect_versions(app_version="1.2.3")
    env_state = EnvironmentViewState(
        powerpoint=EnvItem(found=True, version="16.0"),
        python=PythonEnv(found=True, version="3.12.0", path="C:\\Users\\Alice\\Python\\python.exe"),
        c_compiler=CompilerEnv(found=False, note="Not found"),
    )

    report = build_report(
        versions=versions,
        environment=env_state,
        capabilities={"live_show": Capability(CapabilityStatus.SUPPORTED)},
        probe_summary="Checked C:\\Users\\Alice\\deck.pptx with token=topsecret",
        recent_error_codes=("COM_BACKEND_GONE",),
        log_lines=("INFO opened c:/users/alice/project",),
        user_profile="C:\\Users\\Alice",
    )

    assert "Alice" not in report
    assert "alice" not in report
    assert "%USERPROFILE%" in report
    assert "topsecret" not in report
    assert "PW_SUPER_SECRET_ENV" not in report
    assert "should-never-appear-12345" not in report


def test_log_tail_capped_at_200() -> None:
    """Last log lines section keeps only the final 200 entries."""
    lines = [f"log-entry-{idx}" for idx in range(250)]
    report = build_report(versions={"app": "1.0"}, log_lines=lines)

    assert "log-entry-0" not in report
    assert "log-entry-49" not in report
    assert "log-entry-50" in report
    assert "log-entry-249" in report


def test_missing_optional_sections_omitted_cleanly() -> None:
    """Optional sections are omitted when not supplied."""
    report = build_report(versions={"app": "1.0"})

    assert "## Versions" in report
    assert "## Environment" not in report
    assert "## Capabilities" not in report
    assert "## Probe summary" not in report
    assert "## Recent error codes" not in report
    assert "## Last log lines" not in report
