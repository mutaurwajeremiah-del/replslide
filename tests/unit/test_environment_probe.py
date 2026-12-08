from __future__ import annotations

from typing import Optional

from contracts.view_states import EnvItem
from infrastructure.execution.environment_probe import (
    RegistryReader,
    detect_libreoffice,
    detect_powerpoint,
)

class FakeRegistryReader:
    """Provide deterministic registry responses."""

    def __init__(
        self,
        values: Optional[dict[tuple[str, str, str], str]] = None,
    ) -> None:
        self.values = values or {}

    def read(
        self,
        hive: str,
        key: str,
        value: str = "",
    ) -> Optional[str]:
        """Return the configured registry value."""
        return self.values.get((hive, key, value))

def test_powerpoint_detected() -> None:
    """PowerPoint version registration produces a found environment item."""
    reader = FakeRegistryReader(
        {
            (
                "HKCR",
                "PowerPoint.Application\\CurVer",
                "",
            ): "PowerPoint.Application.16"
        }
    )

    result = detect_powerpoint(reader)

    assert result.found is True
    assert result.version == "16"
    assert "PowerPoint 2016/2019/2021/365" in result.note

def test_powerpoint_absent() -> None:
    """Missing PowerPoint registration produces the prescribed guidance."""
    result = detect_powerpoint(FakeRegistryReader())

    assert result.found is False
    assert "Microsoft PowerPoint wasn't found." in result.note
    assert "animations won't play" in result.note

def test_powerpoint_unexpected_version() -> None:
    """Unknown registration formats do not produce fabricated versions."""
    reader = FakeRegistryReader(
        {
            (
                "HKCR",
                "PowerPoint.Application\\CurVer",
                "",
            ): "UnexpectedRegistration"
        }
    )

    result = detect_powerpoint(reader)

    assert result.found is False

def test_libreoffice_via_path() -> None:
    """LibreOffice is detected through PATH."""
    result = detect_libreoffice(
        which=lambda name: "/usr/bin/soffice",
        exists=lambda path: False,
    )

    assert result.found is True
    assert "/usr/bin/soffice" in result.note

def test_libreoffice_via_program_files() -> None:
    """LibreOffice is detected in its standard Windows directory."""
    expected = (
        r"C:\Program Files\LibreOffice\program\soffice.exe"
    )

    result = detect_libreoffice(
        which=lambda name: None,
        exists=lambda path: path == expected,
        env={
            "ProgramFiles": r"C:\Program Files",
            "ProgramFiles(x86)": r"C:\Program Files (x86)",
        },
    )

    assert result.found is True
    assert expected in result.note

def test_libreoffice_absent() -> None:
    """Missing LibreOffice produces an unavailable environment item."""
    result = detect_libreoffice(
        which=lambda name: None,
        exists=lambda path: False,
        env={},
    )

    assert result.found is False
    assert "wasn't found" in result.note

def test_qtpdf_detection(monkeypatch) -> None:
    """Qt PDF detection uses find_spec without importing Qt PDF."""
    import infrastructure.execution.environment_probe as probe

    monkeypatch.setattr(
        probe.importlib.util,
        "find_spec",
        lambda name: object() if name == "PySide6.QtPdf" else None,
    )

    assert probe.detect_qtpdf() is True

def test_qtpdf_missing(monkeypatch) -> None:
    """An unavailable Qt PDF module returns False."""
    import infrastructure.execution.environment_probe as probe

    monkeypatch.setattr(
        probe.importlib.util,
        "find_spec",
        lambda name: None,
    )

    assert probe.detect_qtpdf() is False

def test_qtpdf_import_error(monkeypatch) -> None:
    """Module discovery errors are handled safely."""
    import infrastructure.execution.environment_probe as probe

    def fail(name):
        raise ModuleNotFoundError(name)

    monkeypatch.setattr(
        probe.importlib.util,
        "find_spec",
        fail,
    )

    assert probe.detect_qtpdf() is False

def test_python_pptx_detection(monkeypatch) -> None:
    """python-pptx availability is checked through find_spec."""
    import infrastructure.execution.environment_probe as probe

    monkeypatch.setattr(
        probe.importlib.util,
        "find_spec",
        lambda name: object() if name == "pptx" else None,
    )

    assert probe.detect_python_pptx() is True

def test_python_pptx_missing(monkeypatch) -> None:
    """Missing python-pptx is reported without importing the package."""
    import infrastructure.execution.environment_probe as probe

    monkeypatch.setattr(
        probe.importlib.util,
        "find_spec",
        lambda name: None,
    )

    assert probe.detect_python_pptx() is False
