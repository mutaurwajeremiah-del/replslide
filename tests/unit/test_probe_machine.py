from __future__ import annotations

import json
from pathlib import Path

from infrastructure.execution.run_plan import (
    CompilerInfo,
    InterpreterInfo,
)
from infrastructure.execution.toolchain import ToolchainDetector
from tools.probe_machine import main

class FakeDetector:
    """Provide deterministic toolchain information without process calls."""

    def __init__(self) -> None:
        self.python_root = None
        self.python_calls = 0
        self.compiler_calls = 0

    def detect_python(self, *, project_root=None):
        """Return a scripted Python interpreter."""
        self.python_calls += 1
        self.python_root = project_root

        return [
            InterpreterInfo(
                path="/usr/bin/python3",
                version="3.12.3",
                source="configured",
                available=True,
            )
        ]

    def detect_c_compilers(self, *, configured=None):
        """Return a scripted GCC installation."""
        self.compiler_calls += 1

        return [
            CompilerInfo(
                kind="gcc",
                path="/usr/bin/gcc",
                version="13.2.0",
                available=True,
            )
        ]

    def environment_view(
        self,
        interpreters,
        compilers,
        *,
        powerpoint,
        libreoffice,
        qtpdf_available,
    ):
        """Return the real environment view assembled by the detector."""
        from infrastructure.execution.toolchain import ToolchainDetector

        return ToolchainDetector(
            is_windows=False
        ).environment_view(
            interpreters,
            compilers,
            powerpoint=powerpoint,
            libreoffice=libreoffice,
            qtpdf_available=qtpdf_available,
        )

def test_probe_machine_argument_parsing(monkeypatch, capsys) -> None:
    """CLI arguments are parsed without launching compiler probes."""
    import tools.probe_machine as probe

    monkeypatch.setattr(
        probe,
        "_dependency_available",
        lambda name: False,
    )
    monkeypatch.setattr(
        probe,
        "detect_powerpoint",
        lambda: __import__(
            "contracts.view_states",
            fromlist=["EnvItem"],
        ).EnvItem(found=False, note="Not found"),
    )
    monkeypatch.setattr(
        probe,
        "detect_libreoffice",
        lambda: __import__(
            "contracts.view_states",
            fromlist=["EnvItem"],
        ).EnvItem(found=False, note="Not found"),
    )
    monkeypatch.setattr(
        probe,
        "detect_qtpdf",
        lambda: False,
    )
    monkeypatch.setattr(
        probe,
        "detect_python_pptx",
        lambda: False,
    )

    detector = FakeDetector()
    root = Path("project")

    result = main(
        ["--project-root", str(root)],
        detector=detector,
    )

    captured = capsys.readouterr()

    assert result == 0
    assert detector.python_calls == 1
    assert detector.compiler_calls == 1
    assert detector.python_root == root
    assert "ENVIRONMENT REPORT" in captured.out
    assert "Python 3.12.3" in captured.out
    assert "gcc 13.2.0" in captured.out

def test_probe_machine_json(monkeypatch, capsys) -> None:
    """JSON mode emits a machine-readable environment report."""
    import tools.probe_machine as probe

    from contracts.view_states import EnvItem

    monkeypatch.setattr(
        probe,
        "_dependency_available",
        lambda name: name == "win32com",
    )
    monkeypatch.setattr(
        probe,
        "detect_powerpoint",
        lambda: EnvItem(found=True, version="16"),
    )
    monkeypatch.setattr(
        probe,
        "detect_libreoffice",
        lambda: EnvItem(found=True, version="24"),
    )
    monkeypatch.setattr(
        probe,
        "detect_qtpdf",
        lambda: True,
    )
    monkeypatch.setattr(
        probe,
        "detect_python_pptx",
        lambda: True,
    )

    detector = FakeDetector()

    result = main(
        ["--json"],
        detector=detector,
    )

    captured = capsys.readouterr()
    report = json.loads(captured.out)

    assert result == 0
    assert report["python_interpreters"][0]["version"] == "3.12.3"
    assert report["c_compilers"][0]["kind"] == "gcc"
    assert report["powerpoint"]["found"] is True
    assert report["libreoffice"]["found"] is True
    assert report["optional_dependencies"]["qt_pdf"] is True
    assert report["optional_dependencies"]["python_pptx"] is True
    assert report["optional_dependencies"]["win32com"] is True

def test_probe_machine_default_arguments(monkeypatch, capsys) -> None:
    """The CLI supports invocation without optional arguments."""
    import tools.probe_machine as probe

    from contracts.view_states import EnvItem

    monkeypatch.setattr(
        probe,
        "_dependency_available",
        lambda name: False,
    )
    monkeypatch.setattr(
        probe,
        "detect_powerpoint",
        lambda: EnvItem(),
    )
    monkeypatch.setattr(
        probe,
        "detect_libreoffice",
        lambda: EnvItem(),
    )
    monkeypatch.setattr(probe, "detect_qtpdf", lambda: False)
    monkeypatch.setattr(probe, "detect_python_pptx", lambda: False)

    result = main([], detector=FakeDetector())

    captured = capsys.readouterr()

    assert result == 0
    assert "ENVIRONMENT REPORT" in captured.out

def test_probe_machine_json_has_expected_sections(
    monkeypatch,
    capsys,
) -> None:
    """The JSON report retains all documented top-level sections."""
    import tools.probe_machine as probe

    from contracts.view_states import EnvItem

    monkeypatch.setattr(
        probe,
        "_dependency_available",
        lambda name: False,
    )
    monkeypatch.setattr(
        probe,
        "detect_powerpoint",
        lambda: EnvItem(),
    )
    monkeypatch.setattr(
        probe,
        "detect_libreoffice",
        lambda: EnvItem(),
    )
    monkeypatch.setattr(probe, "detect_qtpdf", lambda: False)
    monkeypatch.setattr(probe, "detect_python_pptx", lambda: False)

    main(["--json"], detector=FakeDetector())

    report = json.loads(capsys.readouterr().out)

    assert set(report) == {
        "platform",
        "python_interpreters",
        "c_compilers",
        "powerpoint",
        "libreoffice",
        "optional_dependencies",
    }
