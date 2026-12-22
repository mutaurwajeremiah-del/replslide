"""Stage 5 Hard Press (HP3-03): Round 3 hostile submissions, courses/templates, Java/JS, updates."""
from __future__ import annotations

import hashlib
import json
import threading
import time
import zipfile
from pathlib import Path

import pytest

from application.course_service import CourseService
from application.lesson_template_service import LessonTemplateService
from application.submissions import QuizService, SubmissionService
from application.update_service import UpdateService
from domain.course import parse_course_json
from domain.lesson_templates import parse_template_json, validate_safe_rel_path
from domain.submissions import (
    MAX_SUBMISSION_BYTES,
    QuizSpec,
    csv_safe_cell,
    sanitize_student_id,
    sanitize_submission_filename,
)
from domain.updates import UpdateSettings
from infrastructure.execution.diagnostics_parsers import (
    parse_java_stacktrace,
    parse_javac,
    parse_node_traceback,
)
from infrastructure.network.lan_server import ClassroomServer


# ---------------------------------------------------------------------------
# R3-7: Hostile student code submissions & quizzes
# ---------------------------------------------------------------------------

def test_submission_path_and_extension_attacks() -> None:
    bad_filenames = [
        "",
        "   ",
        "..\\..\\evil.py",
        "../secret.py",
        "sub/file.py",
        "sub\\file.py",
        "C:\\Windows\\System32\\a.py",
        "\\\\server\\share\\a.py",
        "foo.py:stream",
        "CON.py",
        "NUL.py",
        "AUX.py",
        "COM1.py",
        "LPT1.py",
        "bad\x00.py",
        "evil.exe",
        "evil.bat",
        "evil.ps1",
        "script.sh",
        "a" * 100 + ".py",
    ]
    for fn in bad_filenames:
        with pytest.raises(ValueError):
            sanitize_submission_filename(fn)

    bad_students = ["", "../admin", "a\\b", "CON", "NUL.txt", "tok\x00id", "C:evil", "s" * 80]
    for sid in bad_students:
        with pytest.raises(ValueError):
            sanitize_student_id(sid)


def test_submission_service_size_nul_auth_and_rate_limit(tmp_path: Path) -> None:
    t = [100.0]
    svc = SubmissionService(lambda: tmp_path, clock=lambda: t[0], max_per_window=3, window_s=10.0)
    code = svc.start_session("lec1")

    # Missing token -> 401
    st, _ = svc.handle_submit("127.0.0.1", {"session_code": code, "student_id": "s1", "filename": "a.py", "code": "x=1"}, "")
    assert st == 401

    # Wrong session code -> 403
    st, _ = svc.handle_submit("127.0.0.1", {"session_code": "000000" if code != "000000" else "111111", "student_id": "s1", "filename": "a.py", "code": "x=1"}, "tok")
    assert st == 403

    # Oversize (> 32 KB) -> 413
    huge = "x = 1\n" * ((MAX_SUBMISSION_BYTES // 6) + 50)
    st, _ = svc.handle_submit("127.0.0.2", {"session_code": code, "student_id": "s1", "filename": "big.py", "code": huge}, "tok")
    assert st == 413

    # NUL byte inside code -> 400
    st, _ = svc.handle_submit("127.0.0.3", {"session_code": code, "student_id": "s1", "filename": "nul.py", "code": "x=1\x00bad"}, "tok")
    assert st == 400

    # Traversal filename -> 400
    st, _ = svc.handle_submit("127.0.0.4", {"session_code": code, "student_id": "s1", "filename": "..\\evil.py", "code": "x=1"}, "tok")
    assert st == 400

    # Concurrent burst from same IP hits rate limit (429)
    results: list[int] = []
    lock = threading.Lock()

    def hit() -> None:
        s, _ = svc.handle_submit(
            "127.0.0.9",
            {"session_code": code, "student_id": "s9", "filename": "ok.py", "code": "print(1)"},
            "tok9",
        )
        with lock:
            results.append(s)

    threads = [threading.Thread(target=hit) for _ in range(10)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=5)
    assert results.count(200) == 3
    assert results.count(429) == 7

    # Stored strictly inside submissions/<session>/
    saved = list((tmp_path / "submissions").rglob("*"))
    assert all(p.resolve().is_relative_to((tmp_path / "submissions").resolve()) for p in saved)


def test_lan_server_rejects_deep_json_and_oversize_submission(tmp_path: Path) -> None:
    import urllib.error
    import urllib.request

    svc = SubmissionService(lambda: tmp_path, clock=time.monotonic)
    code = svc.start_session("lan")

    srv = ClassroomServer(
        "127.0.0.1",
        0,
        "123456",
        lambda: {"ok": True},
        "<html></html>",
        clock=time.monotonic,
        post_hook=lambda path, body, tok: svc.handle_submit("127.0.0.1", body, tok),
        extra_post_routes=frozenset({"/submit/code"}),
        route_max_body={"/submit/code": 64 * 1024},
    )
    srv.start()
    host, port = srv.address
    base = f"http://{host}:{port}"
    try:
        # Deeply nested JSON (depth 5000) must not crash server (400, never 500)
        deep = b"[" * 5000 + b"1" + b"]" * 5000
        req = urllib.request.Request(
            base + "/submit/code",
            data=deep,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                status = resp.status
        except urllib.error.HTTPError as e:
            status = e.code
        assert 400 <= status < 500, f"Unexpected HTTP status {status} on deep JSON"

        # Huge body > 64 KB cap must return 413 (never 500)
        huge = b'{"code": "' + (b"a" * (80 * 1024)) + b'"}'
        req2 = urllib.request.Request(
            base + "/submit/code",
            data=huge,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req2, timeout=5) as resp:
                status2 = resp.status
        except urllib.error.HTTPError as e:
            status2 = e.code
        assert status2 == 413
    finally:
        srv.stop()


def test_quiz_deep_json_and_csv_formula_injection(tmp_path: Path) -> None:
    deep = "[" * 5000 + "1" + "]" * 5000
    with pytest.raises(ValueError):
        QuizSpec.from_conceptest_poll_json(deep)

    assert csv_safe_cell("=CMD|' /C calc'!A0").startswith("'")
    assert csv_safe_cell("+1+1").startswith("'")
    assert csv_safe_cell("-1-1").startswith("'")
    assert csv_safe_cell("@SUM(A1)").startswith("'")

    qsvc = QuizService()
    qsvc.load_spec(
        QuizSpec.from_conceptest_poll_json(
            [{"question": "=EVIL()", "options": ["+A", "@B"], "correct_option": "+A"}]
        )
    )
    qsvc.handle_vote({"question_idx": 0, "answer": 0}, "t1")
    out = qsvc.export_csv(tmp_path / "quiz.csv").read_text(encoding="utf-8")
    assert "'=EVIL()" in out
    assert "'+A" in out


# ---------------------------------------------------------------------------
# R3-1 & R3-2: Hostile template.json & course.json
# ---------------------------------------------------------------------------

def test_hostile_template_and_course_json(tmp_path: Path) -> None:
    deep = "{" * 3000 + "}" * 3000
    with pytest.raises(ValueError):
        parse_template_json(deep)
    with pytest.raises(ValueError):
        parse_course_json(deep)

    for bad in ("../escape", "..\\escape", "C:\\abs", "/abs", "CON/a.py", "a\x00b"):
        with pytest.raises(ValueError):
            validate_safe_rel_path(bad)

    # Zip-slip in template zip must be refused
    bad_zip = tmp_path / "evil_tpl.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../../outside.py", "pwned")
    with pytest.raises(ValueError):
        LessonTemplateService().load_zip(bad_zip)

    # Course with non-string shared_assets_dir should be rejected, not coerced to "None"/"123"
    for bad_shared in (None, 123, ["a"]):
        with pytest.raises(ValueError):
            parse_course_json({"title": "CS101", "shared_assets_dir": bad_shared})

    # Missing referenced lesson folder reports exists=False cleanly
    cs = CourseService()
    cf = cs.create_course(tmp_path / "c", "CS101")
    spec = cs.add_lesson_ref(cf, title="Gone", path=tmp_path / "does_not_exist", week=1)
    assert len(spec.lessons) == 1
    assert cs.lesson_status(cf.parent, spec.lessons[0]).exists is False


# ---------------------------------------------------------------------------
# R3-3 & R3-4: Java / Node diagnostics parsers under hostile/flood input
# ---------------------------------------------------------------------------

def test_java_and_node_diagnostics_no_redos_or_crash() -> None:
    # 1 MB single line without match must finish quickly (< 2 s)
    mega = "A" * (1024 * 1024) + "\x00\r"
    t0 = time.monotonic()
    assert parse_javac(mega) == []
    assert parse_java_stacktrace(mega) == []
    assert parse_node_traceback(mega) == []
    assert (time.monotonic() - t0) < 2.0

    # Deep colon/whitespace backtracking probe
    probe = "Foo.java:" + "1" * 5000 + " error: " + " " * 5000
    t1 = time.monotonic()
    parse_javac(probe)
    assert (time.monotonic() - t1) < 2.0


# ---------------------------------------------------------------------------
# R3-8: In-app update service adversarial feed tests
# ---------------------------------------------------------------------------

def test_update_service_offline_garbage_http_error_tamper_and_downgrade(tmp_path: Path) -> None:
    # Offline mode never calls fetcher
    called = []
    svc_off = UpdateService(
        current_version="2.7.0",
        settings=UpdateSettings(offline_mode=True, auto_check=True),
        fetcher=lambda u: (called.append(u), b"{}")[1],
    )
    assert svc_off.check_for_updates().status == "offline"
    assert called == []

    # auto_check=False never calls fetcher
    svc_dis = UpdateService(
        current_version="2.7.0",
        settings=UpdateSettings(offline_mode=False, auto_check=False),
        fetcher=lambda u: (called.append(u), b"{}")[1],
    )
    assert svc_dis.check_for_updates().status == "disabled"
    assert called == []

    # Garbage JSON / deep JSON / non-UTF-8 / network error
    for payload in (b"{not json", b"[" * 4000 + b"]" * 4000, b"\xff\xfe\xfd", b"[]"):
        svc_bad = UpdateService(current_version="2.7.0", fetcher=lambda _u, p=payload: p)
        res = svc_bad.check_for_updates()
        assert res.status == "error"

    def boom(_u: str) -> bytes:
        raise OSError("network down")

    assert UpdateService(current_version="2.7.0", fetcher=boom).check_for_updates().status == "error"

    # Non-HTTPS download URL refused
    insecure_feed = json.dumps(
        {
            "tag_name": "v2.9.0",
            "assets": [{"name": "ReplSlide-2.9.0.zip", "browser_download_url": "http://evil.example/a.zip", "digest": "sha256:" + "a" * 64}],
        }
    ).encode("utf-8")
    assert UpdateService(current_version="2.7.0", fetcher=lambda _u: insecure_feed).check_for_updates().status == "error"

    # Downgrade ignored (up_to_date)
    old_feed = json.dumps({"tag_name": "v2.4.0", "assets": []}).encode("utf-8")
    assert UpdateService(current_version="2.7.0", fetcher=lambda _u: old_feed).check_for_updates().status == "up_to_date"

    # SHA-256 mismatch deletes tampered file
    good_feed = json.dumps(
        {
            "tag_name": "v2.9.0",
            "assets": [{"name": "ReplSlide-2.9.0.zip", "browser_download_url": "https://github.com/mutaurwajeremiah-del/replslide/releases/download/v2.9.0/ReplSlide-2.9.0.zip", "digest": "sha256:" + hashlib.sha256(b"good").hexdigest()}],
        }
    ).encode("utf-8")
    svc_ok = UpdateService(current_version="2.7.0", fetcher=lambda _u: good_feed)
    avail = svc_ok.check_for_updates()
    assert avail.status == "update_available" and avail.release is not None
    dest = tmp_path / "pkg.zip"
    ok, _msg = svc_ok.download_and_verify(
        avail.release,
        dest,
        downloader=lambda _u, p: p.write_bytes(b"TAMPERED"),
    )
    assert not ok
    assert not dest.exists(), "Tampered download must be deleted immediately"

    # Active show blocks restart (sets pending_on_close and returns plain-language decision)
    msg_show = svc_ok.schedule_or_apply(dest, show_running=True, has_unsaved_files=False)
    assert "close" in msg_show.lower() or "later" in msg_show.lower()
    assert svc_ok.pending_on_close == dest
    svc_ok.pending_on_close = None
    msg_dirty = svc_ok.schedule_or_apply(dest, show_running=False, has_unsaved_files=True)
    assert "close" in msg_dirty.lower() or "later" in msg_dirty.lower()
    assert svc_ok.pending_on_close == dest
