from __future__ import annotations

# NOTE: Uses importlib.import_module for optional PySide6/Qt version inspection to keep core/ free of static Qt imports (Rule 4 vs. section 3.2).

import importlib
import platform
from typing import Mapping, Optional, Sequence

from contracts.view_states import Capability, EnvironmentViewState
from core.logging_config import redact

_MAX_LOG_LINES: int = 200


def collect_versions(app_version: str = "dev") -> dict[str, str]:
    """Collect safe runtime version strings without reading environment variables."""
    versions: dict[str, str] = {
        "app": app_version,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "windows_build": platform.version(),
    }
    try:
        pyside6 = importlib.import_module("PySide6")
        qt_core = importlib.import_module("PySide6.QtCore")
    except ImportError:
        return versions

    versions["pyside6"] = str(getattr(pyside6, "__version__", "unknown"))
    qversion = getattr(qt_core, "qVersion", None)
    if callable(qversion):
        versions["qt"] = str(qversion())
    return versions


def build_report(
    *,
    versions: Mapping[str, str],
    environment: Optional[EnvironmentViewState] = None,
    capabilities: Optional[Mapping[str, Capability]] = None,
    probe_summary: str = "",
    recent_error_codes: Sequence[str] = (),
    log_lines: Sequence[str] = (),
    user_profile: Optional[str] = None,
) -> str:
    """Build a redacted Markdown diagnostic report suitable for clipboard export."""
    sections: list[str] = []

    if versions:
        lines = ["## Versions"]
        for key, value in versions.items():
            lines.append(f"- {key}: {value}")
        sections.append("\n".join(lines))

    if environment is not None:
        env_lines = [
            "## Environment",
            f"- PowerPoint: found={environment.powerpoint.found}"
            + (f" ({environment.powerpoint.version})" if environment.powerpoint.version else "")
            + (f" - {environment.powerpoint.note}" if environment.powerpoint.note else ""),
            f"- Python: found={environment.python.found}"
            + (f" ({environment.python.version})" if environment.python.version else "")
            + (f" [{environment.python.path}]" if environment.python.path else "")
            + (f" - {environment.python.note}" if environment.python.note else ""),
            f"- C Compiler: found={environment.c_compiler.found}"
            + (f" ({environment.c_compiler.name} {environment.c_compiler.version})".replace(" )", ")") if environment.c_compiler.name or environment.c_compiler.version else "")
            + (f" [{environment.c_compiler.path}]" if environment.c_compiler.path else "")
            + (f" - {environment.c_compiler.note}" if environment.c_compiler.note else ""),
            f"- LibreOffice: found={environment.libreoffice.found}"
            + (f" ({environment.libreoffice.version})" if environment.libreoffice.version else "")
            + (f" - {environment.libreoffice.note}" if environment.libreoffice.note else ""),
            f"- QtPdf available: {environment.qtpdf_available}",
        ]
        sections.append("\n".join(env_lines))

    if capabilities:
        cap_lines = ["## Capabilities"]
        for name, cap in capabilities.items():
            suffix = f" ({cap.reason})" if cap.reason else ""
            cap_lines.append(f"- {name}: {cap.status.value}{suffix}")
        sections.append("\n".join(cap_lines))

    if probe_summary.strip():
        sections.append(f"## Probe summary\n{probe_summary.strip()}")

    if recent_error_codes:
        err_lines = ["## Recent error codes"]
        for code in recent_error_codes:
            err_lines.append(f"- {code}")
        sections.append("\n".join(err_lines))

    if log_lines:
        capped = list(log_lines[-_MAX_LOG_LINES:])
        body = "\n".join(capped)
        sections.append(f"## Last log lines\n```text\n{body}\n```")

    raw_report = "\n\n".join(sections) + ("\n" if sections else "")
    return redact(raw_report, user_profile=user_profile)
