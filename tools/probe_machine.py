from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Optional, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from infrastructure.execution.environment_probe import (
    detect_libreoffice,
    detect_powerpoint,
    detect_python_pptx,
    detect_qtpdf,
)
from infrastructure.execution.toolchain import ToolchainDetector

def _dependency_available(name: str) -> bool:
    """Check whether an optional dependency can be discovered."""
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False

def _build_report(
    detector: ToolchainDetector,
    project_root: Optional[Path],
) -> dict:
    """Collect the installed development environment information."""
    interpreters = detector.detect_python(
        project_root=project_root,
    )
    compilers = detector.detect_c_compilers()

    powerpoint = detect_powerpoint()
    libreoffice = detect_libreoffice()

    qtpdf_available = detect_qtpdf()
    python_pptx_available = detect_python_pptx()
    win32com_available = _dependency_available("win32com")

    environment = detector.environment_view(
        interpreters,
        compilers,
        powerpoint=powerpoint,
        libreoffice=libreoffice,
        qtpdf_available=qtpdf_available,
    )

    return {
        "platform": sys.platform,
        "python_interpreters": [
            {
                "path": item.path,
                "version": item.version,
                "source": item.source,
                "available": item.available,
                "note": item.note,
            }
            for item in interpreters
        ],
        "c_compilers": [
            {
                "kind": item.kind,
                "path": item.path,
                "version": item.version,
                "available": item.available,
                "note": item.note,
            }
            for item in compilers
        ],
        "powerpoint": {
            "found": environment.powerpoint.found,
            "version": environment.powerpoint.version,
            "note": environment.powerpoint.note,
        },
        "libreoffice": {
            "found": environment.libreoffice.found,
            "version": environment.libreoffice.version,
            "note": environment.libreoffice.note,
        },
        "optional_dependencies": {
            "qt_pdf": qtpdf_available,
            "python_pptx": python_pptx_available,
            "win32com": win32com_available,
        },
    }

def _format_report(report: dict) -> str:
    """Format the environment report as a readable text table."""
    lines = [
        "PRESENTATION WORKSPACE - ENVIRONMENT REPORT",
        "=" * 48,
        "",
        f"Platform: {report['platform']}",
        "",
        "PYTHON INTERPRETERS",
        "-" * 48,
    ]

    interpreters = report["python_interpreters"]

    if not interpreters:
        lines.append("Not found")
    else:
        for item in interpreters:
            status = "AVAILABLE" if item["available"] else "UNAVAILABLE"
            lines.extend(
                [
                    f"[{status}] Python {item['version']}",
                    f"  Source: {item['source']}",
                    f"  Path:   {item['path']}",
                ]
            )
            if item["note"]:
                lines.append(f"  Note:   {item['note']}")

    lines.extend(
        [
            "",
            "C COMPILERS",
            "-" * 48,
        ]
    )

    compilers = report["c_compilers"]

    if not compilers:
        lines.append("Not found")
    else:
        for item in compilers:
            status = "AVAILABLE" if item["available"] else "UNAVAILABLE"
            lines.extend(
                [
                    f"[{status}] {item['kind']} {item['version']}",
                    f"  Path: {item['path']}",
                ]
            )
            if item["note"]:
                lines.append(f"  Note: {item['note']}")

    lines.extend(
        [
            "",
            "PRESENTATION SOFTWARE",
            "-" * 48,
        ]
    )

    for name in ("powerpoint", "libreoffice"):
        item = report[name]
        status = "FOUND" if item["found"] else "NOT FOUND"
        version = item["version"]
        lines.append(
            f"{name.replace('_', ' ').title()}: "
            f"{status} {version}".rstrip()
        )
        if item["note"]:
            lines.append(f"  {item['note']}")

    lines.extend(
        [
            "",
            "OPTIONAL DEPENDENCIES",
            "-" * 48,
        ]
    )

    for name, available in report["optional_dependencies"].items():
        status = "AVAILABLE" if available else "NOT AVAILABLE"
        lines.append(
            f"{name.replace('_', ' ').title()}: {status}"
        )

    lines.extend(
        [
            "",
            "=" * 48,
            "Environment detection complete.",
        ]
    )

    return "\n".join(lines)

def main(
    argv: Optional[Sequence[str]] = None,
    detector: Optional[ToolchainDetector] = None,
) -> int:
    """Run the machine environment probe and print its report."""
    parser = argparse.ArgumentParser(
        description=(
            "Detect Python, C compilers and presentation dependencies."
        )
    )

    parser.add_argument(
        "--project-root",
        type=Path,
        default=None,
        help="Project directory used to detect its virtual environment.",
    )

    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the environment report as JSON.",
    )

    args = parser.parse_args(argv)

    active_detector = detector or ToolchainDetector()

    try:
        report = _build_report(
            active_detector,
            args.project_root,
        )

        output = (
            json.dumps(report, indent=2, ensure_ascii=False)
            if args.json
            else _format_report(report)
        )

        sys.stdout.write(output + "\n")

    except Exception as exc:
        import logging

        logging.getLogger(__name__).exception(
            "Environment detection failed: %s",
            exc,
        )
        sys.stdout.write(
            "Environment detection encountered an unexpected error.\n"
        )

    return 0

if __name__ == "__main__":
    raise SystemExit(main())
