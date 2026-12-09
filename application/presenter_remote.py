"""Presenter Remote service: a private control page for the presenter's phone. Qt-free.

It rides on the Classroom Share LAN server but has its own capability: a one-time pairing
challenge (QR key or short code) that the lecturer approves on the laptop, then a random
in-memory presenter token. Viewer tokens and the audience PIN never reach these routes.

Thread boundary: HTTP request threads only validate, read immutable snapshots, and hand a
validated command to the UI thread through ``gui_dispatch``; they wait a bounded time for the
result. ``PresentationService`` (and through it PowerPoint COM) is only touched on the UI
thread, exactly as the laptop's own Prev/Next buttons do.
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple
from urllib.parse import parse_qs

from contracts.enums import BackendMode, SessionState
from contracts.view_states import PresentationViewState
from domain.presenter_remote import (
    REMOTE_GET_ROUTES,
    REMOTE_POST_ROUTES,
    CommandLog,
    PairingBook,
    device_label,
    parse_command,
)

_log = logging.getLogger(__name__)
COMMAND_WAIT_S = 3.0
MAX_THUMB_BYTES = 1_500_000
Response = Tuple[int, str, bytes]


@dataclass(frozen=True)
class RemoteViewState:
    """What the laptop's "Connect Presenter Phone" dialog shows."""

    share_active: bool = False
    code: str = ""
    url: str = ""  # the QR address (carries the one-time key in its #fragment)
    plain_url: str = ""  # the address to type, without the key
    seconds_left: int = 0
    waiting_for_phone: bool = False
    pending_device: str = ""
    connected_device: str = ""


def _json(code: int, obj: dict) -> Response:
    return code, "application/json", json.dumps(obj, ensure_ascii=False).encode("utf-8")


def next_action_kind(st: PresentationViewState) -> str:
    """What the next tap does: another build on this slide, a new slide, or nothing."""
    if st.slide_count <= 0:
        return "boundary"
    if st.end_of_show:
        return "boundary"
    if st.step_count is not None and st.step_index is not None and st.step_index < st.step_count:
        return "build"
    nxt = neighbour(st, +1)
    if nxt is None:
        return "end" if st.session_state is SessionState.RUNNING else "boundary"
    if st.step_count is None and st.backend_mode is BackendMode.COM_LIVE and st.session_state is SessionState.RUNNING:
        return "unknown"  # PowerPoint did not report builds for this slide
    return "slide"


def neighbour(st: PresentationViewState, direction: int) -> Optional[int]:
    """The adjacent slide in show order (hidden slides are skipped while a show runs)."""
    i = st.slide_index + direction
    hidden = {s.index for s in st.slides if s.hidden} if st.session_state is SessionState.RUNNING else set()
    while 1 <= i <= st.slide_count:
        if i not in hidden:
            return i
        i += direction
    return None


class PresenterRemoteService:
    def __init__(
        self,
        *,
        clock: Callable[[], float],
        gui_dispatch: Callable[[Callable[[], None]], None],
        presentation,  # PresentationService, used on the UI thread only
        page: Callable[[], str],
        publish: Callable[[object], None] = lambda _s: None,
        share_url: Callable[[], str] = lambda: "",
        share_active: Callable[[], bool] = lambda: False,
    ) -> None:
        self._clock = clock
        self._dispatch = gui_dispatch
        self._presentation = presentation
        self._page = page
        self._publish = publish
        self._share_url = share_url
        self._share_active = share_active
        self.book = PairingBook()
        self.commands = CommandLog()
        self._lock = threading.Lock()
        self._snap: dict = {}
        self._slides: list = []
        self._revision = 0
        self._rev_key: tuple = ()
        self._thumbs: Dict[int, bytes] = {}
        self._thumb_wanted: set = set()
        self._deck_key = ""

    # ================================================================ UI thread
    def on_presentation(self, st: PresentationViewState) -> None:
        """Keep the immutable snapshot the server threads read (UI thread, every publish)."""
        key = (st.deck_name, st.slide_count, st.slide_index, st.step_index, st.step_count,
               st.session_state.value, st.end_of_show, st.blank.value)
        deck_key = f"{st.deck_name}:{st.slide_count}"
        with self._lock:
            if key != self._rev_key:
                self._rev_key = key
                self._revision += 1
            if deck_key != self._deck_key:  # another deck: drop its previews
                self._deck_key = deck_key
                self._thumbs.clear()
                self._thumb_wanted.clear()
            self._snap = self._build(st)
            self._slides = [{"n": s.index, "title": s.title, "hidden": bool(s.hidden)} for s in st.slides]

    def _build(self, st: PresentationViewState) -> dict:
        def title(n: Optional[int]) -> str:
            return st.slides[n - 1].title if n and 1 <= n <= len(st.slides) else ""

        prev_n, next_n = neighbour(st, -1), neighbour(st, +1)
        running = st.session_state is SessionState.RUNNING
        return {
            "revision": self._revision,
            "has_deck": bool(st.deck_name),
            "deck_title": st.deck_name,
            "current_slide": st.slide_index,
            "slide_count": st.slide_count,
            "click_index": st.step_index,
            "click_count": st.step_count,
            "current_title": title(st.slide_index),
            "previous_slide": prev_n,
            "previous_title": title(prev_n),
            "next_slide": next_n,
            "next_title": title(next_n),
            "next_action_kind": next_action_kind(st),
            "running": running,
            "live": st.backend_mode is BackendMode.COM_LIVE,
            "end_of_show": st.end_of_show,
            "blank_state": st.blank.value,
            "notes": (st.current_notes or "")[:4000],
            "timer_s": int(st.timer.elapsed_s or 0),
            "state": st.session_state.value,
        }

    def begin_pairing(self) -> RemoteViewState:
        ch = self.book.begin(self._clock())
        self._announce()
        return self.view_state(_key=ch.key)

    def approve(self) -> bool:
        ok = self.book.approve(self._clock()) is not None
        self.commands.clear()
        self._announce()
        return ok

    def reject(self) -> None:
        self.book.reject()
        self._announce()

    def revoke(self) -> None:
        """Disconnect the phone (also on Stop Sharing, project close and app exit)."""
        self.book.revoke()
        self.commands.clear()
        with self._lock:
            self._thumbs.clear()
            self._thumb_wanted.clear()
        self._announce()

    def view_state(self, _key: str = "") -> RemoteViewState:
        stt = self.book.status(self._clock())
        base = self._share_url().rstrip("/")
        ch = self.book.challenge
        key = _key or (ch.key if ch is not None and stt["challenge"] else "")
        return RemoteViewState(
            share_active=self._share_active(),
            code=ch.code if ch is not None and stt["challenge"] else "",
            url=f"{base}/remote#k={key}" if base and key else "",
            plain_url=f"{base}/remote" if base else "",
            seconds_left=int(stt["seconds_left"]),  # type: ignore[arg-type]
            waiting_for_phone=bool(stt["challenge"]),
            pending_device=str(stt["pending_device"]),
            connected_device=str(stt["connected_device"]),
        )

    def _announce(self) -> None:
        try:
            self._publish(self.view_state())
        except Exception:
            _log.debug("remote state publish failed", exc_info=True)

    def _run_command(self, cmd, done: threading.Event, box: dict) -> None:
        """UI thread: the same calls the laptop's Prev / Next / Go-to make."""
        pres = self._presentation
        try:
            with self._lock:
                rev = self._revision
            st = pres.view_state()
            if not st.deck_name or st.slide_count <= 0:
                box["result"] = {"status": "presentation_unavailable"}
                return
            if (cmd.expected_revision is not None and cmd.action in ("next", "previous")
                    and cmd.expected_revision != rev):
                box["result"] = {"status": "stale_revision"}
                return
            if cmd.action == "goto":
                if not 1 <= cmd.slide <= st.slide_count:
                    box["result"] = {"status": "invalid_slide"}
                    return
                pres.goto_slide(cmd.slide)
                status = "accepted"
            else:
                outcome = pres.next_step() if cmd.action == "next" else pres.previous_step()
                status = "accepted" if outcome is not None or st.session_state is not SessionState.RUNNING else "command_busy"
            self.on_presentation(pres.view_state())
            box["result"] = {"status": status}
        except Exception:
            _log.warning("presenter remote command failed", exc_info=True)
            box["result"] = {"status": "presentation_unavailable"}
        finally:
            with self._lock:
                snap = dict(self._snap)
            result = dict(box.get("result") or {"status": "presentation_unavailable"})
            result.update(command_id=cmd.command_id, revision=snap.get("revision", 0), state=snap)
            box["result"] = result
            self.commands.settle(cmd.command_id, result, self._clock())
            done.set()

    def _want_thumb(self, n: int) -> None:
        """UI thread: export (or reuse) the preview of slide n and keep its bytes."""
        try:
            path = self._presentation.preview_path(n)
            data = Path(path).read_bytes() if path and Path(path).is_file() else b""
        except Exception:
            _log.debug("remote preview %d failed", n, exc_info=True)
            data = b""
        with self._lock:
            self._thumb_wanted.discard(n)
            if data and len(data) <= MAX_THUMB_BYTES:
                self._thumbs[n] = data

    # ================================================================ server threads
    @staticmethod
    def routes() -> frozenset:
        return frozenset({("GET", r) for r in REMOTE_GET_ROUTES} | {("POST", r) for r in REMOTE_POST_ROUTES})

    def handle(self, method: str, route: str, query: str, token: Optional[str],
               body: Optional[dict], user_agent: str) -> Response:
        now = self._clock()
        if method == "GET" and route == "/remote":
            return 200, "text/html", self._page().encode("utf-8")
        if method == "POST" and route == "/remote/pair":
            b = body or {}
            status, pair_id = self.book.submit(code=str(b.get("code") or "")[:16], key=str(b.get("key") or "")[:64],
                                               device=device_label(user_agent), now=now)
            if status == "waiting":
                self._dispatch(self._announce)  # the laptop shows Approve / Reject
                return _json(202, {"status": "waiting", "pair_id": pair_id})
            msg = {"expired": "This pairing code has expired. Ask for a new one on the laptop.",
                   "locked": "Too many wrong codes. Start pairing again on the laptop.",
                   "wrong_code": "That code is not right.",
                   "busy": "Another phone is waiting for approval."}.get(status, "Pairing failed.")
            return _json(403 if status == "wrong_code" else 409, {"status": status, "error": msg})
        if method == "POST" and route == "/remote/pair/status":
            status, tok, sid = self.book.poll(str((body or {}).get("pair_id") or "")[:64], now)
            if status == "approved":
                self._dispatch(self._announce)
                return _json(200, {"status": status, "token": tok, "session_id": sid})
            return _json(200 if status == "waiting" else 410, {"status": status})

        session = self.book.authorise(token, now)
        if session is None:
            return _json(401, {"status": "unauthorized", "error": "This phone is not paired (or was disconnected)."})
        if method == "GET" and route == "/remote/state":
            with self._lock:
                snap = dict(self._snap)
            snap["session_id"] = session.session_id
            snap["active"] = True
            return _json(200, snap)
        if method == "GET" and route == "/remote/slides":
            with self._lock:
                slides = list(self._slides)
            return _json(200, {"slides": slides})
        if method == "GET" and route == "/remote/thumb":
            q = parse_qs(query or "", max_num_fields=2)
            raw = (q.get("n") or [""])[0]
            if not raw.isdigit() or len(raw) > 4:
                return _json(400, {"status": "invalid_slide"})
            n = int(raw)
            with self._lock:
                count = len(self._slides)
                data = self._thumbs.get(n)
                queue = data is None and 1 <= n <= count and n not in self._thumb_wanted
                if queue:
                    self._thumb_wanted.add(n)
            if not 1 <= n <= count:
                return _json(404, {"status": "invalid_slide"})
            if data is not None:
                return 200, "image/png", data
            if queue:
                self._dispatch(lambda n=n: self._want_thumb(n))
            return 202, "application/json", b'{"status":"rendering"}'
        if method == "POST" and route == "/remote/bye":
            self.book.end(session)
            self.commands.clear()
            self._dispatch(self._announce)
            return _json(200, {"status": "ok"})
        if method == "POST" and route == "/remote/command":
            with self._lock:
                count = int(self._snap.get("slide_count") or 0)
            cmd, err = parse_command(body, count)
            if cmd is None:
                return _json(400, {"status": err})
            earlier = self.commands.claim(cmd.command_id, now)
            if earlier is not None:
                earlier.setdefault("command_id", cmd.command_id)
                if earlier.get("status") != "command_pending":
                    earlier["duplicate"] = True
                return _json(200, earlier)
            done = threading.Event()
            box: dict = {}
            self._dispatch(lambda: self._run_command(cmd, done, box))
            if not done.wait(COMMAND_WAIT_S):
                with self._lock:
                    snap = dict(self._snap)
                return _json(202, {"command_id": cmd.command_id, "status": "command_timeout",
                                   "revision": snap.get("revision", 0), "state": snap})
            return _json(200, box["result"])
        return _json(404, {"status": "not_found"})
