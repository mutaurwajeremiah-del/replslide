"""P3-28 optional language services: JSON-RPC framing, diagnostic mapping, client, manager."""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest

from application.language_services import LanguageServices
from contracts.enums import DiagnosticCategory, Severity
from domain.lsp_diagnostics import language_for, map_completions, map_diagnostics, path_to_uri, uri_to_path
from infrastructure.analysis.lsp.client import LspClient, LspServerSpec, discover_servers
from infrastructure.analysis.lsp.jsonrpc import FrameDecoder, FramingError, encode, request

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "lsp"
FAKE_SERVER = LspServerSpec("fake", ("c", "cpp"), (sys.executable, "-u", str(FIX / "fake_lsp_server.py")))


# ---------------------------------------------------------------- framing

def test_decoder_handles_any_split_point_of_a_recorded_clangd_stream():
    data = (FIX / "clangd_session.bin").read_bytes()
    whole = FrameDecoder().feed(data)
    assert [m.get("method", "response") for m in whole] == ["response", "textDocument/publishDiagnostics"]
    for cut in range(1, len(data), 7):
        d = FrameDecoder()
        got = d.feed(data[:cut]) + d.feed(data[cut:])
        assert got == whole


def test_decoder_byte_by_byte_and_round_trip():
    msg = request(7, "textDocument/hover", {"text": "é \U0001F600"})
    d = FrameDecoder()
    got = []
    for b in encode(msg) * 2:
        got += d.feed(bytes([b]))
    assert got == [msg, msg]


@pytest.mark.parametrize("bad", [b"Content-Length: x\r\n\r\n{}", b"Foo: 1\r\n\r\n{}",
                                 b"Content-Length: 2\r\n\r\nno", b"Content-Length: 999999999\r\n\r\n"])
def test_decoder_rejects_malformed_frames(bad):
    with pytest.raises(FramingError):
        FrameDecoder().feed(bad)


def test_header_flood_is_rejected():
    with pytest.raises(FramingError):
        FrameDecoder().feed(b"X" * 9000)


# ---------------------------------------------------------------- mapping

def test_clangd_diagnostics_map_to_labelled_one_based_problems():
    msgs = FrameDecoder().feed((FIX / "clangd_session.bin").read_bytes())
    params = msgs[1]["params"]
    items = map_diagnostics(params, file_key="src/main.c", server="clangd")
    err, warn = items
    assert (err.line, err.col, err.severity, err.category) == (12, 5, Severity.ERROR, DiagnosticCategory.COMPILER_ERROR)
    assert err.message.startswith("[clangd] Use of undeclared identifier 'lenght'") and "(undeclared_var_use)" in err.message
    assert "\n" not in err.message and "language service" in err.why and err.file == "src/main.c"
    assert (warn.severity, warn.category, warn.line) == (Severity.WARNING, DiagnosticCategory.WARNING, 4)
    assert len({i.id for i in items}) == 2 and items == map_diagnostics(params, file_key="src/main.c", server="clangd")


def test_pyright_info_and_utf16_columns():
    params = FrameDecoder().feed((FIX / "pyright_session.bin").read_bytes())[0]["params"]
    text = "import numpy\n\n\n\n\"\U0001F600\" x ab\n"
    a, b = map_diagnostics(params, file_key="src/sort_demo.py", server="pyright", text=text)
    assert a.message.startswith("[pyright] Import") and a.severity is Severity.ERROR
    assert b.severity is Severity.INFO and b.line == 5
    assert b.col == 6  # UTF-16 unit 6 is code point 5 (the emoji is 2 units), so 1-based col 6, not 7


def test_bad_entries_are_skipped_and_capped():
    params = {"diagnostics": [{"range": {}}, "junk", {"range": {"start": {"line": 0, "character": 0}}, "message": "ok"}]}
    assert [i.message for i in map_diagnostics(params, file_key="a.c", server="clangd")] == ["[clangd] ok"]


def test_uris_and_languages_and_completions():
    assert path_to_uri("C:\\Users\\hp\\My Lectures\\a.c") == "file:///c%3A/Users/hp/My%20Lectures/a.c"
    assert uri_to_path("file:///home/u/x%20y.py") == "/home/u/x y.py"
    assert uri_to_path("http://x") == ""
    assert language_for("src/a.cpp") == "cpp" and language_for("a.py") == "python" and language_for("a.txt") is None
    assert map_completions({"items": [{"label": "a"}, {"label": "a"}, {"insertText": "b", "label": "bb"}]}) == ["a", "b"]
    assert map_completions(None) == []


def test_discovery_prefers_first_python_server_and_finds_nothing_when_absent():
    found = discover_servers(lambda exe: {"clangd": "/x/clangd", "pylsp": "/x/pylsp", "pyright-langserver": "/x/pr"}.get(exe))
    assert found["c"].name == found["cpp"].name == "clangd" and found["python"].name == "pyright"
    assert found["python"].argv == ("/x/pr", "--stdio")
    assert discover_servers(lambda exe: None) == {}


# ---------------------------------------------------------------- real child process

def test_client_talks_to_a_real_server_process(tmp_path: Path):
    got = []
    ev = threading.Event()

    def on_note(method, params):
        if method == "textDocument/publishDiagnostics":
            got.append(params)
            ev.set()

    c = LspClient(FAKE_SERVER, str(tmp_path), on_notification=on_note, timeout_s=10, use_job_object=False)
    c.start()
    try:
        caps = c.initialize(path_to_uri(str(tmp_path)))
        assert "completionProvider" in caps
        uri = path_to_uri(str(tmp_path / "a.c"))
        c.did_open(uri, "c", 1, "int x; // TODO\n")
        assert ev.wait(10) and got[-1]["diagnostics"][0]["range"]["start"]["character"] == 10
        assert map_completions(c.completion(uri, 0, 0)) == ["printf", "puts", "putchar"]
    finally:
        c.stop()
    assert not c.alive


def test_client_times_out_and_reports_a_dead_server(tmp_path: Path):
    reasons = []
    spec = LspServerSpec("mute", ("c",), (sys.executable, "-c", "import time; time.sleep(30)"))
    c = LspClient(spec, str(tmp_path), on_exit=reasons.append, timeout_s=0.5, use_job_object=False)
    c.start()
    with pytest.raises(Exception):
        c.initialize("file:///x")
    c.stop()
    deadline = time.time() + 5
    while not reasons and time.time() < deadline:
        time.sleep(0.05)
    assert reasons


# ---------------------------------------------------------------- manager

def _manager(enabled=True, specs=None):
    sink = {}
    statuses = []
    m = LanguageServices(
        enabled=lambda: enabled,
        discover=lambda: specs if specs is not None else {"c": FAKE_SERVER, "cpp": FAKE_SERVER},
        client_factory=lambda spec, root, **kw: LspClient(spec, root, use_job_object=False, timeout_s=10, **kw),
        sink=lambda key, items: sink.__setitem__(key, items),
        gui_dispatch=lambda fn: fn(),
        scheduler=None,
        debounce_s=0,
        on_status=lambda: statuses.append(1),
    )
    return m, sink


def _wait(pred, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


def test_manager_merges_labelled_diagnostics_and_follows_edits(tmp_path: Path):
    m, sink = _manager()
    m.set_root(tmp_path)
    try:
        m.on_buffer("src/a.c", "int main(void) {\n  // TODO\n}\n", "c")
        assert _wait(lambda: sink.get("src/a.c"))
        item = sink["src/a.c"][0]
        assert item.message.startswith("[fake] Unfinished work") and (item.line, item.col) == (2, 6)
        m.on_buffer("src/a.c", "int main(void) {}\n", "c")  # didChange: TODO removed
        assert _wait(lambda: sink.get("src/a.c") == [])
        assert any(s.state == "running" for s in m.status())
        m.on_buffer("notes.txt", "TODO", "")  # unsupported language: ignored
        assert "notes.txt" not in sink
    finally:
        m.shutdown()


def test_manager_is_inert_when_off_or_not_installed(tmp_path: Path):
    m, sink = _manager(enabled=False)
    m.set_root(tmp_path)
    m.on_buffer("a.c", "// TODO", "c")
    assert sink == {} and m._worker is None
    assert {s.state for s in m.status()} == {"off", "not installed"}
    m2, sink2 = _manager(specs={})
    m2.set_root(tmp_path)
    m2.on_buffer("a.c", "// TODO", "c")
    assert sink2 == {} and {s.state for s in m2.status()} == {"not installed"}


def test_failed_server_is_reported_and_app_continues(tmp_path: Path):
    bad = LspServerSpec("broken", ("c",), (str(tmp_path / "does-not-exist"),))
    m, sink = _manager(specs={"c": bad})
    m.set_root(tmp_path)
    m.on_buffer("a.c", "// TODO", "c")
    m.drain()
    st = [s for s in m.status() if s.language == "c"][0]
    assert st.state == "failed" and st.detail
    m.shutdown()
