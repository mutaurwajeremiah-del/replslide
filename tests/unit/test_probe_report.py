from __future__ import annotations

from contracts.enums import CapabilityName, CapabilityStatus
from infrastructure.powerpoint.probe_report import (
    ProbeEntry,
    ProbeReport,
    render_markdown,
    to_capabilities,
)


def test_render_markdown_sections_ordering_and_recall_excluded_from_verified() -> None:
    report = ProbeReport(
        machine="LAB-PC-01",
        powerpoint_version="16.0.17328",
        timestamp_utc="2026-12-04T09:00:00Z",
        entries=(
            ProbeEntry(
                name="SlideShowSettings.Run",
                basis="doc",
                status="verified",
                observed="window opened",
                capability=CapabilityName.NATIVE_RENDERING.value,
            ),
            ProbeEntry(
                name="SlideShowView.GetClickCount",
                basis="doc",
                status="failed",
                exception="com_error(-2147352567, 'Not supported')",
                capability=CapabilityName.STEP_COUNT.value,
            ),
            ProbeEntry(
                name="SlideShowView.Previous",
                basis="recall",
                status="verified",
                observed="recalled",
                capability=CapabilityName.ANIMATION_STEP_BACKWARD.value,
            ),
            ProbeEntry(
                name="SlideShowView.State",
                basis="doc",
                status="not_run",
                capability=CapabilityName.BLANK_SCREEN.value,
            ),
        ),
        fixtures_run=("F-A", "F-B"),
        cleanup_result="No orphaned POWERPNT.EXE",
    )

    md = render_markdown(report)
    headers = [
        "# PowerPoint capability probe",
        "## Verified",
        "## Failed (exact exceptions)",
        "## Assumed (recalled, not run)",
        "## Unresolved",
        "## Fixtures run",
        "## Cleanup",
    ]
    positions = [md.index(h) for h in headers]
    assert positions == sorted(positions)

    verified_section = md[md.index("## Verified") : md.index("## Failed (exact exceptions)")]
    assumed_section = md[md.index("## Assumed (recalled, not run)") : md.index("## Unresolved")]
    assert "SlideShowSettings.Run - window opened" in verified_section
    assert "SlideShowView.Previous" not in verified_section
    assert "SlideShowView.Previous" in assumed_section
    assert "com_error(-2147352567, 'Not supported')" in md


def test_to_capabilities_grouping() -> None:
    long_exc = "E" * 200
    report = ProbeReport(
        machine="M",
        powerpoint_version="16",
        timestamp_utc="2026-12-04T09:00:00Z",
        entries=(
            ProbeEntry("a1", "doc", "verified", capability=CapabilityName.SLIDE_SELECTION.value),
            ProbeEntry("a2", "doc", "verified", capability=CapabilityName.SLIDE_SELECTION.value),
            ProbeEntry("b1", "doc", "verified", capability=CapabilityName.STEP_COUNT.value),
            ProbeEntry(
                "b2",
                "doc",
                "failed",
                exception=long_exc,
                capability=CapabilityName.STEP_COUNT.value,
            ),
            ProbeEntry("c1", "doc", "verified", capability=CapabilityName.BLANK_SCREEN.value),
            ProbeEntry("c2", "doc", "not_run", capability=CapabilityName.BLANK_SCREEN.value),
            ProbeEntry("ignored", "doc", "verified", capability=""),
        ),
    )

    caps = to_capabilities(report)
    assert "" not in caps
    assert caps[CapabilityName.SLIDE_SELECTION.value].status is CapabilityStatus.SUPPORTED
    assert caps[CapabilityName.STEP_COUNT.value].status is CapabilityStatus.UNSUPPORTED
    assert len(caps[CapabilityName.STEP_COUNT.value].reason) == 160
    assert caps[CapabilityName.BLANK_SCREEN.value].status is CapabilityStatus.UNKNOWN


def test_empty_report_renders() -> None:
    report = ProbeReport(
        machine="DEV",
        powerpoint_version="none",
        timestamp_utc="2026-12-04T09:00:00Z",
        entries=(),
    )
    md = render_markdown(report)
    assert md.count("\nnone") >= 5
