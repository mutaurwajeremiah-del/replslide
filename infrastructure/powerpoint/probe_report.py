from __future__ import annotations

# NOTE: Entries with basis="recall" are never listed under Verified and never promote a capability to SUPPORTED.
from dataclasses import dataclass
from typing import Tuple

from contracts.enums import CapabilityStatus
from contracts.view_states import Capability

_UNVERIFIED_REASON = "Not verified on this machine"
_MAX_REASON_LEN = 160


@dataclass(frozen=True)
class ProbeEntry:
    """Single probe check result recorded during capability discovery."""

    name: str
    basis: str
    status: str
    exception: str = ""
    observed: str = ""
    capability: str = ""


@dataclass(frozen=True)
class ProbeReport:
    """Complete capability probe report for a target machine and PowerPoint build."""

    machine: str
    powerpoint_version: str
    timestamp_utc: str
    entries: Tuple[ProbeEntry, ...]
    fixtures_run: Tuple[str, ...] = ()
    cleanup_result: str = ""


def _render_bullets(lines: list[str]) -> str:
    if not lines:
        return "none"
    return "\n".join(f"- {line}" for line in lines)


def render_markdown(report: ProbeReport) -> str:
    """Render a ProbeReport into structured Markdown with exact failure details."""
    verified: list[str] = []
    failed: list[str] = []
    assumed: list[str] = []
    unresolved: list[str] = []

    for entry in report.entries:
        if entry.status == "failed":
            failed.append(f"{entry.name} - {entry.exception}" if entry.exception else entry.name)
        elif entry.basis == "recall":
            # Recalled assumptions are never listed under Verified even if status says verified.
            assumed.append(entry.name)
        elif entry.status == "verified":
            verified.append(f"{entry.name} - {entry.observed}" if entry.observed else entry.name)
        else:
            unresolved.append(entry.name)

    fixtures = list(report.fixtures_run)
    cleanup = report.cleanup_result.strip() if report.cleanup_result.strip() else "none"

    sections = [
        "# PowerPoint capability probe",
        f"Machine: {report.machine} | PowerPoint: {report.powerpoint_version} | Timestamp (UTC): {report.timestamp_utc}",
        f"## Verified\n{_render_bullets(verified)}",
        f"## Failed (exact exceptions)\n{_render_bullets(failed)}",
        f"## Assumed (recalled, not run)\n{_render_bullets(assumed)}",
        f"## Unresolved\n{_render_bullets(unresolved)}",
        f"## Fixtures run\n{_render_bullets(fixtures)}",
        f"## Cleanup\n{cleanup}",
    ]
    return "\n\n".join(sections) + "\n"


def to_capabilities(report: ProbeReport) -> "dict[str, Capability]":
    """Derive a capability map from probe entries, requiring every entry to pass."""
    grouped: dict[str, list[ProbeEntry]] = {}
    for entry in report.entries:
        if not entry.capability:
            continue
        grouped.setdefault(entry.capability, []).append(entry)

    result: dict[str, Capability] = {}
    for cap_name, entries in grouped.items():
        failed_entries = [e for e in entries if e.status == "failed"]
        if failed_entries:
            reason = failed_entries[0].exception[:_MAX_REASON_LEN]
            result[cap_name] = Capability(CapabilityStatus.UNSUPPORTED, reason=reason)
        elif all(e.status == "verified" and e.basis != "recall" for e in entries):
            result[cap_name] = Capability(CapabilityStatus.SUPPORTED, reason="")
        else:
            result[cap_name] = Capability(CapabilityStatus.UNKNOWN, reason=_UNVERIFIED_REASON)
    return result
