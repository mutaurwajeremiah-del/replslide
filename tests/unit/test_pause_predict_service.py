"""A11 Pause & Predict service (Build File 3.1.13): phones vote over a real loopback Classroom
Share, the lecturer sees counts privately, vote again, reveal, compare with the output, save
aggregates only. Each simulated phone connects from its own loopback address, as phones in
a lecture room have their own addresses (the server's per-address limits stay as shipped)."""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from application.classroom_page import render_page
from application.classroom_share import ClassroomShareService
from application.pause_predict import PredictService, PredictViewState
from application.polls import POLL_JS, VOTE_ROUTE, PollService, PollViewState
from contracts.testing import FakeClock, FakeScheduler
from domain.classroom_share import ShareSnapshot
from infrastructure.network.lan_server import ClassroomServer
from tests.fakes.raw_http import request as raw_request

OPTIONS = ("[12, 8, 42]", "[8, 12, 42]", "error")


class _Bus:
    def __init__(self) -> None:
        self.seen: list = []
        self._subs: list = []
        self.lock = threading.Lock()

    def subscribe(self, kind, fn) -> None:
        self._subs.append((kind, fn))

    def publish(self, ev) -> None:
        with self.lock:
            self.seen.append((time.perf_counter(), ev))
        for kind, fn in self._subs:
            if isinstance(ev, kind):
                fn(ev)

    def last(self, kind):
        return next((e for _t, e in reversed(self.seen) if isinstance(e, kind)), None)


@pytest.fixture()
def room(tmp_path: Path):
    clock = FakeClock()
    bus = _Bus()
    share = ClassroomShareService(lambda *a, **k: ClassroomServer(*a, **k), lambda o: ShareSnapshot(),
                                  lambda: render_page(POLL_JS), lambda: clock.monotonic(), FakeScheduler(clock), bus.publish)
    polls = PollService(share, bus.publish, lambda fn: fn(), lambda: tmp_path / ".pw" / "poll_results.jsonl",
                        now_iso=lambda: "2026-12-17T14:00+02:00")
    svc = PredictService(polls, share, bus.publish, lambda: tmp_path / ".pw" / "predict_results.jsonl",
                         now_iso=lambda: "2026-12-17T14:05+02:00")
    bus.subscribe(PollViewState, svc.on_poll)
    yield share, polls, svc, bus, tmp_path
    share.stop()


def _phones(share, n: int):
    st = share.view_state()
    host, port = share._server.address
    J = {"Content-Type": "application/json"}

    def post(src, path, body, tok=None):
        h = dict(J, **({"X-PW-Token": tok} if tok else {}))
        s, b, _ = raw_request(host, port, "POST", path, json.dumps(body).encode(), h, source=src)
        return s, json.loads(b or b"{}")

    phones = []
    for i in range(n):
        src = f"127.0.0.{i + 2}"
        tok = post(src, "/auth", {"pin": st.pin})[1]["token"]
        phones.append((src, tok))
    return phones, post


def test_sixty_phones_vote_within_ten_seconds_and_counts_stay_private(room) -> None:
    share, polls, svc, bus, _ = room
    share.start("127.0.0.1", port=0)
    phones, post = _phones(share, 60)
    assert svc.start("What does this print?", OPTIONS).students == 60
    pid = polls.poll.id
    want = [i % 3 for i in range(60)]  # 20 / 20 / 20

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=60) as pool:
        codes = list(pool.map(lambda pv: post(pv[0][0], VOTE_ROUTE, {"poll": pid, "answer": pv[1]}, pv[0][1])[0],
                              zip(phones, want)))
    took = time.perf_counter() - t0
    assert codes == [200] * 60
    assert took < 10.0, f"60 votes took {took:.1f} s"
    st = svc.view_state()
    assert st.counts == (20, 20, 20) and st.total == 60
    # private: students see no counts before Reveal
    host, port = share._server.address
    s, b, _ = raw_request(host, port, "GET", "/state", None, {"X-PW-Token": phones[0][1]}, source=phones[0][0])
    assert "counts" not in json.loads(b)["extra"]["poll"]


def test_reveal_reaches_the_phones_under_300_ms(room) -> None:
    share, polls, svc, bus, _ = room
    share.start("127.0.0.1", port=0)
    phones, post = _phones(share, 3)
    svc.start("What does this print?", OPTIONS)
    for (src, tok), a in zip(phones, (0, 0, 2)):
        assert post(src, VOTE_ROUTE, {"poll": polls.poll.id, "answer": a}, tok)[0] == 200
    host, port = share._server.address
    t0 = time.perf_counter()
    svc.reveal()
    s, b, _ = raw_request(host, port, "GET", "/state", None, {"X-PW-Token": phones[1][1]}, source=phones[1][0])
    latency_ms = (time.perf_counter() - t0) * 1000
    assert json.loads(b)["extra"]["poll"]["counts"] == [[OPTIONS[0], 2], [OPTIONS[1], 0], [OPTIONS[2], 1]]
    assert latency_ms < 300, f"reveal took {latency_ms:.0f} ms"
    assert svc.view_state().revealed


def test_vote_again_keeps_vote_one_and_starts_a_fresh_phone_poll(room) -> None:
    share, polls, svc, bus, _ = room
    share.start("127.0.0.1", port=0)
    phones, post = _phones(share, 4)
    svc.start("What does this print?", OPTIONS)
    first = polls.poll.id
    for (src, tok), a in zip(phones, (1, 1, 1, 0)):
        post(src, VOTE_ROUTE, {"poll": first, "answer": a}, tok)
    svc.revote()
    assert polls.poll is not None and polls.poll.id != first, "phones vote again on a new poll"
    assert post(phones[0][0], VOTE_ROUTE, {"poll": first, "answer": 0}, phones[0][1])[0] == 409
    for (src, tok), a in zip(phones, (0, 0, 0, 1)):
        assert post(src, VOTE_ROUTE, {"poll": polls.poll.id, "answer": a}, tok)[0] == 200
    st = svc.view_state()
    assert st.vote1 == (1, 3, 0) and st.vote2 == (3, 1, 0) and st.phase == "vote2"


def test_no_share_means_show_of_hands_only_and_nothing_invented(room) -> None:
    share, polls, svc, bus, _ = room
    st = svc.start("What does this print?", OPTIONS)
    assert polls.poll is None and not st.phones
    assert st.counts == (0, 0, 0) and st.total == 0
    svc.set_hands((12, 3, 1))
    svc.reveal()
    st = svc.view_state()
    assert st.shown == (12, 3, 1) and st.revealed


def test_share_with_no_students_says_so(room) -> None:
    share, polls, svc, bus, _ = room
    share.start("127.0.0.1", port=0)
    st = svc.start("What does this print?", OPTIONS)
    assert st.phones and st.students == 0


def test_output_match_and_end_saves_aggregates_only(room) -> None:
    share, polls, svc, bus, tmp = room
    share.start("127.0.0.1", port=0)
    phones, post = _phones(share, 2)
    svc.start("What does this print?", OPTIONS, explanation="Bubble sort moves 42 to the end first.")
    for (src, tok), a in zip(phones, (0, 1)):
        post(src, VOTE_ROUTE, {"poll": polls.poll.id, "answer": a}, tok)
    svc.reveal()
    svc.record_output("12 8 42\n")
    st = svc.view_state()
    assert st.match_text == "Output matches A" and st.matched == 0
    assert st.explanation.startswith("Bubble sort")
    path = svc.end()
    assert polls.poll is None and not svc.view_state().active
    rec = json.loads(path.read_text(encoding="utf-8").strip())
    assert rec["vote1"] == [1, 1, 0] and rec["matched"] == "A"
    text = path.read_text(encoding="utf-8")
    assert all(tok not in text for _s, tok in phones) and "127.0.0" not in text


def test_end_with_no_votes_saves_nothing(room) -> None:
    share, polls, svc, bus, tmp = room
    svc.start("What does this print?", OPTIONS)
    assert svc.end() is None
    assert not (tmp / ".pw" / "predict_results.jsonl").exists()


def test_stopping_share_keeps_the_round_with_hands(room) -> None:
    share, polls, svc, bus, _ = room
    share.start("127.0.0.1", port=0)
    svc.start("What does this print?", OPTIONS)
    polls.end()  # sharing stopped: the poll goes, the round stays
    svc.on_poll(PollViewState(None))
    svc.set_hands((1, 2, 3))
    assert svc.view_state().active and svc.view_state().counts == (1, 2, 3)


def test_view_state_type_and_idle() -> None:
    assert PredictViewState().active is False
