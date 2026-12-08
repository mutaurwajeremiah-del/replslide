"""P1-8: C++17 as a first-class Benchmark language (detection, flags, mixed C/C++ runs, parsing)."""
from __future__ import annotations

import os
import random
import shutil
import sys
from pathlib import Path

import pytest

from application.benchmark_service import BenchmarkService, ImplementationSpec
from contracts.commands import BenchmarkSpec
from contracts.enums import Correctness
from contracts.errors import MissingDependencyError, ProcessExecutionError
from contracts.testing import FakeClock
from infrastructure.execution.diagnostics_parsers import parse_link_errors, summarise_build_failure
from infrastructure.execution.process_runner import ProcessImplementationRunner
from infrastructure.execution.run_plan import CompilerInfo, cpp_driver_name, derive_cpp_compiler
from infrastructure.execution.toolchain import ProbeResult, ToolchainDetector

GCC = CompilerInfo("gcc", "/opt/tc/bin/gcc", "13.2", True)
MSVC = CompilerInfo("msvc", r"C:\VS\cl.exe", "19.38", True, {"INCLUDE": "x"})


# ---------------------------------------------------------------- driver naming / detection

@pytest.mark.parametrize(
    "c_name, expected",
    [
        ("gcc", "g++"),
        ("gcc.exe", "g++.exe"),
        ("gcc-13", "g++-13"),
        ("x86_64-w64-mingw32-gcc.exe", "x86_64-w64-mingw32-g++.exe"),
        ("clang", "clang++"),
        ("clang-17", "clang++-17"),
        ("cc", "c++"),
        ("g++", None),
        ("cl.exe", None),
        ("tcc", None),
    ],
)
def test_cpp_driver_name(c_name: str, expected: str | None) -> None:
    assert cpp_driver_name(c_name) == expected


def test_derive_prefers_sibling_then_path_then_notes_missing() -> None:
    sib = derive_cpp_compiler(GCC, exists=lambda p: p.endswith("g++"))
    assert sib.path == str(Path("/opt/tc/bin/g++"))
    on_path = derive_cpp_compiler(GCC, exists=lambda _p: False, which=lambda n: f"/usr/bin/{n}")
    assert on_path.path == "/usr/bin/g++"
    missing = derive_cpp_compiler(GCC, exists=lambda _p: False, which=lambda _n: None)
    assert missing.path == GCC.path and "not found" in missing.note
    assert derive_cpp_compiler(MSVC) is MSVC


def _recording_probe(ok: bool, stderr: str = ""):
    calls: list[list[str]] = []

    def probe(argv, _timeout, _env, _cwd):
        calls.append(list(argv))
        return ProbeResult(ok, 0 if ok else 1, "", stderr)

    return probe, calls


def test_verify_cpp_compiler_gcc_uses_cpp17_flags() -> None:
    probe, calls = _recording_probe(True)
    det = ToolchainDetector(probe, exists=lambda p: p.endswith("g++"), which=lambda _n: None, is_windows=False)
    info = det.verify_cpp_compiler(GCC)
    assert info.available and info.path.endswith("g++")
    argv = calls[0]
    assert argv[0].endswith("g++")
    assert "-std=c++17" in argv and "-O2" in argv
    assert any(a.endswith("probe.cpp") for a in argv)


def test_verify_cpp_compiler_msvc_uses_std_cpp17_and_ehsc() -> None:
    probe, calls = _recording_probe(True)
    det = ToolchainDetector(probe, exists=lambda _p: False, which=lambda _n: None, is_windows=True)
    info = det.verify_cpp_compiler(MSVC)
    assert info.available
    assert {"/std:c++17", "/O2", "/EHsc"} <= set(calls[0])


def test_verify_cpp_compiler_failure_is_reported() -> None:
    probe, _ = _recording_probe(False, "g++: fatal error: cannot execute 'cc1plus'")
    det = ToolchainDetector(probe, exists=lambda _p: True, which=lambda _n: None, is_windows=False)
    info = det.verify_cpp_compiler(GCC)
    assert not info.available
    assert "cc1plus" in info.note


# ---------------------------------------------------------------- parsing

GPP_ERRORS = (
    "src/sort.cpp: In function 'int main()':\n"
    "src/sort.cpp:5:5: error: 'vec' was not declared in this scope; did you mean 'std::vector'?\n"
    "    5 |     vec.push_back(1);\n"
    "src/sort.cpp:7:12: warning: unused variable 'n' [-Wunused-variable]\n"
)


def test_summarise_cpp_compile_errors() -> None:
    headline, diags = summarise_build_failure(GPP_ERRORS, "gcc")
    assert headline.startswith("sort.cpp:5: 'vec' was not declared")
    assert [d.line for d in diags] == [5, 7]


def test_msvc_cpp_errors_parse() -> None:
    text = r"C:\p\src\sort.cpp(12,9): error C2065: 'vec': undeclared identifier"
    headline, diags = summarise_build_failure(text, "msvc")
    assert headline == "sort.cpp:12: 'vec': undeclared identifier"
    assert diags[0].code == "C2065"


def test_cpp_linked_with_c_driver_gets_hint() -> None:
    text = (
        "/usr/bin/ld: /tmp/cc1.o: in function `main':\n"
        "sort.cpp:(.text+0x1a): undefined reference to `std::cout'\n"
        "sort.cpp:(.text+0x2b): undefined reference to `std::cout'\n"
        "collect2: error: ld returned 1 exit status\n"
    )
    diags = parse_link_errors(text, "gcc")
    assert len(diags) == 1
    assert "install g++" in diags[0].message
    headline, _ = summarise_build_failure(text, "gcc")
    assert "undefined reference to 'std::cout'" in headline


def test_msvc_link_errors() -> None:
    diags = parse_link_errors("sort.obj : error LNK2019: unresolved external symbol foo", "msvc")
    assert diags and diags[0].code == "LNK2019"


# ---------------------------------------------------------------- runner (fake builds)

def _project(tmp_path: Path) -> Path:
    src = tmp_path / "src"
    src.mkdir()
    (src / "sort.c").write_text("int main(void){return 0;}\n", encoding="utf-8")
    (src / "sort.cpp").write_text("int main(){return 0;}\n", encoding="utf-8")
    return tmp_path


def _fake_build(calls: list[list[str]], *, fail_cpp: str = ""):
    def build(argv, _cwd, _env, _timeout):
        calls.append(list(argv))
        is_cpp = any(a.endswith(".cpp") for a in argv)
        if is_cpp and fail_cpp:
            return 1, "", fail_cpp
        out = argv[argv.index("-o") + 1]
        Path(out).write_bytes(b"")
        return 0, "", ""

    return build


def test_mixed_c_and_cpp_prepare_with_correct_drivers_and_flags(tmp_path: Path) -> None:
    root = _project(tmp_path)
    calls: list[list[str]] = []
    cpp = CompilerInfo("gcc", "/opt/tc/bin/g++", "13.2", True)
    runner = ProcessImplementationRunner(
        project_root=lambda: root,
        interpreter=lambda: None,
        compiler=lambda: GCC,
        cpp_compiler=lambda _c: cpp,
        build_process=_fake_build(calls),
    )
    c_prep = runner.prepare(ImplementationSpec(id="sort.c", path="src/sort.c", language="C"))
    cpp_prep = runner.prepare(ImplementationSpec(id="sort.cpp", path="src/sort.cpp", language="C++"))
    c_argv, cpp_argv = calls
    assert c_argv[0] == GCC.path and "-std=c17" in c_argv and "-O2" in c_argv
    assert cpp_argv[0] == cpp.path and "-std=c++17" in cpp_argv and "-O2" in cpp_argv
    assert "-std=c++17" in cpp_prep.flags and "-std=c17" in c_prep.flags
    assert c_prep.handle.executable != cpp_prep.handle.executable  # same stem, separate binaries


def test_cpp_build_failure_reports_headline_and_problems(tmp_path: Path) -> None:
    root = _project(tmp_path)
    calls: list[list[str]] = []
    problems: list[tuple[str, list]] = []
    runner = ProcessImplementationRunner(
        project_root=lambda: root,
        interpreter=lambda: None,
        compiler=lambda: GCC,
        cpp_compiler=lambda c: c,
        build_process=_fake_build(calls, fail_cpp=GPP_ERRORS),
        on_build_problems=lambda path, items: problems.append((path, items)),
    )
    with pytest.raises(ProcessExecutionError) as exc:
        runner.prepare(ImplementationSpec(id="sort.cpp", path="src/sort.cpp", language="C++"))
    assert "C++ build failed for 'src/sort.cpp': sort.cpp:5:" in exc.value.info.safe_message
    path, items = problems[0]
    assert path == "src/sort.cpp"
    assert items[0].line == 5 and items[0].file == "src/sort.cpp"


def test_unverified_cpp_compiler_raises_missing_dependency(tmp_path: Path) -> None:
    root = _project(tmp_path)
    runner = ProcessImplementationRunner(
        project_root=lambda: root,
        interpreter=lambda: None,
        compiler=lambda: GCC,
        cpp_compiler=lambda c: CompilerInfo(c.kind, c.path, c.version, False, note="no cc1plus"),
        build_process=_fake_build([]),
    )
    with pytest.raises(MissingDependencyError) as exc:
        runner.prepare(ImplementationSpec(id="sort.cpp", path="src/sort.cpp", language="C++"))
    assert exc.value.info.code == "NO_CPP_COMPILER"


# ---------------------------------------------------------------- real toolchain (skips if absent)

class _NullPublisher:
    def publish(self, _state: object) -> None:
        pass


@pytest.mark.requires_gcc
@pytest.mark.skipif(shutil.which("gcc") is None or shutil.which("g++") is None, reason="needs gcc and g++")
def test_real_mixed_c_cpp_benchmark_passes_correctness(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "sum.c").write_text(
        '#include <stdio.h>\nint main(void){long s=0;for(int i=0;i<1000;i++)s+=i;printf("%ld\\n",s);return 0;}\n',
        encoding="utf-8",
    )
    (src / "sum.cpp").write_text(
        '#include <iostream>\n#include <numeric>\n#include <vector>\n'
        "int main(){std::vector<long> v(1000);std::iota(v.begin(),v.end(),0L);"
        "std::cout<<std::accumulate(v.begin(),v.end(),0L)<<'\\n';}\n",
        encoding="utf-8",
    )
    det = ToolchainDetector()
    c = next(ci for ci in det.detect_c_compilers() if ci.kind == "gcc" and ci.available)
    runner = ProcessImplementationRunner(
        project_root=lambda: tmp_path,
        interpreter=lambda: None,
        compiler=lambda: c,
        cpp_compiler=det.verify_cpp_compiler,
    )
    svc = BenchmarkService(runner, rng=random.Random(1), clock=FakeClock(), publisher=_NullPublisher())
    impls = [
        ImplementationSpec(id="sum.c", path="src/sum.c", language="C"),
        ImplementationSpec(id="sum.cpp", path="src/sum.cpp", language="C++"),
    ]
    records = svc.run(BenchmarkSpec(implementations=("src/sum.c", "src/sum.cpp"), repetitions=2, warmups=0), impls, b"")
    assert [r.correctness for r in records] == [Correctness.PASSED, Correctness.PASSED], [r.notes for r in records]
    assert {r.language for r in records} == {"C", "C++"}
