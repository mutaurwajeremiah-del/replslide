"""v2.8.1 audit: student work is never overwritten and hostile input never crashes (R3-7)."""
from __future__ import annotations

import threading
from pathlib import Path

import pytest

from application.submissions import QuizService, SubmissionService
from domain.submissions import QuizSpec, sanitize_student_id, sanitize_submission_filename


class _Client:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.svc = SubmissionService(lambda: root, clock=lambda: 0.0, max_per_window=10**6)
        self.code = self.svc.start_session()

    def send(self, token: str = "tokA", ip: str = "10.0.0.2", **over):
        body = {"session_code": self.code, "student_id": "alice", "filename": "a.py", "code": "x = 1\n"}
        body.update(over)
        return self.svc.handle_submit(ip, body, token)

    def saved(self) -> list[str]:
        return sorted(p.read_text(encoding="utf-8") for p in (self.root / "submissions").rglob("*") if p.is_file())


@pytest.fixture
def client(tmp_path: Path) -> _Client:
    return _Client(tmp_path)


def test_another_student_using_the_same_name_cannot_overwrite_work(client: _Client) -> None:
    assert client.send("tokA", code="ALICE")[0] == 200
    assert client.send("tokB", ip="10.0.0.3", code="MALLORY")[0] == 200
    assert client.saved() == ["ALICE", "MALLORY"]
    first, second = client.svc.list_submissions()
    assert client.svc.read_submission(first.sub_id) == "ALICE"
    assert client.svc.read_submission(second.sub_id) == "MALLORY"
    assert (first.name_shared, second.name_shared) == (False, True)


def test_resubmitting_keeps_every_attempt(client: _Client) -> None:
    client.send(code="FIRST")
    client.send(code="SECOND")
    assert client.saved() == ["FIRST", "SECOND"]
    assert [s.name_shared for s in client.svc.list_submissions()] == [False, False]


def test_a_new_class_keeps_the_previous_class_files(client: _Client) -> None:
    client.send(code="MONDAY")
    client.code = client.svc.start_session()
    client.send(code="TUESDAY")
    assert client.saved() == ["MONDAY", "TUESDAY"]


def test_simultaneous_submissions_all_survive(client: _Client) -> None:
    barrier = threading.Barrier(12)

    def go(i: int) -> None:
        barrier.wait()
        client.send(f"tok{i}", ip=f"10.0.0.{i}", code=f"work {i}")

    threads = [threading.Thread(target=go, args=(i,)) for i in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert client.saved() == sorted(f"work {i}" for i in range(12))


def test_a_failed_save_tells_the_student_instead_of_crashing(client: _Client, monkeypatch) -> None:
    from contracts.errors import PersistenceError

    def full_disk(*_a, **_k):
        raise PersistenceError("WRITE_FAILED", "Could not write.", "retry")

    monkeypatch.setattr("application.submissions.atomic_write_text", full_disk)
    status, body = client.send()
    assert status == 507 and "lecturer" in body["error"]
    assert client.svc.list_submissions() == []


def test_one_device_cannot_fill_the_disk(client: _Client) -> None:
    results = [client.send("tokA", student_id=f"s{i}")[0] for i in range(200)]
    assert results.count(200) == client.svc.MAX_PER_DEVICE
    assert results[-1] == 429
    assert client.send("tokB", ip="10.0.0.3")[0] == 200


def test_a_session_has_a_total_limit(client: _Client, monkeypatch) -> None:
    monkeypatch.setattr(SubmissionService, "MAX_PER_SESSION", 3)
    results = [client.send(f"tok{i}", ip=f"10.0.0.{i}")[0] for i in range(5)]
    assert results == [200, 200, 200, 429, 429]


@pytest.mark.parametrize(
    ("field", "value", "status"),
    [("code", "\ud800", 400), ("session_code", "\u0661\u0662\u0663", 403), ("session_code", "\ud800", 403)],
)
def test_odd_text_is_refused_not_a_server_error(client: _Client, field: str, value: str, status: int) -> None:
    assert client.send(**{field: value})[0] == status


def test_names_windows_would_change_are_refused() -> None:
    with pytest.raises(ValueError):
        sanitize_student_id("alice.")
    with pytest.raises(ValueError):
        sanitize_submission_filename("con.a.py")


def _quiz(*questions) -> QuizService:
    svc = QuizService()
    svc.load_spec(QuizSpec.from_conceptest_poll_json(list(questions)))
    return svc


def test_only_the_question_on_screen_accepts_answers() -> None:
    q = {"question": "a", "options": ["1", "2"]}
    svc = _quiz(q, q)
    assert svc.handle_vote({"question_idx": 1, "answer": 0}, "t")[0] == 409
    svc.advance()
    assert svc.handle_vote({"question_idx": 1, "answer": 0}, "t")[0] == 200
    assert svc.handle_vote({"question_idx": 0, "answer": 0}, "t")[0] == 409


def test_a_question_needs_two_real_options() -> None:
    with pytest.raises(ValueError):
        _quiz({"question": "a", "options": ["only one", "  "]})
