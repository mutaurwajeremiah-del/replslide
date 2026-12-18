"""P3-24 Classroom Companion: PIN, traversal, rate limits, snapshot contents and auto-stop."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from application.classroom_page import render_page
from application.classroom_share import ClassroomShareService
from contracts.testing import FakeClock, FakeScheduler
from domain.classroom_share import (
    FrameStore,
    RateLimiter,
    ShareOptions,
    ShareSnapshot,
    TokenRegistry,
    equations_in,
    new_pin,
    pin_matches,
    route_for,
    shared_notes,
)
from infrastructure.network.lan_info import is_private_lan, lan_addresses, qr_matrix
from infrastructure.network.lan_server import ClassroomServer
from tests.fakes.raw_http import request as raw_request

NOTES = """# Week 3 (private)
My answer key: 42
<!-- share -->
Bubble sort is $O(n^2)$ in the worst case.
$$T(n) = \\sum_{i=1}^{n} i$$
<!-- /share -->
Do not tell them about the quiz.
<!-- share -->
Unclosed: this must not leak
"""


# ---------------------------------------------------------------- domain

def test_shared_notes_only_marked_sections_and_fail_closed():
    out = shared_notes(NOTES)
    assert "Bubble sort" in out and "answer key" not in out and "quiz" not in out and "Unclosed" not in out
    assert equations_in(out) == ("O(n^2)", "T(n) = \\sum_{i=1}^{n} i")
    assert shared_notes("no markers") == ""


def test_pin_and_tokens():
    pin = new_pin()
    assert len(pin) == 6 and pin.isdigit()
    assert new_pin(lambda n: 42) == "000042"
    assert pin_matches("123456", " 123456 ") and not pin_matches("123456", "123457")
    assert not pin_matches("123456", "12345") and not pin_matches("123456", "abcdef")
    reg = TokenRegistry(limit=2)
    a, b, c = reg.issue(1), reg.issue(2), reg.issue(3)
    assert len(reg) == 2 and not reg.valid(a) and reg.valid(b) and reg.valid(c)
    assert not reg.valid(None) and not reg.valid("")
    reg.clear()
    assert not reg.valid(c)


def test_rate_limiter_window():
    t = [0.0]
    rl = RateLimiter(3, 10.0, lambda: t[0])
    assert [rl.allow("a") for _ in range(4)] == [True, True, True, False]
    assert rl.allow("b")
    t[0] = 11
    assert rl.allow("a")


@pytest.mark.parametrize("method,path,expected", [
    ("GET", "/", "/"), ("GET", "/state?x=1", "/state"), ("POST", "/auth", "/auth"),
    ("GET", "/../.pw/notes.md", None), ("GET", "/%2e%2e/.pw/whiteboard.json", None), ("GET", "/.pw/session_timeline.jsonl", None),
    ("GET", "//etc/passwd", None), ("GET", "/state/../notes", None), ("GET", "/..%5c..%5cwindows", None),
    ("GET", "/%252e%252e/x", None), ("GET", "/notes/notes.md", None), ("POST", "/state", None), ("GET", "/auth", None),
    ("GET", "/st%61te", None), ("GET", "/\x00", None),
])
def test_only_fixed_routes(method, path, expected):
    assert route_for(method, path) == expected


def test_lan_addresses_private_only_and_qr_local():
    ips = lan_addresses(lambda _h: ["127.0.0.1", "8.8.8.8", "10.0.0.5", "192.168.1.20", "169.254.1.1", "10.0.0.5"], lambda: "pc")
    assert ips == ["192.168.1.20", "10.0.0.5"]
    assert is_private_lan("172.16.0.2") and not is_private_lan("1.1.1.1") and not is_private_lan("nope")
    m = qr_matrix("http://192.168.1.20:8765/")
    if m is not None:  # segno installed
        assert len(m) == len(m[0]) >= 21 and m[0][0] is True  # finder pattern corner


def test_page_is_offline_and_never_uses_innerhtml():
    page = render_page()
    assert "<script src" not in page and "http://" not in page and "https://" not in page
    assert "innerHTML" not in page and "textContent" in page


# ---------------------------------------------------------------- live server on 127.0.0.1

class _Conn:
    def __init__(self, srv):
        self.host, self.port = srv.address

    def req(self, method, path, body=None, token=None, raw=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-PW-Token"] = token
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        return raw_request(self.host, self.port, method, path, data, headers)


@pytest.fixture
def server():
    t = [0.0]
    snap = ShareSnapshot(version=3, deck="Week3.pptx", slide_index=2, slide_count=9, slide_title="Loops",
                         file="src/main.c", code="int main(){}", notes=shared_notes(NOTES)).to_public_dict()
    srv = ClassroomServer("127.0.0.1", 0, "246810", lambda: snap, render_page(), clock=lambda: t[0])
    srv.start()
    yield srv, t
    srv.stop()


def test_pin_gate_and_snapshot_contents(server):
    srv, _t = server
    c = _Conn(srv)
    status, body, headers = c.req("GET", "/")
    assert status == 200 and b"Enter the PIN" in body
    assert headers["Cache-Control"] == "no-store" and "default-src 'none'" in headers["Content-Security-Policy"]
    assert c.req("GET", "/state")[0] == 401
    assert c.req("POST", "/auth", {"pin": "000000"})[0] == 403
    status, body, _ = c.req("POST", "/auth", {"pin": "246810"})
    tok = json.loads(body)["token"]
    assert status == 200 and len(tok) > 20
    assert c.req("GET", "/state", token="forged")[0] == 401
    status, body, _ = c.req("GET", "/state", token=tok)
    snap = json.loads(body)
    assert status == 200 and snap["slide_title"] == "Loops" and snap["code"] == "int main(){}"
    text = body.decode()
    assert "answer key" not in text and "quiz" not in text and ".pw" not in text


def test_traversal_and_methods_are_refused(server):
    srv, _t = server
    c = _Conn(srv)
    for path in ("/../.pw/notes.md", "/%2e%2e/%2e%2e/etc/passwd", "/.pw/whiteboard.json", "/notes/notes.md",
                 "/project.pw.json", "/state/../.pw/x", "/state%00"):
        assert c.req("GET", path)[0] == 404, path
    assert c.req("PUT", "/state")[0] == 405 and c.req("DELETE", "/")[0] == 405
    assert c.req("POST", "/auth", raw=b"x" * 5000)[0] == 413
    assert c.req("POST", "/auth", raw=b"{bad json")[0] == 400


def test_pin_guessing_is_rate_limited(server):
    srv, t = server
    c = _Conn(srv)
    codes = [c.req("POST", "/auth", {"pin": f"{i:06d}"})[0] for i in range(6)]
    assert codes[:5] == [403] * 5 and codes[5] == 429
    assert c.req("POST", "/auth", {"pin": "246810"})[0] == 429  # even the right PIN waits
    t[0] = 61
    assert c.req("POST", "/auth", {"pin": "246810"})[0] == 200


def test_request_flood_is_rate_limited(server):
    srv, _t = server
    c = _Conn(srv)
    codes = [c.req("GET", "/")[0] for _ in range(62)]  # 60 per 5 s: state polls plus frames
    assert 429 in codes


def test_frames_need_a_token_and_are_served_as_jpeg(server):
    srv, _t = server
    c = _Conn(srv)
    assert c.req("GET", "/frame/slide")[0] == 401
    tok = json.loads(c.req("POST", "/auth", {"pin": "246810"})[1])["token"]
    assert c.req("GET", "/frame/slide", token=tok)[0] == 204  # nothing yet
    assert c.req("GET", "/frame/../state", token=tok)[0] == 404
    assert c.req("GET", "/frame/secrets", token=tok)[0] == 404


def test_frame_store_versions_and_limits():
    fs = FrameStore()
    assert fs.put("slide", b"\xff\xd8a") == 1 and fs.put("slide", b"\xff\xd8b") == 2
    assert fs.get("slide") == (2, b"\xff\xd8b") and fs.versions() == {"slide": 2}
    with pytest.raises(ValueError):
        fs.put("../etc", b"x")
    with pytest.raises(ValueError):
        fs.put("board", b"")
    fs.clear()
    assert fs.get("slide") is None


# ---------------------------------------------------------------- service: start, refresh, auto-stop

def test_service_start_refresh_stop(tmp_path: Path):
    clock = FakeClock()
    sched = FakeScheduler(clock)
    pub = []
    state = {"code": "v1"}
    svc = ClassroomShareService(
        server_factory=lambda *a, **k: ClassroomServer(*a, **k),
        build_snapshot=lambda o: ShareSnapshot(code=state["code"] if o.code else "", notes="x" if o.notes else ""),
        page=render_page, clock=lambda: clock.monotonic(), scheduler=sched, publish=pub.append)
    st = svc.start("127.0.0.1", ShareOptions(notes=False), port=0)
    try:
        assert st.active and st.url.startswith("http://127.0.0.1:") and len(st.pin) == 6
        assert svc.snapshot_dict()["code"] == "v1" and svc.snapshot_dict()["notes"] == ""
        v = svc.snapshot_dict()["version"]
        state["code"] = "v2"
        sched.advance(1.0)
        assert svc.snapshot_dict()["code"] == "v2" and svc.snapshot_dict()["version"] == v + 1
        c = _Conn(svc._server)
        tok = json.loads(c.req("POST", "/auth", {"pin": st.pin})[1])["token"]
        assert svc.view_state().devices == 1
        srv = svc._server
    finally:
        svc.stop("Classroom Share stopped because the project closed.")
    assert not svc.active and pub[-1].error.startswith("Classroom Share stopped") and svc.snapshot_dict() == {}
    assert not srv.tokens.valid(tok)
    with pytest.raises(OSError):
        _Conn(srv).req("GET", "/")


def test_a_deeply_nested_body_is_a_bad_request(server):
    """HP2-004: a phone posting '[[[[…' raised RecursionError (not ValueError) in the handler."""
    srv, _t = server
    status, _body, _h = _Conn(srv).req("POST", "/auth", raw=b"[" * 4000)
    assert status == 400
