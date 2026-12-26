"""Unit and service regression tests for ReplSlide 2.0.1 fixes (F3, F4, F10, F12, F14, F15, F16)."""
from __future__ import annotations

import logging
import shutil
import socket
import subprocess
import sys
import time
import tomllib
import zipfile
from pathlib import Path

import pytest

from application.ai_studio.consent import ConsentToken
from application.presentation_service import PresentationService
from contracts.enums import BackendMode, RunEnd, RunState
from contracts.errors import AppError, ComBackendError
from contracts.ports import StatePublisher
from contracts.testing import FakeClock, FakeScheduler
from domain.language_profile import starter_template
from domain.presentation_state import NavSnapshot
from infrastructure.ai_studio import image_gen, media_search, provider_http, source_search
from infrastructure.ai_studio.secrets_store import MemorySecretStore
from infrastructure.execution.run_plan import CompilerInfo, build_c_compile_plan, build_cpp_compile_plan
from infrastructure.execution.run_state import RunStateMachine, describe_crash_code
from infrastructure.persistence.atomic_file_store import AtomicFileStore
from infrastructure.persistence.project_archive import export_project
from infrastructure.powerpoint.fake_backend import FakePresentationBackend
from theme.tokens import ACCENT_NAMES, ThemeTokens, contrast_ratio

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# F3: Unbuffered stdout start-up hook for interactive C/C++ Run builds
# ---------------------------------------------------------------------------


def test_f3_compile_plans_attach_unbuffered_stub_only_when_interactive(tmp_path: Path) -> None:
    src_c = tmp_path / "main.c"
    src_cpp = tmp_path / "main.cpp"
    src_c.write_text("int main(void){return 0;}\n", encoding="utf-8")
    src_cpp.write_text("int main(){return 0;}\n", encoding="utf-8")
    out_exe = tmp_path / ".build" / "app.exe"

    for kind, exe in (("gcc", "gcc"), ("clang", "clang"), ("msvc", "cl.exe")):
        cc = CompilerInfo(kind=kind, path=exe, version="1.0", available=True)
        plan = build_c_compile_plan(cc, src_c, out_exe, cwd=tmp_path, unbuffered_stdout=True)
        assert any(a.endswith("_replslide_unbuf.c") for a in plan.args), (kind, plan.args)

        cpp_plan = build_cpp_compile_plan(cc, src_cpp, out_exe, cwd=tmp_path, unbuffered_stdout=True)
        assert any(a.endswith("_replslide_unbuf.cpp") for a in cpp_plan.args), (kind, cpp_plan.args)

        bench_plan = build_c_compile_plan(cc, src_c, out_exe, cwd=tmp_path, benchmark=True, unbuffered_stdout=True)
        assert not any("_replslide_unbuf" in a for a in bench_plan.args), (kind, bench_plan.args)

    _fname, starter = starter_template("c")
    assert "setvbuf" not in starter


@pytest.mark.requires_gcc
def test_f3_gcc_prompt_before_scanf_and_output_before_segfault(tmp_path: Path) -> None:
    gcc = shutil.which("gcc")
    if gcc is None:
        pytest.skip("gcc not on PATH")
    cc = CompilerInfo(kind="gcc", path=gcc, version="14", available=True)

    # 1) Prompt appears BEFORE scanf input is sent
    prompt_c = tmp_path / "prompt.c"
    prompt_c.write_text(
        '#include <stdio.h>\n'
        'int main(void) {\n'
        '    int a = 0;\n'
        '    printf("Name: ");\n'
        '    if (scanf("%d", &a) != 1) return 1;\n'
        '    printf("val=%d\\n", a);\n'
        '    return 0;\n'
        '}\n',
        encoding="utf-8",
    )
    prompt_exe = tmp_path / ".build" / "prompt.exe"
    plan = build_c_compile_plan(cc, prompt_c, prompt_exe, cwd=tmp_path, unbuffered_stdout=True)
    subprocess.run([plan.executable, *plan.args], cwd=plan.cwd, check=True, timeout=30)

    proc = subprocess.Popen(
        [str(prompt_exe)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert proc.stdout is not None and proc.stdin is not None
        seen = b""
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and b"Name: " not in seen:
            chunk = proc.stdout.read(1)
            if not chunk:
                break
            seen += chunk
        assert b"Name: " in seen, f"Prompt did not arrive while waiting for scanf: {seen!r}"
        proc.stdin.write(b"42\n")
        proc.stdin.flush()
        rest, _ = proc.communicate(timeout=5)
        assert b"val=42" in rest
    finally:
        if proc.poll() is None:
            proc.kill()

    # 2) Output printed just before segfault is not lost
    crash_c = tmp_path / "crash.c"
    crash_c.write_text(
        '#include <stdio.h>\n'
        'int main(void) {\n'
        '    volatile int *p = 0;\n'
        '    printf("before_crash\\n");\n'
        '    *p = 1;\n'
        '    return 0;\n'
        '}\n',
        encoding="utf-8",
    )
    crash_exe = tmp_path / ".build" / "crash.exe"
    plan2 = build_c_compile_plan(cc, crash_c, crash_exe, cwd=tmp_path, unbuffered_stdout=True)
    subprocess.run([plan2.executable, *plan2.args], cwd=plan2.cwd, check=True, timeout=30)
    run_kw: dict = {"capture_output": True, "text": True, "timeout": 10}
    if sys.platform == "win32":
        import ctypes

        old_mode = ctypes.windll.kernel32.SetErrorMode(0x0003)
        run_kw["creationflags"] = 0x08000000
        try:
            res = subprocess.run([str(crash_exe)], **run_kw)
        finally:
            ctypes.windll.kernel32.SetErrorMode(old_mode)
    else:
        res = subprocess.run([str(crash_exe)], **run_kw)
    assert res.returncode != 0
    assert "before_crash" in res.stdout


# ---------------------------------------------------------------------------
# F4: Plain-English crash messages
# ---------------------------------------------------------------------------


def test_f4_crash_exit_codes_produce_plain_messages() -> None:
    clock = FakeClock()

    def _run_exit(code: int, *, crashed: bool = True, stderr: str = "") -> str:
        sm = RunStateMachine(clock)
        from infrastructure.execution.run_plan import RunPlan
        from contracts.enums import InputPolicy
        from contracts.view_states import ToolchainInfo

        plan = RunPlan(
            executable="a.exe",
            args=(),
            cwd=".",
            env_overrides={},
            stdin_policy=InputPolicy.NONE,
            timeout_s=10.0,
        )
        sm.begin_run("r1", plan, ToolchainInfo())
        return sm.process_exited(code, crashed=crashed, stderr=stderr).message

    seg = _run_exit(3221225477)
    assert "memory access violation" in seg.lower() and "3221225477" in seg
    seg_signed = _run_exit(-1073741819)
    assert "memory access violation" in seg_signed.lower() and "-1073741819" in seg_signed

    sof = _run_exit(3221225725)
    assert "stack overflow" in sof.lower() and "3221225725" in sof

    div0 = _run_exit(3221225620)
    assert "divide by zero" in div0.lower() and "3221225620" in div0

    fastfail = _run_exit(0xC0000409)
    assert "abort" in fastfail.lower() and str(0xC0000409) in fastfail

    exc_msg = _run_exit(3, crashed=False, stderr="terminate called after throwing an instance of 'std::runtime_error'\n")
    assert "uncaught c++ exception" in exc_msg.lower() and "3" in exc_msg

    normal3 = _run_exit(3, crashed=False, stderr="")
    assert normal3 == "The program exited with code 3."
    assert describe_crash_code(-1) is None


# ---------------------------------------------------------------------------
# F10: Token contrast checks cover accent & on-accent pairs in light & dark
# ---------------------------------------------------------------------------


def test_f10_design_tokens_contrast_and_validator() -> None:
    tokens = ThemeTokens.load(REPO_ROOT / "design" / "design_tokens.json")
    assert tokens.validate_contrast() == []
    for mode in ("light", "dark"):
        for accent in ACCENT_NAMES:
            c, which = tokens.colors(mode, accent=accent), (mode, accent)
            for fill in ("accent", "accent-hover"):
                assert contrast_ratio(c["on-accent"], c[fill]) >= 4.5, which
            # Links are the only accent-coloured words, and they lie on these.
            for paper in ("chrome-bg", "bg", "surface"):
                assert contrast_ratio(c["accent"], c[paper]) >= 4.5, (*which, paper)
            # Selected and pressed rows carry plain text; the accent is only an edge or a tick there.
            for paper in ("surface-active", "accent-subtle"):
                assert contrast_ratio(c["text"], c[paper]) >= 4.5, (*which, paper)
                assert contrast_ratio(c["accent"], c[paper]) >= 3.0, (*which, paper)


# ---------------------------------------------------------------------------
# F12: Split connect timeout (~10s) and friendly offline error wording
# ---------------------------------------------------------------------------


def test_f12_split_connect_timeout_and_friendly_network_errors(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen_timeouts: list[float] = []

    def fake_getaddrinfo(host, port, *a, **k):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.255.255.1", int(port or 443)))]

    def fake_connect(self, addr):
        t = self.gettimeout()
        seen_timeouts.append(float(t if t is not None else 999.0))
        raise socket.timeout("timed out")

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", fake_connect)

    secrets = MemorySecretStore({"gemini_api_key": "fake-key", "pollinations_api_key": "fake-key"})
    gem = provider_http.GeminiProvider(secrets=secrets)
    tok = ConsentToken("d", "gemini", True)

    with pytest.raises(AppError) as e1:
        gem.generate_structured(system_prompt="s", user_prompt="u", consent_token=tok, timeout_s=120.0)
    assert "No internet connection" in e1.value.info.safe_message
    assert "getaddrinfo" not in e1.value.info.safe_message

    with pytest.raises(AppError) as e2:
        media_search.search_commons("binary search", timeout_s=20.0)
    assert "No internet connection" in e2.value.info.safe_message

    with pytest.raises(AppError) as e3:
        source_search.search_sources("binary search", timeout_s=20.0)
    assert "No internet connection" in e3.value.info.safe_message

    with pytest.raises(AppError) as e4:
        image_gen.generate_image("pollinations", "a stack", secrets=secrets, consent_token=ConsentToken("d", "pollinations", True))
    assert "No internet connection" in e4.value.info.safe_message

    assert len(seen_timeouts) >= 4
    assert all(t <= 10.0 for t in seen_timeouts), seen_timeouts

    # Also check raw DNS error formatting
    def fake_dns_fail(host, *a, **k):
        raise socket.gaierror(11001, "getaddrinfo failed")

    monkeypatch.setattr(socket, "getaddrinfo", fake_dns_fail)
    with pytest.raises(AppError) as e5:
        media_search.search_commons("trees", timeout_s=20.0)
    assert "No internet connection" in e5.value.info.safe_message
    assert "11001" not in e5.value.info.safe_message
    assert "getaddrinfo" not in e5.value.info.safe_message


# ---------------------------------------------------------------------------
# F14: Backups stay in .pw/backups/ instead of polluting src/ or exports
# ---------------------------------------------------------------------------


def test_f14_backups_stay_in_pw_backups_and_excluded_from_export(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "project.pw.json").write_text('{"schema_version": 1, "name": "Demo", "language": "c"}\n', encoding="utf-8")
    store = AtomicFileStore(proj, backup_dir=".pw/backups")
    store.write_text("src/main.c", "int v = 1;\n", keep_backup=True)
    store.write_text("src/main.c", "int v = 2;\n", keep_backup=True)

    assert not (proj / "src" / "main.c.bak").exists()
    assert list((proj / "src").glob("*.bak")) == []
    assert (proj / ".pw" / "backups" / "src" / "main.c.bak").is_file()
    assert store.read_text("src/main.c") == "int v = 2;\n"

    # Corrupt primary -> recovers from .pw/backups/src/main.c.bak
    (proj / "src" / "main.c").write_bytes(b"\xff\xfe\xfd")
    text, used_backup = store.read_text_or_backup("src/main.c")
    assert used_backup is True and text == "int v = 1;\n"

    # Archive export excludes .pw/backups and any stray .bak
    (proj / "src" / "stray.c.bak").write_text("old", encoding="utf-8")
    zip_path = tmp_path / "export.zip"
    export_project(proj, zip_path)
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()
    assert all(not n.endswith(".bak") for n in names), names
    assert all(not n.startswith(".pw/backups") for n in names), names


# ---------------------------------------------------------------------------
# F15: PowerPoint busy logged once per busy period
# ---------------------------------------------------------------------------


class _BusyBackend(FakePresentationBackend):
    def __init__(self, busy_polls: int = 10) -> None:
        super().__init__(mode=BackendMode.COM_LIVE)
        self.busy_polls = busy_polls
        self.calls = 0

    def read_state(self) -> NavSnapshot:
        self.calls += 1
        if self.calls <= self.busy_polls:
            raise ComBackendError("COM_BUSY", "busy", "retry", detail="Call rejected by callee.")
        return super().read_state()


class _NullPub(StatePublisher):
    def publish(self, state: object) -> None:
        return None


def test_f15_powerpoint_busy_logs_once_per_busy_period(caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    deck = tmp_path / "lesson.pptx"
    deck.write_bytes(b"PK")
    clock = FakeClock()
    sched = FakeScheduler(clock)
    backend = _BusyBackend(busy_polls=10)
    svc = PresentationService(
        backend=backend,
        clock=clock,
        scheduler=sched,
        publisher=_NullPub(),
    )
    svc.open_deck(deck)
    svc.start_show()

    with caplog.at_level(logging.INFO, logger="application.presentation_service"):
        caplog.clear()
        for _ in range(10):
            svc.reconcile_tick()
        busy_logs = [r for r in caplog.records if "PowerPoint busy" in r.getMessage()]
        assert len(busy_logs) == 1
        svc.reconcile_tick()  # healthy poll ends busy period
        recovered_logs = [r for r in caplog.records if "PowerPoint responded again" in r.getMessage()]
        assert len(recovered_logs) == 1


# ---------------------------------------------------------------------------
# F16: py-spy added to dev optional dependencies
# ---------------------------------------------------------------------------


def test_f16_pyproject_dev_contains_py_spy() -> None:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dev = data["project"]["optional-dependencies"]["dev"]
    assert any(dep.lower().startswith("py-spy") for dep in dev), dev
