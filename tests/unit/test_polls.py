"""P3-25 polls: aggregation, duplicate votes, closing mid-vote, anonymity, HTTP voting."""
from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from application.classroom_page import render_page
from application.classroom_share import ClassroomShareService
from application.polls import POLL_JS, VOTE_ROUTE, PollService
from contracts.testing import FakeClock, FakeScheduler
from domain.classroom_share import ShareSnapshot
from domain.polls import Poll, PollError, public_view, results_record
from infrastructure.network.lan_server import ClassroomServer
from tests.fakes.raw_http import request as raw_request


def test_multiple_choice_aggregation_in_option_order():
    p = Poll("What prints?", "predict", ("3", "6", "9"))
    for tok, ans in (("a", 1), ("b", 1), ("c", 2), ("d", "0")):
        p.vote(tok, ans)
    r = p.results()
    assert r.counts == (("3", 1), ("6", 2), ("9", 1)) and r.total == 4


def test_short_answers_are_normalised_and_bucketed():
    p = Poll("Big-O of bubble sort?", "exit_ticket")
    for i, ans in enumerate(["O(n^2)", "  o(N^2) ", "O(n^2)", "n log n"] + [f"x{i}" for i in range(20)]):
        p.vote(f"t{i}", ans)
    r = p.results()
    assert r.counts[0] == ("o(n^2)", 3) and r.total == 24
    assert r.counts[-1][0] == "(other answers)" and sum(n for _, n in r.counts) == 24


def test_duplicate_vote_from_the_same_device_is_refused():
    p = Poll("Q?", "predict", ("yes", "no"))
    p.vote("tok", 0)
    with pytest.raises(PollError) as e:
        p.vote("tok", 1)
    assert e.value.code == 409 and p.results().counts == (("yes", 1), ("no", 0))


def test_bad_answers_are_refused():
    p = Poll("Q?", "predict", ("a", "b"))
    for bad in (None, "x", 5, -1):
        with pytest.raises(PollError):
            p.vote("t", bad)
    with pytest.raises(PollError):
        Poll("Q?", "first_minute").vote("t", "   ")
    with pytest.raises(PollError):
        p.vote("", 0)
    for kwargs in ({"question": " "}, {"question": "Q", "options": ("only",)}, {"question": "Q", "options": ("a", "A")},
                   {"question": "Q", "kind": "quiz"}):
        with pytest.raises(ValueError):
            Poll(**kwargs)


def test_poll_closing_mid_vote_counts_only_votes_before_close():
    p = Poll("Q?", "predict", ("a", "b"))
    barrier = threading.Barrier(41)
    outcomes = []
    lock = threading.Lock()

    def voter(i):
        barrier.wait()
        try:
            p.vote(f"dev{i}", i % 2)
            ok = True
        except PollError as exc:
            ok = exc.code
        with lock:
            outcomes.append(ok)

    threads = [threading.Thread(target=voter, args=(i,)) for i in range(40)]
    for t in threads:
        t.start()
    barrier.wait()
    p.close()
    for t in threads:
        t.join()
    accepted = sum(1 for o in outcomes if o is True)
    assert all(o is True or o == 409 for o in outcomes)
    assert p.results().total == accepted and not p.results().open
    with pytest.raises(PollError) as e:
        p.vote("late", 0)
    assert "closed" in str(e.value)


def test_students_see_counts_only_after_reveal_and_saved_form_has_no_identities():
    p = Poll("Q?", "predict", ("a", "b"))
    p.vote("secret-token-1", 0)
    v = public_view(p)
    assert "counts" not in v and v["options"] == ["a", "b"]
    p.reveal()
    assert public_view(p)["counts"] == [["a", 1], ["b", 0]]
    rec = json.dumps(results_record(p.results(), "2026-12-07T10:00"))
    assert "secret-token" not in rec and '"total": 1' in rec
    p.forget_devices()
    assert not p.has_voted("secret-token-1") and p.results().total == 1


def test_page_carries_the_poll_ui_without_external_code():
    page = render_page(POLL_JS)
    assert "renderExtra" in page and "/poll/vote" in page and "innerHTML" not in page and "https://" not in page


# ---------------------------------------------------------------- end to end over loopback

def test_vote_over_http_duplicate_and_closed(tmp_path: Path):
    clock = FakeClock()
    sched = FakeScheduler(clock)
    pub = []
    share = ClassroomShareService(lambda *a, **k: ClassroomServer(*a, **k), lambda o: ShareSnapshot(),
                                  lambda: render_page(POLL_JS), lambda: clock.monotonic(), sched, pub.append)
    polls = PollService(share, pub.append, lambda fn: fn(), lambda: tmp_path / ".pw" / "poll_results.jsonl",
                        now_iso=lambda: "2026-12-07T10:00")
    with pytest.raises(PollError):
        polls.start("Q?", "predict", ("a", "b"))  # needs sharing
    st = share.start("127.0.0.1", port=0)
    try:
        host, port = share._server.address
        J = {"Content-Type": "application/json"}

        def post(path, body, tok=None):
            h = dict(J, **({"X-PW-Token": tok} if tok else {}))
            s, b, _ = raw_request(host, port, "POST", path, json.dumps(body).encode(), h)
            return s, json.loads(b or b"{}")

        def state(tok):
            s, b, _ = raw_request(host, port, "GET", "/state", None, {"X-PW-Token": tok})
            return json.loads(b)

        t1 = post("/auth", {"pin": st.pin})[1]["token"]
        t2 = post("/auth", {"pin": st.pin})[1]["token"]
        poll = polls.start("What prints?", "predict", ("3", "6"))
        assert state(t1)["extra"]["poll"]["question"] == "What prints?"
        assert post(VOTE_ROUTE, {"poll": poll.id, "answer": 1})[0] == 401  # no token
        assert post(VOTE_ROUTE, {"poll": poll.id, "answer": 1}, t1)[0] == 200
        assert post(VOTE_ROUTE, {"poll": poll.id, "answer": 0}, t1)[0] == 409  # one answer per device
        assert post(VOTE_ROUTE, {"poll": "stale", "answer": 0}, t2)[0] == 409
        assert "counts" not in state(t2)["extra"]["poll"]
        polls.close()
        assert post(VOTE_ROUTE, {"poll": poll.id, "answer": 0}, t2) == (409, {"error": "This poll has closed."})
        polls.reveal()
        assert state(t2)["extra"]["poll"]["counts"] == [["3", 0], ["6", 1]]
        path = polls.save_results()
        saved = path.read_text(encoding="utf-8")
        assert '"total": 1' in saved and t1 not in saved and t2 not in saved
        polls.end()
        assert state(t1)["extra"]["poll"] == {}
    finally:
        share.stop()
