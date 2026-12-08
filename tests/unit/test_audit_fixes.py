"""Regression tests for defects reported by the v1.0 functionality audits."""
from __future__ import annotations

from pathlib import Path

from domain.manifest_schema import validate
from domain.presentation_state import NavOutcome, NavSnapshot, classify_navigation
from infrastructure.analysis.completion_engine import _language_family
from infrastructure.execution.diagnostics_parsers import parse_gcc_clang, parse_python_traceback
from infrastructure.execution.output_pipeline import BatchThrottle
from infrastructure.execution.toolchain import ProbeResult, ToolchainDetector
from infrastructure.powerpoint.com_worker import classify_com_error
from application.presenter_timer import timer_display_seconds
from contracts.enums import StreamTag
from contracts.view_states import OutputLine


# --- CRIT-11: Previous on slide 1 in a static mode must not lock navigation -------


def test_static_previous_at_first_slide_is_boundary_not_no_response() -> None:
    before = NavSnapshot(slide=1, slide_count=5, click_index=None, click_count=None)
    after = NavSnapshot(slide=1, slide_count=5, click_index=None, click_count=None)
    assert classify_navigation("previous", before, after) is NavOutcome.UNCHANGED_AT_BOUNDARY


def test_static_next_at_last_slide_is_boundary_not_no_response() -> None:
    before = NavSnapshot(slide=5, slide_count=5, click_index=None, click_count=None)
    after = NavSnapshot(slide=5, slide_count=5, click_index=None, click_count=None)
    assert classify_navigation("next", before, after) is NavOutcome.UNCHANGED_AT_BOUNDARY


# --- CRIT-10: missing headers and indentation errors reach the Problems panel ------


def test_gcc_fatal_error_missing_header_is_parsed() -> None:
    out = "src/main.c:2:10: fatal error: missing.h: No such file or directory"
    diags = parse_gcc_clang(out)
    assert len(diags) == 1
    assert diags[0].file == "src/main.c"
    assert diags[0].line == 2
    assert "missing.h" in diags[0].message


def test_gcc_message_without_column_is_parsed() -> None:
    diags = parse_gcc_clang("main.c:7: error: expected ';'")
    assert len(diags) == 1
    assert diags[0].line == 7
    assert diags[0].col == 0


def test_python_indentation_error_is_parsed() -> None:
    tb = (
        '  File "C:\\p\\src\\app.py", line 3\n'
        "    print('x')\n"
        "IndentationError: unexpected indent\n"
    )
    diags = parse_python_traceback(tb)
    assert len(diags) == 1
    assert diags[0].line == 3
    assert diags[0].message.startswith("IndentationError")


def test_python_tab_error_is_parsed() -> None:
    tb = '  File "app.py", line 9\n    x = 1\nTabError: inconsistent use of tabs and spaces in indentation\n'
    diags = parse_python_traceback(tb)
    assert diags and diags[0].line == 9


# --- CRIT-07: linked references survive reload; C/C++ share references --------------


def _manifest_with_reference(path: str, link: bool) -> dict:
    return {
        "schema_version": 1,
        "project_id": "p1",
        "name": "Demo",
        "created_utc": "2026-01-01T00:00:00Z",
        "references": [{"path": path, "language": "c", "link": link}],
    }


def test_linked_reference_with_absolute_path_is_valid() -> None:
    problems = validate(_manifest_with_reference("C:/Lectures/ref/solution.c", True))
    assert not any("references[0].path" in p for p in problems)


def test_copied_reference_must_stay_inside_project() -> None:
    problems = validate(_manifest_with_reference("../outside/solution.c", False))
    assert any("references[0].path" in p for p in problems)


def test_c_and_cpp_share_a_language_family() -> None:
    assert _language_family("cpp") == _language_family("c") == "c"
    assert _language_family("python") == "python"


# --- CRIT-12: output queue is bounded -----------------------------------------------


def test_batch_throttle_queue_is_bounded() -> None:
    class _Clock:
        def monotonic(self) -> float:
            return 0.0

        def utc_now(self):  # pragma: no cover - unused
            raise NotImplementedError

    throttle = BatchThrottle(_Clock(), max_queue=10)
    throttle.add([OutputLine(i, StreamTag.STDOUT, "x") for i in range(1000)])
    assert len(throttle._queue) == 10


# --- CRIT-09: cl.exe has no --version but must still be detected --------------------


def test_msvc_detected_without_version_flag() -> None:
    install = r"C:\VS"
    cl = r"C:\VS\VC\Tools\bin\cl.exe"
    calls: list[list[str]] = []

    def probe(argv, timeout, env, cwd):
        calls.append(list(argv))
        name = Path(argv[0]).name.lower()
        if name == "vswhere.exe":
            return ProbeResult(True, 0, install + "\n", "")
        if name == "cmd.exe":
            return ProbeResult(True, 0, "=C:=C:\\work\nPath=C:\\VS\\VC\\Tools\\bin\nINCLUDE=C:\\inc\n", "")
        if argv == [cl]:
            return ProbeResult(False, 2, "", "Microsoft (R) C/C++ Optimizing Compiler Version 19.40 for x64\nusage: cl ...")
        if argv[-1] == "--version":
            return ProbeResult(False, 2, "", "cl : Command line warning D9002")
        return ProbeResult(True, 0, "", "")  # test compile

    detector = ToolchainDetector(
        probe,
        env={"ProgramFiles(x86)": r"C:\PF86"},
        exists=lambda p: p.lower().endswith(("vswhere.exe", "cl.exe")),
        which=lambda _name: None,
        is_windows=True,
    )
    found = [c for c in detector.detect_c_compilers() if c.kind == "msvc"]
    assert len(found) == 1
    assert "Microsoft" in found[0].version
    assert [cl, "--version"] not in calls
    assert "" not in found[0].env_overrides  # "=C:" pseudo-variable dropped
    assert all(not k.startswith("=") for k in found[0].env_overrides)


# --- C-01: E_ACCESSDENIED from PowerPoint gets its own code ----------------------


def test_com_access_denied_is_classified() -> None:
    class _ComError(Exception):
        hresult = -2147024891  # 0x80070005

    info = classify_com_error(_ComError("denied"))
    assert info.code == "COM_ACCESS_DENIED"


# --- S-04: countdown timer shows remaining time ------------------------------------


def test_countdown_timer_shows_remaining_time() -> None:
    class _Mode:
        value = "countdown"

    class _Timer:
        mode = _Mode()
        target_s = 60.0
        elapsed_s = 15.0

    assert timer_display_seconds(_Timer()) == 45.0


def test_elapsed_timer_shows_elapsed_time() -> None:
    class _Mode:
        value = "elapsed"

    class _Timer:
        mode = _Mode()
        target_s = None
        elapsed_s = 15.0

    assert timer_display_seconds(_Timer()) == 15.0
