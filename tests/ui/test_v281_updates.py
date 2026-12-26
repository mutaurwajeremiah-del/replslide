"""R3-8: checking for a new version, only when asked (or switched on), with nothing personal sent."""
from __future__ import annotations

import http.server
import json
import threading
import time

import pytest
from PySide6.QtWidgets import QApplication

PAGE = "https://github.com/mutaurwajeremiah-del/replslide/releases/tag/v9.0.0"


def _feed(tag="v9.0.0", page=PAGE, assets=True) -> bytes:
    return json.dumps({"tag_name": tag, "html_url": page, "body": "Faster start.\n<b>bold</b>", "assets": [
        {"name": "ReplSlide.zip", "browser_download_url": "https://github.com/x.zip", "digest": "sha256:" + "0" * 64}
    ] if assets else []}).encode()


@pytest.fixture
def updates(teacher_win):
    """The window with a pretend GitHub; ``calls`` lists every address asked for."""
    w = teacher_win
    calls: list = []
    w.updates.exec_dialogs = False
    w.updates.open_url = calls.append
    w.controller.updates._fetcher = lambda url: calls.append(url) or _feed()
    yield w, calls
    w.updates.close()


def _run(w):
    w.execute_command("help.check_updates")
    dlg = w.updates.dialog
    end = time.monotonic() + 5
    while dlg.checking and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.005)
    return dlg


def test_a_newer_version_is_shown_with_its_notes_and_page(updates) -> None:
    w, calls = updates
    dlg = _run(w)
    assert "9.0.0" in dlg.lbl_result.text() and "Faster start." in dlg.notes.toPlainText()
    assert "<b>bold</b>" in dlg.notes.toPlainText()  # shown as text, never as a page
    calls.clear()
    dlg.btn_page.click()
    assert calls == [PAGE]


def test_a_strange_page_address_is_never_opened(updates) -> None:
    w, calls = updates
    w.controller.updates._fetcher = lambda url: _feed(page="https://evil.example/replslide.exe")
    dlg = _run(w)
    dlg.btn_page.click()
    assert calls == ["https://github.com/mutaurwajeremiah-del/replslide/releases/latest"]


def test_up_to_date_and_offline_are_said_plainly(updates) -> None:
    w, _calls = updates
    w.controller.updates._fetcher = lambda url: _feed(tag="v1.0.0")
    dlg = _run(w)
    assert "newest version" in dlg.lbl_result.text() and not dlg.btn_page.isVisibleTo(dlg)

    def offline(_url):
        raise OSError("<urlopen error [Errno 11001] getaddrinfo failed>")

    w.controller.updates._fetcher = offline
    dlg = _run(w)
    assert "internet" in dlg.lbl_line.text() and "getaddrinfo" not in dlg.lbl_line.text()


def test_a_new_version_counts_even_before_its_download_is_attached(updates) -> None:
    w, _calls = updates
    w.controller.updates._fetcher = lambda url: _feed(assets=False)
    assert "9.0.0" in _run(w).lbl_result.text()


def test_nothing_is_asked_at_start_unless_switched_on(updates) -> None:
    w, calls = updates
    w.updates.check_at_start()
    time.sleep(0.1)
    QApplication.processEvents()
    assert calls == []
    dlg = _run(w)
    calls.clear()
    dlg.chk_auto.setChecked(True)
    assert w.controller.settings.get("general.check_updates") is True
    said: list = []
    w.toast.show_toast = lambda text, *a, **k: said.append(text)
    w.updates.check_at_start()
    end = time.monotonic() + 5
    while not said and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.005)
    assert len(calls) == 1 and "9.0.0" in said[0]


def test_an_https_answer_cannot_send_the_check_to_plain_http() -> None:
    from application.update_service import HttpsOnlyRedirects

    h = HttpsOnlyRedirects()
    import urllib.request

    req = urllib.request.Request("https://api.github.com/x")
    with pytest.raises(ValueError):
        h.redirect_request(req, None, 302, "Found", {}, "http://api.github.com/x")
    assert h.redirect_request(req, None, 302, "Found", {}, "https://api.github.com/y").full_url.endswith("/y")


def test_the_request_carries_nothing_about_the_user_or_computer(monkeypatch) -> None:
    import application.update_service as us

    seen: dict = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            seen.update(self.headers.items())
            seen["path"] = self.path
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.handle_request, daemon=True).start()
    monkeypatch.setattr(us, "validate_https_url", lambda u: u)
    us._default_fetch(f"http://127.0.0.1:{srv.server_address[1]}/latest")
    srv.server_close()
    assert set(k.lower() for k in seen) <= {"accept-encoding", "host", "user-agent", "accept", "connection", "path"}
    assert seen["User-Agent"] == "ReplSlide" and seen["path"] == "/latest"
