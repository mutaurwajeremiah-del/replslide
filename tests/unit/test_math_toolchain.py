"""P3-31: detect R, LaTeX (MiKTeX / TeX Live) and the Python maths stack, incl. Anaconda."""
from __future__ import annotations

import json
import threading
from pathlib import Path

from application.math_tools import (
    MathToolsMonitor,
    from_json,
    interpreter_hint,
    report_lines,
    summary_line,
    to_json,
)
from contracts.view_states import MathToolItem, MathToolsViewState
from infrastructure.execution.math_toolchain import (
    MathToolProbe,
    parse_r_version,
    parse_stack_output,
    parse_tex_banner,
)
from infrastructure.execution.toolchain import ProbeResult

USER = r"C:\Users\hp"
R_EXE = r"C:\Program Files\R\R-4.6.2\bin\Rscript.exe"
OLD_R = r"C:\Program Files\R\R-4.4.1\bin\Rscript.exe"
MIKTEX = USER + r"\AppData\Local\Programs\MiKTeX\miktex\bin\x64\pdflatex.exe"
CONDA_PY = USER + r"\anaconda3\python.exe"
PLAIN_PY = r"C:\Python312\python.exe"


def stack_json(pkgs, conda=False, py="3.12.4"):
    return "PWJSON" + json.dumps({"python": py, "prefix": "x", "conda": conda, "pkgs": pkgs})


FULL = {"numpy": "2.3.1", "scipy": "1.16.0", "matplotlib": "3.10.3", "pandas": "2.3.0", "sympy": "1.14.0"}


class Registry:
    def __init__(self, values=None):
        self.values = values or {}

    def read(self, hive, key, value=""):
        return self.values.get((hive, key, value))


def windows_probe(files, outputs, *, path=None, registry=None, env=None):
    calls = []

    def probe(argv, timeout, _env, _cwd):
        calls.append(list(argv))
        out = outputs.get(argv[0])
        if out is None:
            return ProbeResult(False, None, "", "not found")
        return ProbeResult(True, 0, out[0], out[1])

    def glob(pattern):
        import fnmatch

        return [f for f in files if fnmatch.fnmatch(f.lower(), pattern.lower())]

    p = MathToolProbe(
        probe=probe,
        which=lambda n: (path or {}).get(n),
        exists=lambda f: f in files,
        isdir=lambda d: False,
        glob=glob,
        env=env if env is not None else {"USERPROFILE": USER, "LOCALAPPDATA": USER + r"\AppData\Local",
                                          "ProgramFiles": r"C:\Program Files", "ProgramData": r"C:\ProgramData"},
        registry=registry or Registry(),
        is_windows=True,
    )
    return p, calls


# ---------------------------------------------------------------- parsers

def test_parse_r_version_banners():
    assert parse_r_version("Rscript (R) version 4.6.2 (2026-10-31)") == "4.6.2"
    assert parse_r_version("R version 4.3.0 (2023-04-21) -- \"Already Tomorrow\"") == "4.3.0"
    assert parse_r_version("garbage") == ""


def test_parse_tex_banner_tells_distributions_apart():
    assert parse_tex_banner("MiKTeX-pdfTeX 4.21 (MiKTeX 25.4)\n© 2025") == ("MiKTeX", "25.4")
    assert parse_tex_banner("pdfTeX 3.141592653-2.6-1.40.25 (TeX Live 2023/Debian)\nkpathsea") == ("TeX Live", "2023")
    assert parse_tex_banner("XeTeX 3.14 something")[0] == "LaTeX"
    assert parse_tex_banner("") == ("", "")


def test_parse_stack_output_ignores_noise_and_bad_json():
    assert parse_stack_output("warning: x\n" + stack_json({"numpy": "1"}))["pkgs"]["numpy"] == "1"
    assert parse_stack_output("PWJSON{bad") is None
    assert parse_stack_output("") is None


# ---------------------------------------------------------------- the user's machine shape

def test_r_found_in_program_files_newest_first_even_off_path():
    p, _ = windows_probe({R_EXE, OLD_R}, {R_EXE: ("", "Rscript (R) version 4.6.2 (2026-10-31)"),
                                          OLD_R: ("", "Rscript (R) version 4.4.1")})
    item = p.probe_r()
    assert item.found and item.version == "4.6.2" and item.path == R_EXE and "Rmath" in item.note


def test_r_found_via_registry_install_path():
    reg = Registry({("HKLM", r"SOFTWARE\R-core\R", "InstallPath"): r"D:\R\R-4.6.2"})
    exe = r"D:\R\R-4.6.2\bin\Rscript.exe"
    p, _ = windows_probe({exe}, {exe: ("Rscript (R) version 4.6.2", "")}, registry=reg)
    assert p.probe_r().path == exe


def test_r_missing_is_optional_not_an_error():
    p, _ = windows_probe(set(), {})
    item = p.probe_r()
    assert not item.found and "CRAN" in item.note


def test_miktex_user_install_found_off_path():
    p, _ = windows_probe({MIKTEX}, {MIKTEX: ("MiKTeX-pdfTeX 4.21 (MiKTeX 25.4)", "")})
    item = p.probe_latex()
    assert item.found and item.label == "MiKTeX" and item.version == "25.4" and "pdflatex" in item.note


def test_latex_on_path_wins():
    p, _ = windows_probe(set(), {"C:/tex/pdflatex.exe": ("pdfTeX 3.14 (TeX Live 2025)", "")},
                         path={"pdflatex": "C:/tex/pdflatex.exe"})
    assert p.probe_latex().label == "TeX Live"


def test_anaconda_found_from_user_profile_and_preferred_over_bare_python():
    p, calls = windows_probe({CONDA_PY, PLAIN_PY}, {
        PLAIN_PY: (stack_json({"numpy": "2.0.0"}), ""),
        CONDA_PY: (stack_json(FULL, conda=True), ""),
    })
    best, checked = p.probe_python_stack([PLAIN_PY])
    assert best.path == CONDA_PY and best.label == "Anaconda" and best.note == "Full maths stack."
    assert [d.split()[0] for d in best.details] == ["NumPy", "SciPy", "matplotlib", "pandas", "SymPy"]
    assert len(checked) == 2
    assert all(c[0] in (PLAIN_PY, CONDA_PY) and c[1] == "-c" for c in calls)


def test_conda_prefix_and_conda_exe_env_are_used():
    env = {"CONDA_EXE": r"E:\conda\Scripts\conda.exe", "CONDA_PREFIX": r"E:\conda\envs\teach"}
    files = {r"E:\conda\python.exe", r"E:\conda\envs\teach\python.exe"}
    p, _ = windows_probe(files, {}, env=env)
    assert p.conda_pythons() == [r"E:\conda\envs\teach\python.exe", r"E:\conda\python.exe"]


def test_partial_stack_lists_what_is_missing_and_nothing_found_is_optional():
    p, _ = windows_probe({PLAIN_PY}, {PLAIN_PY: (stack_json({"numpy": "2.0", "sympy": None}), "")})
    best, _ = p.probe_python_stack([PLAIN_PY])
    assert best.found and "SymPy" in best.note and "SciPy" in best.note
    p2, _ = windows_probe(set(), {})
    none, _ = p2.probe_python_stack([])
    assert not none.found


def test_probe_never_raises():
    def boom(*_a):
        raise OSError("blocked")

    p = MathToolProbe(probe=boom, which=lambda n: "/x/" + n, exists=lambda f: True, glob=lambda g: [],
                      env={}, registry=Registry(), is_windows=False)
    items = p.probe_all(["/usr/bin/python3"])
    assert [i.key for i in items] == ["r", "latex", "pystack"] and not any(i.found for i in items)


def test_probe_all_order_and_extra_interpreters():
    p, _ = windows_probe({R_EXE, MIKTEX, CONDA_PY, PLAIN_PY}, {
        R_EXE: ("", "Rscript (R) version 4.6.2"),
        MIKTEX: ("MiKTeX-pdfTeX 4.21 (MiKTeX 25.4)", ""),
        CONDA_PY: (stack_json(FULL, conda=True), ""),
        PLAIN_PY: (stack_json({}), ""),
    })
    items = p.probe_all([PLAIN_PY])
    assert [i.key for i in items] == ["r", "latex", "pystack", "pystack"]
    state = MathToolsViewState(items)
    assert summary_line(state) == "R 4.6.2 · MiKTeX 25.4 · Anaconda: NumPy, SciPy, matplotlib, pandas, SymPy"
    text = "\n".join(report_lines(state))
    assert "Rscript.exe" in text and "MiKTeX" in text and "Also checked" in text
    assert "Anaconda" in interpreter_hint(state, PLAIN_PY)
    assert interpreter_hint(state, CONDA_PY) == ""


# ---------------------------------------------------------------- cache + background monitor

def test_cache_round_trip_and_tolerance():
    st = MathToolsViewState((MathToolItem("r", "R", True, "4.6.2", R_EXE, "n", ("a",)),), checked_at="t")
    assert from_json(to_json(st)) == st
    assert from_json("{not json") == MathToolsViewState()
    assert from_json(json.dumps({"version": 99})) == MathToolsViewState()


def test_monitor_shows_cache_at_once_then_refreshes(tmp_path: Path):
    cache = tmp_path / "math_tools.json"
    cache.write_text(to_json(MathToolsViewState((MathToolItem("r", "R", True, "4.0.0"),))), encoding="utf-8")
    published = []
    gate = threading.Event()

    class Probe:
        def probe_all(self, paths):
            assert paths == ["py"]
            gate.wait(5)
            return (MathToolItem("r", "R", True, "4.6.2"),)

    mon = MathToolsMonitor(cache, lambda: Probe(), published.append, lambda fn: fn())
    assert mon.state.get("r").version == "4.0.0"  # instant, from cache
    assert mon.refresh_async(["py"]) is True
    assert published[-1].probing and mon.refresh_async(["py"]) is False  # one at a time
    gate.set()
    mon.join()
    assert mon.state.get("r").version == "4.6.2" and not mon.state.probing and mon.state.checked_at
    assert from_json(cache.read_text(encoding="utf-8")).get("r").version == "4.6.2"


def test_monitor_keeps_old_state_when_probe_crashes(tmp_path: Path):
    class Bad:
        def probe_all(self, paths):
            raise RuntimeError("x")

    mon = MathToolsMonitor(tmp_path / "c.json", Bad, lambda s: None, lambda fn: fn())
    mon.refresh_async([])
    mon.join()
    assert mon.state.items == () and not mon.state.probing
