"""Stage 4 (v2.7.0) Batch D security threat & functional tests: R3-7 Submissions & Quizzes.

Written test-first BEFORE production code.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest


class _Clock:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


def test_submission_threat_cases_and_sandbox(tmp_path: Path) -> None:
    from application.submissions import SubmissionService
    from domain.submissions import (
        MAX_SUBMISSION_BYTES,
        sanitize_student_id,
        sanitize_submission_filename,
    )

    clock = _Clock()
    svc = SubmissionService(lambda: tmp_path, clock=clock)
    session_code = svc.start_session("lab01")
    assert session_code

    # 1. Path traversal / reserved Windows names / disallowed extensions rejected
    bad_names = [
        r"..\..\x.py",
        "../evil.py",
        r"C:\evil.py",
        "sub/evil.py",
        "CON.py",
        "a\x00.py",
        "drop.exe",
        "script.ps1",
        "run.bat",
        "lib.dll",
        "",
    ]
    for name in bad_names:
        with pytest.raises(ValueError):
            sanitize_submission_filename(name)

    for sid in ("../admin", "a/b", "CON", "a\x00b", ""):
        with pytest.raises(ValueError):
            sanitize_student_id(sid)

    # 2. Huge submission rejected (> 32 KB), nothing written
    code_huge, _ = svc.handle_submit(
        "10.0.0.2",
        {
            "session_code": session_code,
            "student_id": "s01",
            "filename": "big.py",
            "code": "x = 1\n" * (MAX_SUBMISSION_BYTES // 4),
        },
        "tok1",
    )
    assert code_huge in (400, 413)
    assert svc.list_submissions() == []

    # 3. Wrong session code rejected
    code_bad_pin, _ = svc.handle_submit(
        "10.0.0.2",
        {"session_code": "WRONG1", "student_id": "s01", "filename": "a.py", "code": "print(1)\n"},
        "tok1",
    )
    assert code_bad_pin == 403

    # 4. Path traversal via HTTP payload rejected, zero files outside submissions/
    code_trav, _ = svc.handle_submit(
        "10.0.0.2",
        {"session_code": session_code, "student_id": "s01", "filename": r"..\..\escape.py", "code": "print(1)\n"},
        "tok1",
    )
    assert code_trav == 400
    assert not (tmp_path / "escape.py").exists()

    # 5. Valid submission stored cleanly & NEVER auto-executed on arrival
    sentinel = tmp_path / "pwned.txt"
    payload = f'open(r"{sentinel}", "w").write("PWNED")\n'
    code_ok, resp = svc.handle_submit(
        "10.0.0.2",
        {"session_code": session_code, "student_id": "alice", "filename": "solution.py", "code": payload},
        "tok1",
    )
    assert code_ok == 200 and resp["ok"] is True
    assert not sentinel.exists()  # NEVER auto-runs!

    subs = svc.list_submissions()
    assert len(subs) == 1
    assert svc.read_submission(subs[0].sub_id) == payload
    diff = svc.diff_against_reference(subs[0].sub_id, "print('reference')\n")
    assert "reference" in diff and "PWNED" in diff

    # 6. Rate limiting stops submission floods from same IP
    codes = []
    for i in range(15):
        c, _ = svc.handle_submit(
            "10.0.0.99",
            {"session_code": session_code, "student_id": f"flood{i}", "filename": "a.py", "code": "x=1\n"},
            f"tokf{i}",
        )
        codes.append(c)
    assert 429 in codes

    # 7. Closing session closes the endpoint
    svc.close_session()
    code_closed, _ = svc.handle_submit(
        "10.0.0.3",
        {"session_code": session_code, "student_id": "bob", "filename": "b.py", "code": "x=2\n"},
        "tok2",
    )
    assert code_closed in (404, 409)


def test_quiz_loads_conceptest_poll_json_scores_and_csv_safe(tmp_path: Path) -> None:
    from application.submissions import QuizService
    from domain.submissions import QuizSpec

    poll_json = tmp_path / "conceptest_poll.json"
    poll_json.write_text(
        json.dumps(
            [
                {
                    "id": "p1",
                    "question": "Time complexity of binary search?",
                    "options": ["O(1)", "O(log n)", "O(n)"],
                    "correct_option": "O(log n)",
                },
                {
                    "id": "p2",
                    "question": "=CMD('calc') evil option check",
                    "options": ["=1+1", "Safe"],
                    "correct_option": "Safe",
                },
            ]
        ),
        encoding="utf-8",
    )
    spec = QuizSpec.from_conceptest_poll_json(poll_json)
    assert len(spec.questions) == 2

    qsvc = QuizService()
    qsvc.load_spec(spec)
    c1, _ = qsvc.handle_vote({"question_idx": 0, "answer": 1}, "stu1")
    c2, _ = qsvc.handle_vote({"question_idx": 0, "answer": 2}, "stu2")
    assert c1 == 200 and c2 == 200
    # duplicate vote refused
    c_dup, _ = qsvc.handle_vote({"question_idx": 0, "answer": 0}, "stu1")
    assert c_dup == 409

    summary = qsvc.summary()
    assert summary["questions"][0]["total"] == 2
    assert summary["questions"][0]["correct_count"] == 1

    csv_out = tmp_path / "quiz.csv"
    qsvc.export_csv(csv_out)
    text = csv_out.read_text(encoding="utf-8")
    # Formula injection neutralized with leading apostrophe
    assert "'=CMD" in text


def test_lan_server_submit_code_and_deep_json_rejected(tmp_path: Path) -> None:
    from application.submissions import SubmissionService
    from infrastructure.network.lan_server import ClassroomServer

    clock = _Clock()
    sub_svc = SubmissionService(lambda: tmp_path, clock=clock)
    code = sub_svc.start_session("live01")

    def hook(path: str, body: dict, token: str):
        if path == "/submit/code":
            return sub_svc.handle_submit("127.0.0.1", body, token)
        return 404, {"error": "Not found"}

    srv = ClassroomServer(
        "127.0.0.1",
        0,
        "123456",
        lambda: {},
        "<html></html>",
        clock=clock,
        post_hook=hook,
        extra_post_routes=frozenset({"/submit/code"}),
        route_max_body={"/submit/code": 48 * 1024},
    )
    srv.start()
    try:
        host, port = srv.address
        base = f"http://{host}:{port}"

        def post(path: str, raw: bytes, token: str = ""):
            headers = {"Content-Type": "application/json"}
            if token:
                headers["X-PW-Token"] = token
            req = urllib.request.Request(base + path, data=raw, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                return exc.code, json.loads(exc.read().decode("utf-8"))

        st_auth, data_auth = post("/auth", json.dumps({"pin": "123456"}).encode("utf-8"))
        assert st_auth == 200
        tok = data_auth["token"]

        # Deep JSON rejected with 400
        deep = ("{" * 1500 + "}" * 1500).encode("utf-8")
        st_deep, _ = post("/submit/code", deep, tok)
        assert st_deep == 400

        # Valid code submission accepted
        ok_body = json.dumps({"session_code": code, "student_id": "s42", "filename": "ans.py", "code": "print(42)\n"}).encode("utf-8")
        st_ok, _ = post("/submit/code", ok_body, tok)
        assert st_ok == 200
        assert len(sub_svc.list_submissions()) == 1

        # Existing oversized /auth still rejected at 4096 bytes
        st_big_auth, _ = post("/auth", (b'{"x":"' + b"a" * 5000 + b'"}'))
        assert st_big_auth == 413
    finally:
        srv.stop()
