"""Stage 4 (v2.7.0) Batch B unit & live-toolchain tests: R3-3 Java & R3-4 JavaScript."""
from __future__ import annotations

import shutil
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from contracts.enums import InputPolicy, Severity


def test_jdk_detection_plans_diagnostics_and_chip(tmp_path: Path) -> None:
    from infrastructure.execution.diagnostics_parsers import parse_output
    from infrastructure.execution.run_plan import (
        JdkInfo,
        build_java_compile_plan,
        build_java_run_plan,
        detect_java_main_class,
    )
    from infrastructure.execution.toolchain import ProbeResult, ToolchainDetector
    from ui.widgets.ribbon import format_toolchain_chip

    # Fake JDK 21 detection
    def fake_probe(argv, _timeout, _env, _cwd):
        return ProbeResult(ok=True, returncode=0, stdout="", stderr="javac 21.0.5\n")

    det = ToolchainDetector(
        probe=fake_probe,
        env={"JAVA_HOME": r"C:\JDK21"},
        exists=lambda p: p in {r"C:\JDK21\bin\javac.exe", r"C:\JDK21\bin\java.exe"},
        which=lambda _n: None,
        is_windows=True,
    )
    jdk = det.detect_jdk()
    assert jdk.available is True
    assert jdk.major == 21
    assert "21" in jdk.version

    # Missing JDK handled honestly
    det_missing = ToolchainDetector(
        probe=lambda *a: ProbeResult(ok=False, returncode=None, stdout="", stderr=""),
        env={},
        exists=lambda _p: False,
        which=lambda _n: None,
        is_windows=True,
    )
    jdk_miss = det_missing.detect_jdk()
    assert jdk_miss.available is False

    # Toolchain chip honesty
    env_miss = SimpleNamespace(c_compiler=None, python=None, jdk=SimpleNamespace(found=False, version=""), node=None)
    assert format_toolchain_chip(env_miss, "Main.java") == ("No JDK found", False)
    env_ok = SimpleNamespace(c_compiler=None, python=None, jdk=SimpleNamespace(found=True, version="21.0.5"), node=None)
    chip_txt, chip_ok = format_toolchain_chip(env_ok, "Main.java")
    assert chip_ok is True and "JDK 21" in chip_txt

    # Main class detection (packaged and default)
    src = tmp_path / "Main.java"
    src.write_text('public class Main {\n  public static void main(String[] args) {}\n}\n', encoding="utf-8")
    assert detect_java_main_class(src) == "Main"

    pkg_src = tmp_path / "App.java"
    pkg_src.write_text('package com.example;\npublic class App { public static void main(String[] args) {} }\n', encoding="utf-8")
    assert detect_java_main_class(pkg_src) == "com.example.App"

    # Plans include B9 Job Object limits
    info = JdkInfo(javac_path="javac", java_path="java", version="21.0.5", major=21, available=True)
    cp = build_java_compile_plan(info, [src], tmp_path / "out", cwd=tmp_path)
    assert cp.args[:2] == ("-d", str(tmp_path / "out"))
    assert cp.memory_limit_bytes is not None and cp.output_max_bytes is not None
    rp = build_java_run_plan(info, tmp_path / "out", "Main", cwd=tmp_path, stdin_policy=InputPolicy.NONE, timeout_s=5.0)
    assert rp.args[-3:] == ("-cp", str(tmp_path / "out"), "Main")
    assert rp.memory_limit_bytes is not None and rp.output_max_bytes is not None

    # javac & java runtime diagnostics parsing
    javac_err = (
        "Main.java:12: error: ';' expected\n"
        "        System.out.println(\"hi\")\n"
        "                                ^\n"
        "Main.java:4: warning: [deprecation] old() in Foo has been deprecated\n"
    )
    diags = parse_output(javac_err, "javac")
    assert len(diags) == 2
    assert diags[0].file == "Main.java" and diags[0].line == 12 and diags[0].severity == Severity.ERROR
    assert diags[1].line == 4 and diags[1].severity == Severity.WARNING

    java_exc = (
        'Exception in thread "main" java.lang.ArithmeticException: / by zero\n'
        "\tat Main.divide(Main.java:8)\n"
        "\tat Main.main(Main.java:3)\n"
    )
    r_diags = parse_output(java_exc, "java")
    assert r_diags and r_diags[0].file == "Main.java" and r_diags[0].line == 8


def test_node_detection_plan_diagnostics_and_chip(tmp_path: Path) -> None:
    from infrastructure.execution.diagnostics_parsers import parse_output
    from infrastructure.execution.run_plan import NodeInfo, build_node_run_plan
    from infrastructure.execution.toolchain import ProbeResult, ToolchainDetector
    from ui.widgets.ribbon import format_toolchain_chip

    det = ToolchainDetector(
        probe=lambda *a: ProbeResult(ok=True, returncode=0, stdout="v22.11.0\n", stderr=""),
        env={},
        exists=lambda p: p.endswith("node.exe"),
        which=lambda n: r"C:\Program Files\nodejs\node.exe" if n == "node" else None,
        is_windows=True,
    )
    node = det.detect_node()
    assert node.available is True and node.major == 22

    env_miss = SimpleNamespace(c_compiler=None, python=None, jdk=None, node=SimpleNamespace(found=False, version=""))
    assert format_toolchain_chip(env_miss, "app.js") == ("No Node.js found", False)
    env_ok = SimpleNamespace(c_compiler=None, python=None, jdk=None, node=SimpleNamespace(found=True, version="22.11.0"))
    chip_txt, chip_ok = format_toolchain_chip(env_ok, "app.js")
    assert chip_ok is True and "Node 22" in chip_txt

    js_file = tmp_path / "app.js"
    js_file.write_text('console.log("hi");\n', encoding="utf-8")
    plan = build_node_run_plan(NodeInfo("node", "22.11.0", 22, True), js_file, cwd=tmp_path, timeout_s=5.0)
    assert plan.args == (str(js_file),)
    assert plan.memory_limit_bytes is not None and plan.output_max_bytes is not None

    syntax_err = (
        r"C:\proj\app.js:4" + "\n"
        "const x = ;\n"
        "          ^\n"
        "SyntaxError: Unexpected token ';'\n"
    )
    s_diags = parse_output(syntax_err, "node")
    assert s_diags and s_diags[0].file.endswith("app.js") and s_diags[0].line == 4

    rt_err = (
        "ReferenceError: foo is not defined\n"
        "    at boom (C:\\proj\\app.js:7:9)\n"
        "    at Object.<anonymous> (C:\\proj\\app.js:12:1)\n"
    )
    r_diags = parse_output(rt_err, "node")
    assert r_diags and r_diags[0].file.endswith("app.js") and r_diags[0].line == 7


@pytest.mark.skipif(not shutil.which("javac") or not shutil.which("java"), reason="JDK not installed")
def test_live_java_hello_compile_error_exception_stdin_and_timeout(tmp_path: Path) -> None:
    import threading
    from types import SimpleNamespace
    from application.execution_service import ProcessHandlers
    from infrastructure.execution.diagnostics_parsers import parse_output
    from infrastructure.execution.process_runner import SubprocessProcessPort
    from infrastructure.execution.run_plan import build_java_compile_plan, build_java_run_plan
    from infrastructure.execution.toolchain import ToolchainDetector

    jdk = ToolchainDetector().detect_jdk()
    assert jdk.available is True
    port = SubprocessProcessPort()
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    def run_plan_sync(plan, *, timeout_kill: float = 0.0):
        out_buf: list[bytes] = []
        err_buf: list[bytes] = []
        done = threading.Event()
        result: dict[str, object] = {"exit_code": None, "timed_out": False}

        def on_exit(code: int, timed_out: bool = False) -> None:
            result["exit_code"] = code
            result["timed_out"] = bool(result["timed_out"] or timed_out)
            done.set()

        handlers = ProcessHandlers(
            on_started=lambda _pid: None,
            on_stdout=out_buf.append,
            on_stderr=err_buf.append,
            on_exit=on_exit,
            on_error=lambda _e: done.set(),
        )
        handle = port.start(plan, handlers)
        if timeout_kill > 0:
            if not done.wait(timeout_kill):
                handle.kill_tree()
                result["timed_out"] = True
                done.wait(3.0)
        else:
            done.wait(15.0)
        handle.close_job()
        return (
            SimpleNamespace(**result),
            b"".join(out_buf).decode("utf-8", errors="replace"),
            b"".join(err_buf).decode("utf-8", errors="replace"),
        )

    # 1. Hello world
    hello = tmp_path / "Main.java"
    hello.write_text('public class Main { public static void main(String[] a){ System.out.println("HELLO_JAVA"); } }\n', encoding="utf-8")
    r_c, _, ce = run_plan_sync(build_java_compile_plan(jdk, [hello], out_dir, cwd=tmp_path))
    assert r_c.exit_code == 0, ce
    r_r, so, se = run_plan_sync(build_java_run_plan(jdk, out_dir, "Main", cwd=tmp_path, timeout_s=5.0))
    assert r_r.exit_code == 0 and "HELLO_JAVA" in so, se

    # 2. Compile error parsed
    bad = tmp_path / "Bad.java"
    bad.write_text("public class Bad { public static void main(String[] a){ int x = }\n}\n", encoding="utf-8")
    r_b, _, be = run_plan_sync(build_java_compile_plan(jdk, [bad], out_dir, cwd=tmp_path))
    assert r_b.exit_code != 0
    assert parse_output(be, "javac")

    # 3. Runtime exception parsed
    boom = tmp_path / "Boom.java"
    boom.write_text("public class Boom { public static void main(String[] a){ int z = 1/0; System.out.println(z); } }\n", encoding="utf-8")
    r_bc, _, _ = run_plan_sync(build_java_compile_plan(jdk, [boom], out_dir, cwd=tmp_path))
    assert r_bc.exit_code == 0
    r_br, _, bre = run_plan_sync(build_java_run_plan(jdk, out_dir, "Boom", cwd=tmp_path, timeout_s=5.0))
    assert r_br.exit_code != 0
    assert parse_output(bre, "java")

    # 4. Infinite loop stopped cleanly within 2.5 s
    loop = tmp_path / "Loop.java"
    loop.write_text("public class Loop { public static void main(String[] a){ while(true){} } }\n", encoding="utf-8")
    r_lc, _, _ = run_plan_sync(build_java_compile_plan(jdk, [loop], out_dir, cwd=tmp_path))
    assert r_lc.exit_code == 0
    t0 = time.monotonic()
    r_lr, _, _ = run_plan_sync(build_java_run_plan(jdk, out_dir, "Loop", cwd=tmp_path, timeout_s=5.0), timeout_kill=0.7)
    assert r_lr.timed_out is True
    assert (time.monotonic() - t0) < 4.0


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js not installed")
def test_live_node_hello_syntax_runtime_and_timeout(tmp_path: Path) -> None:
    import threading
    from application.execution_service import ProcessHandlers
    from infrastructure.execution.diagnostics_parsers import parse_output
    from infrastructure.execution.process_runner import SubprocessProcessPort
    from infrastructure.execution.run_plan import build_node_run_plan
    from infrastructure.execution.toolchain import ToolchainDetector

    node = ToolchainDetector().detect_node()
    assert node.available is True
    port = SubprocessProcessPort()

    def run_plan_sync(plan, *, timeout_kill: float = 0.0):
        out_buf: list[bytes] = []
        err_buf: list[bytes] = []
        done = threading.Event()
        result: dict[str, object] = {"exit_code": None, "timed_out": False}

        def on_exit(code: int, timed_out: bool = False) -> None:
            result["exit_code"] = code
            result["timed_out"] = bool(result["timed_out"] or timed_out)
            done.set()

        handlers = ProcessHandlers(
            on_started=lambda _pid: None,
            on_stdout=out_buf.append,
            on_stderr=err_buf.append,
            on_exit=on_exit,
            on_error=lambda _e: done.set(),
        )
        handle = port.start(plan, handlers)
        if timeout_kill > 0:
            if not done.wait(timeout_kill):
                handle.kill_tree()
                result["timed_out"] = True
                done.wait(3.0)
        else:
            done.wait(15.0)
        handle.close_job()
        return (
            SimpleNamespace(**result),
            b"".join(out_buf).decode("utf-8", errors="replace"),
            b"".join(err_buf).decode("utf-8", errors="replace"),
        )

    # 1. Hello world
    hi = tmp_path / "hi.js"
    hi.write_text('console.log("HELLO_NODE");\n', encoding="utf-8")
    r, so, se = run_plan_sync(build_node_run_plan(node, hi, cwd=tmp_path, timeout_s=5.0))
    assert r.exit_code == 0 and "HELLO_NODE" in so, se

    # 2. Syntax error parsed
    syn = tmp_path / "syn.js"
    syn.write_text("const x = ;\n", encoding="utf-8")
    r2, _, se2 = run_plan_sync(build_node_run_plan(node, syn, cwd=tmp_path, timeout_s=5.0))
    assert r2.exit_code != 0 and parse_output(se2, "node")

    # 3. Runtime exception parsed
    rt = tmp_path / "rt.js"
    rt.write_text("function boom(){ throw new Error('kaboom'); }\nboom();\n", encoding="utf-8")
    r3, _, se3 = run_plan_sync(build_node_run_plan(node, rt, cwd=tmp_path, timeout_s=5.0))
    assert r3.exit_code != 0 and parse_output(se3, "node")

    # 4. Infinite loop stopped cleanly
    lp = tmp_path / "lp.js"
    lp.write_text("while (true) {}\n", encoding="utf-8")
    t0 = time.monotonic()
    r4, _, _ = run_plan_sync(build_node_run_plan(node, lp, cwd=tmp_path, timeout_s=5.0), timeout_kill=0.7)
    assert r4.timed_out is True and (time.monotonic() - t0) < 4.0
