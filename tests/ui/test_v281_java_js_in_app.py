"""v2.8.1 audit: Java and JavaScript run from the app's own Run command (R3-3, R3-4).

v2.7.0 shipped the detection, plans and parsers, but Run still refused both languages and the
toolchain chip always said "No JDK found". These tests go through the real window."""
from __future__ import annotations

import shutil
import time
from pathlib import Path

import pytest

from contracts.enums import RunState
from infrastructure.execution.run_plan import JdkInfo, NodeInfo
from ui.labels import shell as shell_labels

needs_jdk = pytest.mark.skipif(not shutil.which("javac"), reason="JDK not installed")
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="Node.js not installed")

JAVA_OK = 'public class {name} {{\n  public static void main(String[] args) {{\n    {body}\n  }}\n}}\n'


def _open(w, rel: str, text: str) -> Path:
    path = w.controller.projects.root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    w.controller.open_file(rel, activate=True)
    w.controller.runtimes.join()
    _pump(w, lambda: False, 0.1)
    return path


def _pump(w, done, seconds: float = 30.0) -> bool:
    from PySide6.QtWidgets import QApplication

    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        if done():
            return True
        time.sleep(0.01)
    return done()


def _run(w, seconds: float = 30.0) -> tuple[object, str]:
    lines: list[str] = []
    w.controller.bus.subscribe(
        type(w.controller.execution.view_state()), lambda st: lines.extend(ln.text for ln in st.output_stream)
    )
    w.execute_command("run.run")
    assert _pump(w, lambda: w.controller.execution.view_state().state is RunState.FINISHED, seconds)
    return w.controller.execution.view_state().summary, "\n".join(lines)


def _problems(w, prefix: str) -> list:
    return [p for p in w._problems_items if p.id.startswith(prefix)]


@needs_jdk
def test_java_file_runs_and_the_chip_names_the_jdk(teacher_win) -> None:
    w = teacher_win
    _open(w, "src/Main.java", JAVA_OK.format(name="Main", body='System.out.println("caf\\u00e9 " + 6 * 7);'))
    text, ok = w.ribbon_chrome.btn_toolchain_chip.text(), w.controller.environment_view().jdk.found
    assert ok and text.startswith("JDK ")
    summary, out = _run(w)
    assert summary.exit_code == 0, out
    assert "café 42" in out


@needs_jdk
def test_java_with_a_package_and_a_second_file(teacher_win) -> None:
    w = teacher_win
    root = w.controller.projects.root
    (root / "src/com/example").mkdir(parents=True)
    (root / "src/com/example/Helper.java").write_text(
        "package com.example;\nclass Helper { static int twice(int n) { return 2 * n; } }\n", encoding="utf-8"
    )
    _open(
        w,
        "src/com/example/App.java",
        "package com.example;\n// This class shows how two files work together\npublic final class App {\n"
        "  public static void main(String[] args) { System.out.println(Helper.twice(21)); }\n}\n",
    )
    summary, out = _run(w)
    assert summary.exit_code == 0, out
    assert "42" in out


@needs_jdk
def test_java_compile_error_lands_in_problems(teacher_win) -> None:
    w = teacher_win
    path = _open(w, "src/Bad.java", JAVA_OK.format(name="Bad", body="int x = ;"))
    _run(w)
    items = _problems(w, "build:")
    assert items and items[0].line == 3
    assert Path(items[0].file).name == path.name


@needs_jdk
def test_java_exception_points_at_the_line_and_can_be_opened(teacher_win) -> None:
    w = teacher_win
    path = _open(w, "src/Boom.java", JAVA_OK.format(name="Boom", body='Integer.parseInt("x");'))
    summary, _out = _run(w)
    assert summary.exit_code == 1
    items = _problems(w, "run:")
    assert items and items[0].line == 3
    assert Path(items[0].file) == path


@needs_jdk
def test_java_reads_typed_input(teacher_win) -> None:
    w = teacher_win
    body = 'System.out.println("got " + new java.util.Scanner(System.in).nextInt());'
    _open(w, "src/Ask.java", JAVA_OK.format(name="Ask", body=body))
    lines: list[str] = []
    w.controller.bus.subscribe(
        type(w.controller.execution.view_state()), lambda st: lines.extend(ln.text for ln in st.output_stream)
    )
    w.execute_command("run.run")
    assert _pump(w, lambda: w.controller.execution.view_state().state is RunState.RUNNING)
    w.controller.execution.send_input("7")
    assert _pump(w, lambda: w.controller.execution.view_state().state is RunState.FINISHED)
    assert any("got 7" in ln for ln in lines)


@needs_jdk
def test_java_can_be_built_without_running(teacher_win) -> None:
    w = teacher_win
    _open(w, "src/Main.java", JAVA_OK.format(name="Main", body='System.out.println("ran");'))
    assert w.controller.command_enablement()["run.build"].enabled
    w.execute_command("run.build")
    assert _pump(w, lambda: w.controller.execution.view_state().state is RunState.FINISHED)
    assert "ran" not in "\n".join(ln.text for ln in w.controller.execution.view_state().output_stream)
    assert list((w.controller.projects.root / ".build").rglob("Main.class"))


@needs_node
def test_javascript_runs_and_the_chip_names_node(teacher_win) -> None:
    w = teacher_win
    _open(w, "src/app.js", 'console.log("café", 6 * 7);\n')
    assert w.ribbon_chrome.btn_toolchain_chip.text().startswith("Node ")
    summary, out = _run(w)
    assert summary.exit_code == 0, out
    assert "café 42" in out


@needs_node
def test_javascript_error_points_at_the_line(teacher_win) -> None:
    w = teacher_win
    path = _open(w, "src/boom.js", "function boom() {\n  throw new Error('kaboom');\n}\nboom();\n")
    summary, _out = _run(w)
    assert summary.exit_code == 1
    items = _problems(w, "run:")
    assert items and items[0].line == 2 and "kaboom" in items[0].message
    assert Path(items[0].file) == path


def test_missing_java_and_node_are_reported_plainly(teacher_win, monkeypatch) -> None:
    w = teacher_win
    monkeypatch.setattr(w.controller.detector, "detect_jdk", lambda: JdkInfo("", "", "", note="No JDK found. Install JDK 21."))
    monkeypatch.setattr(w.controller.detector, "detect_node", lambda: NodeInfo("", "", note="No Node.js found."))
    _open(w, "src/Main.java", JAVA_OK.format(name="Main", body=""))
    assert w.ribbon_chrome.btn_toolchain_chip.text() == shell_labels.NO_JDK_LABEL
    blocked = w.controller.command_enablement()["run.run"]
    assert not blocked.enabled and "JDK" in blocked.reason
    _open(w, "src/a.js", "1\n")
    assert w.ribbon_chrome.btn_toolchain_chip.text() == shell_labels.NO_NODE_LABEL
    blocked = w.controller.command_enablement()["run.run"]
    assert not blocked.enabled and "Node.js" in blocked.reason


def test_java_and_javascript_are_not_checked_as_if_they_were_c(teacher_win) -> None:
    w = teacher_win
    for rel, text in (("src/A.java", "public class A { String s = \"a\"; }\n"), ("src/a.js", "const f = () => `hi`\n")):
        _open(w, rel, text)
        assert [p for p in w._problems_items if p.file.endswith(rel)] == []
    langs = {w.controller.language_for_path(p).id for p in ("A.java", "a.js", "a.mjs")}
    assert langs == {"java", "javascript"}


def test_opening_python_does_not_look_for_java(teacher_win, monkeypatch) -> None:
    w = teacher_win
    calls: list[str] = []
    monkeypatch.setattr(w.controller.detector, "detect_jdk", lambda: calls.append("jdk"))
    _open(w, "src/plain.py", "print(1)\n")
    assert calls == []
