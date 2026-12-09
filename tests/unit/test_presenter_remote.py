"""Presenter Remote: pairing, approval, token separation from viewers, command dedupe and the
build-aware Next / Previous bridge, over the real Classroom Share server on 127.0.0.1."""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from application.classroom_page import render_page
from application.presenter_remote import PresenterRemoteService, RemoteViewState, neighbour, next_action_kind
from application.presenter_remote_page import render_remote_page
from contracts.enums import BackendMode, SessionState
from contracts.view_states import PresentationViewState, SlideSummary
from domain.classroom_share import ShareSnapshot
from domain.presenter_remote import (
    APPROVAL_TTL_S,
    CHALLENGE_TTL_S,
    CODE_ALPHABET,
    MAX_CODE_ATTEMPTS,
    CommandLog,
    PairingBook,
    device_label,
    new_code,
    normalise_code,
    parse_command,
)
from infrastructure.network.lan_server import ClassroomServer
from tests.fakes.raw_http import request as raw_request


# ---------------------------------------------------------------- domain

def test_code_alphabet_and_normalising():
    code = new_code()
    assert len(code) == 6 and set(code) <= set(CODE_ALPHABET)
    assert not set("01ILO") & set(CODE_ALPHABET)  # nothing easy to misread
    assert normalise_code(" abc-def ") == "ABCDEF"
    assert "iPhone" in device_label("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)")


def test_pairing_with_qr_key_needs_approval_and_token_is_delivered_once():
    book = PairingBook()
    ch = book.begin(0.0)
    status, pid = book.submit(key=ch.key, device="Phone", now=1.0)
    assert status == "waiting" and pid
    assert book.poll(pid, 2.0)[0] == "waiting"
    assert book.authorise("anything", 2.0) is None
    s = book.approve(3.0)
    assert s is not None
    st, tok, sid = book.poll(pid, 4.0)
    assert st == "approved" and tok == s.token and sid == s.session_id
    assert book.poll(pid, 5.0)[0] == "expired"  # never handed out twice
    assert book.authorise(tok, 6.0) is s
    assert book.submit(key=ch.key, device="Other", now=7.0)[0] == "expired"  # one-time
    book.revoke()
    assert book.authorise(tok, 8.0) is None


def test_short_code_attempts_expiry_and_rejection():
    book = PairingBook()
    ch = book.begin(0.0)
    for _ in range(MAX_CODE_ATTEMPTS - 1):
        assert book.submit(code="ZZZZZZ" if ch.code != "ZZZZZZ" else "YYYYYY", device="x", now=1.0)[0] == "wrong_code"
    assert book.submit(code="ZZZZZZ" if ch.code != "ZZZZZZ" else "YYYYYY", device="x", now=1.0)[0] == "locked"
    assert book.submit(code=ch.code, device="x", now=1.0)[0] == "locked"  # even the right code now

    ch = book.begin(10.0)
    assert book.submit(code=ch.code.lower(), device="x", now=10.0 + CHALLENGE_TTL_S + 1)[0] == "expired"

    ch = book.begin(200.0)
    _st, pid = book.submit(code=ch.code, device="x", now=201.0)
    book.reject()
    assert book.poll(pid, 202.0)[0] == "rejected" and book.approve(203.0) is None

    ch = book.begin(300.0)
    _st, pid = book.submit(code=ch.code, device="x", now=301.0)
    assert book.approve(301.0 + APPROVAL_TTL_S + 1) is None  # approval came too late
    assert book.poll(pid, 301.0 + APPROVAL_TTL_S + 1)[0] == "expired"


def test_parse_command_and_dedupe_log():
    assert parse_command({"command_id": "abc12345", "action": "next"}, 9)[0].action == "next"
    assert parse_command({"command_id": "abc12345", "action": "goto", "slide": 9}, 9)[0].slide == 9
    assert parse_command({"command_id": "abc12345", "action": "goto", "slide": 10}, 9) == (None, "invalid_slide")
    assert parse_command({"command_id": "abc12345", "action": "rm -rf"}, 9) == (None, "invalid_action")
    assert parse_command({"command_id": "<bad id>", "action": "next"}, 9)[0] is None
    assert parse_command(None, 9)[0] is None
    log = CommandLog()
    assert log.claim("abc12345", 0.0) is None
    assert log.claim("abc12345", 0.1)["status"] == "command_pending"
    log.settle("abc12345", {"status": "accepted"}, 0.2)
    assert log.claim("abc12345", 0.3)["status"] == "accepted"


# ---------------------------------------------------------------- show-order helpers

def _state(**kw) -> PresentationViewState:
    slides = tuple(SlideSummary(i, f"Slide {i}", hidden=(i == 3)) for i in range(1, 6))
    base = dict(deck_name="Week3.pptx", backend_mode=BackendMode.COM_LIVE, session_state=SessionState.RUNNING,
                slide_index=2, slide_count=5, step_index=0, step_count=2, slides=slides)
    base.update(kw)
    return PresentationViewState(**base)


def test_next_action_kind_and_hidden_slides():
    assert next_action_kind(_state()) == "build"
    assert next_action_kind(_state(step_index=2)) == "slide"
    assert neighbour(_state(), +1) == 4  # slide 3 is hidden in the show
    assert neighbour(_state(session_state=SessionState.READY), +1) == 3
    assert next_action_kind(_state(slide_index=5, step_index=None, step_count=None)) == "end"
    assert next_action_kind(_state(step_index=None, step_count=None)) == "unknown"
    assert next_action_kind(_state(end_of_show=True)) == "boundary"


# ---------------------------------------------------------------- service with a fake presentation

class FakePresentation:
    def __init__(self, tmp: Path):
        self.st = _state(step_index=0, step_count=1)
        self.calls = []
        self.tmp = tmp

    def view_state(self):
        return self.st

    def next_step(self):
        self.calls.append("next")
        st = self.st
        if st.step_index is not None and st.step_index < st.step_count:
            self.st = dataclasses.replace(st, step_index=st.step_index + 1)
        else:
            self.st = dataclasses.replace(st, slide_index=neighbour(st, +1) or st.slide_index, step_index=0)
        return "ok"

    def previous_step(self):
        self.calls.append("previous")
        self.st = dataclasses.replace(self.st, slide_index=max(1, self.st.slide_index - 1), step_index=0)
        return "ok"

    def goto_slide(self, n):
        self.calls.append(f"goto {n}")
        self.st = dataclasses.replace(self.st, slide_index=n, step_index=0)

    def preview_path(self, n):
        p = self.tmp / f"slide_{n}.png"
        p.write_bytes(b"\x89PNG" + bytes([n]))
        return str(p)


@pytest.fixture
def remote(tmp_path):
    t = [0.0]
    pres = FakePresentation(tmp_path)
    pub = []
    svc = PresenterRemoteService(clock=lambda: t[0], gui_dispatch=lambda f: f(), presentation=pres,
                                 page=render_remote_page, publish=pub.append,
                                 share_url=lambda: "http://127.0.0.1:9", share_active=lambda: True)
    svc.on_presentation(pres.view_state())
    return svc, pres, pub, t


def _pair(svc) -> str:
    vs = svc.begin_pairing()
    key = vs.url.split("#k=", 1)[1]
    st, _ct, body = svc.handle("POST", "/remote/pair", "", None, {"key": key}, "Mozilla (Android 14; Pixel 8)")
    assert st == 202
    pid = json.loads(body)["pair_id"]
    assert svc.view_state().pending_device
    assert svc.approve()
    st, _ct, body = svc.handle("POST", "/remote/pair/status", "", None, {"pair_id": pid}, "")
    return json.loads(body)["token"]


def _cmd(svc, tok, action, cid, **extra):
    body = {"command_id": cid, "action": action}
    body.update(extra)
    st, _ct, raw = svc.handle("POST", "/remote/command", "", tok, body, "")
    return st, json.loads(raw)


def test_service_pairs_and_runs_build_aware_commands(remote):
    svc, pres, pub, _t = remote
    vs = svc.begin_pairing()
    assert isinstance(pub[-1], RemoteViewState) and vs.url.startswith("http://127.0.0.1:9/remote#k=")
    assert vs.plain_url == "http://127.0.0.1:9/remote" and len(vs.code) == 6
    tok = _pair(svc)
    assert svc.view_state().connected_device
    st, _ct, raw = svc.handle("GET", "/remote/state", "", tok, None, "")
    snap = json.loads(raw)
    assert st == 200 and snap["current_slide"] == 2 and snap["next_action_kind"] == "build"
    rev = snap["revision"]
    st, res = _cmd(svc, tok, "next", "cmd-0001", expected_revision=rev)
    assert st == 200 and res["status"] == "accepted" and res["state"]["click_index"] == 1
    st, again = _cmd(svc, tok, "next", "cmd-0001", expected_revision=rev)
    assert again["duplicate"] is True and pres.calls == ["next"]  # a retried tap never advances twice
    st, res = _cmd(svc, tok, "next", "cmd-0002", expected_revision=rev)
    assert res["status"] == "stale_revision" and pres.calls == ["next"]
    st, res = _cmd(svc, tok, "goto", "cmd-0003", slide=5)
    assert res["status"] == "accepted" and pres.calls[-1] == "goto 5" and res["state"]["current_slide"] == 5
    assert _cmd(svc, tok, "goto", "cmd-0004", slide=99)[1]["status"] == "invalid_slide"
    st, _ct, raw = svc.handle("GET", "/remote/slides", "", tok, None, "")
    assert [s["n"] for s in json.loads(raw)["slides"]] == [1, 2, 3, 4, 5]


def test_thumbnails_render_on_the_ui_thread_and_are_cached(remote):
    svc, _pres, _pub, _t = remote
    tok = _pair(svc)
    st, ct, data = svc.handle("GET", "/remote/thumb", "n=2", tok, None, "")
    assert st == 202  # queued (synchronous dispatch already rendered it)
    st, ct, data = svc.handle("GET", "/remote/thumb", "n=2", tok, None, "")
    assert st == 200 and ct == "image/png" and data.startswith(b"\x89PNG")
    assert svc.handle("GET", "/remote/thumb", "n=99", tok, None, "")[0] == 404
    assert svc.handle("GET", "/remote/thumb", "n=../x", tok, None, "")[0] == 400


def test_unpaired_and_revoked_phones_get_nothing(remote):
    svc, pres, _pub, _t = remote
    for route in ("/remote/state", "/remote/slides"):
        assert svc.handle("GET", route, "", None, None, "")[0] == 401
        assert svc.handle("GET", route, "", "forged-token", None, "")[0] == 401
    assert _cmd(svc, "forged", "next", "cmd-0009")[0] == 401 and pres.calls == []
    tok = _pair(svc)
    svc.revoke()
    assert svc.handle("GET", "/remote/state", "", tok, None, "")[0] == 401
    tok = _pair(svc)
    assert svc.handle("POST", "/remote/bye", "", tok, {}, "")[0] == 200
    assert svc.handle("GET", "/remote/state", "", tok, None, "")[0] == 401


def test_remote_page_is_offline_and_textcontent_only():
    page = render_remote_page()
    assert "<script src" not in page and "http://" not in page and "https://" not in page
    assert "innerHTML" not in page and "textContent" in page and "X-PW-Remote" in page
    assert "do not share" in page.lower()


# ---------------------------------------------------------------- over the real server

def test_viewer_tokens_never_reach_the_remote_and_stop_kills_it(tmp_path):
    t = [0.0]
    pres = FakePresentation(tmp_path)
    svc = PresenterRemoteService(clock=lambda: t[0], gui_dispatch=lambda f: f(), presentation=pres,
                                 page=render_remote_page, share_url=lambda: "http://127.0.0.1:9")
    svc.on_presentation(pres.view_state())
    snap = ShareSnapshot(version=1, deck="Week3.pptx").to_public_dict()
    srv = ClassroomServer("127.0.0.1", 0, "246810", lambda: snap, render_page(), clock=lambda: t[0], remote=svc)
    srv.start()
    host, port = srv.address

    def req(method, path, body=None, headers=None):
        h = {"Content-Type": "application/json"}
        h.update(headers or {})
        return raw_request(host, port, method, path, json.dumps(body).encode() if body is not None else None, h)

    try:
        status, page, hdrs = req("GET", "/remote")
        assert status == 200 and b"ReplSlide remote" in page and "default-src 'none'" in hdrs["Content-Security-Policy"]
        viewer = json.loads(req("POST", "/auth", {"pin": "246810"})[1])["token"]
        # A student's token, in either header, is not a presenter token.
        assert req("GET", "/remote/state", headers={"X-PW-Token": viewer})[0] == 401
        assert req("GET", "/remote/state", headers={"X-PW-Remote": viewer})[0] == 401
        cmd = {"command_id": "cmd-1234", "action": "next"}
        assert req("POST", "/remote/command", cmd, headers={"X-PW-Remote": viewer})[0] == 401
        assert pres.calls == []
        # The presenter token does not open the student routes either.
        tok = _pair(svc)
        assert req("GET", "/state", headers={"X-PW-Token": tok})[0] == 401
        status, body, _ = req("POST", "/remote/command", cmd, headers={"X-PW-Remote": tok})
        assert status == 200 and json.loads(body)["status"] == "accepted" and pres.calls == ["next"]
        assert req("GET", "/remote/../state", headers={"X-PW-Remote": tok})[0] == 404
    finally:
        svc.revoke()  # what Stop Sharing does
        srv.stop()
    assert svc.book.authorise(tok, t[0]) is None
