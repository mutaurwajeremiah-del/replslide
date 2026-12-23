"""Classroom Share service (P3-24): start/stop the read-only LAN companion, keep its snapshot
current, and stop automatically when the project closes or the app exits. Qt-free.

Off by default. Starts only from an explicit "Start Classroom Share" after a confirmation.
Binds to the one address the lecturer picked (all interfaces only if chosen explicitly).
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, replace
from typing import Callable, Optional

from domain.classroom_share import SURFACES, FrameStore, ShareOptions, ShareSnapshot, new_pin

_log = logging.getLogger(__name__)
DEFAULT_PORT = 8765
PORT_TRIES = 10


@dataclass(frozen=True)
class ShareViewState:
    active: bool = False
    host: str = ""
    port: int = 0
    pin: str = ""
    url: str = ""
    devices: int = 0  # number of session tokens issued (not identities)
    error: str = ""
    options: ShareOptions = ShareOptions()

    @property
    def join_url(self) -> str:
        """For the QR code only. Phones never send what follows the ``#``, so the PIN stays out of
        requests and logs; the page reads it, clears it and joins."""
        return f"{self.url}#p={self.pin}" if self.url and self.pin else self.url


class ClassroomShareService:
    def __init__(
        self,
        server_factory: Callable[..., object],
        build_snapshot: Callable[[ShareOptions], ShareSnapshot],
        page: Callable[[], str],
        clock,
        scheduler,
        publish: Callable[[object], None] = lambda _s: None,
        *,
        refresh_s: float = 1.0,
        lan_addresses: Callable[[], list] = lambda: [],
    ) -> None:
        self._lan_addresses = lan_addresses
        self._factory = server_factory
        self._build = build_snapshot
        self._page = page
        self._clock = clock
        self._scheduler = scheduler
        self._publish = publish
        self._refresh_s = refresh_s
        self._server = None
        self._state = ShareViewState()
        self._snap = ShareSnapshot()
        self._snap_dict: dict = {}
        self._lock = threading.Lock()
        self._timer = None
        self.extra_snapshot: Callable[[], dict] = lambda: {}  # P3-25 adds poll state here
        self.post_hook = None
        self.extra_post_routes: frozenset = frozenset()
        # R3-7: features with their own POST route, and their own part of the shared state.
        self.routes: dict = {}
        self.snapshot_parts: dict[str, Callable[[], Optional[dict]]] = {}
        # Images of what is presented (the Stage with ink, the whiteboard), set by the UI.
        self.frames = FrameStore()
        self.remote = None  # PresenterRemoteService, when the app offers one
        self._view = ""
        self._second = ""

    # ------------------------------------------------------------------ presenting
    def set_presenting(self, view: str, second: str = "") -> None:
        """What the lecturer shows now (UI thread). Unknown surfaces are dropped."""
        view = view if view in SURFACES else ""
        second = second if second in SURFACES and second != view else ""
        self._view, self._second = view, second

    @property
    def presenting(self) -> tuple:
        return (self._view, self._second)

    def put_frame(self, name: str, jpeg: bytes) -> int:
        return self.frames.put(name, jpeg)

    def _frame(self, name: str):
        return self.frames.get(name)

    # ------------------------------------------------------------------ state
    def view_state(self) -> ShareViewState:
        if self._server is not None:
            return replace(self._state, devices=len(self._server.tokens))
        return self._state

    @property
    def active(self) -> bool:
        return self._server is not None

    def snapshot_dict(self) -> dict:
        """Called on server threads: returns the last snapshot built on the UI thread."""
        with self._lock:
            return dict(self._snap_dict)

    # ------------------------------------------------------------------ lifecycle
    def start(self, host: str, options: Optional[ShareOptions] = None, port: int = DEFAULT_PORT) -> ShareViewState:
        options = options if options is not None else ShareOptions()
        if self._server is not None:
            return self.view_state()
        if not host:
            raise ValueError("Choose a network to share on.")
        pin = new_pin()
        own_routes = {"routes": self.routes} if self.routes else {}
        last_err: Optional[Exception] = None
        for p in range(port, port + PORT_TRIES):
            try:
                srv = self._factory(host, p, pin, self.snapshot_dict, self._page(), clock=self._clock,
                                    post_hook=self.post_hook, extra_post_routes=self.extra_post_routes,
                                    frames=self._frame, remote=self.remote, **own_routes)
                break
            except OSError as exc:
                last_err = exc
        else:
            self._state = ShareViewState(error=f"Could not open a port on {host}: {last_err}")
            self._publish(self._state)
            return self._state
        self._options = options
        self._snap = ShareSnapshot()
        self.refresh()
        srv.start()
        self._server = srv
        h, real_port = srv.address
        shown = h if h not in ("0.0.0.0", "") else host
        if shown in ("0.0.0.0", ""):
            # Bound to every interface: students need a real LAN address in the URL / QR code.
            try:
                addrs = [a for a in self._lan_addresses() if a and a != "0.0.0.0"]
            except Exception:
                addrs = []
            shown = addrs[0] if addrs else "localhost"
        self._state = ShareViewState(True, h, real_port, pin, f"http://{shown}:{real_port}/", 0, "", options)
        self._schedule()
        self._publish(self.view_state())
        return self._state

    def stop(self, reason: str = "") -> None:
        srv, self._server = self._server, None
        self._cancel()
        if srv is not None:
            try:
                srv.stop()
            except Exception:
                _log.warning("classroom share stop failed", exc_info=True)
        with self._lock:
            self._snap_dict = {}
        self.frames.clear()
        if self.remote is not None:
            try:
                self.remote.revoke()  # Stop Sharing always disconnects the presenter phone
            except Exception:
                _log.warning("presenter remote revoke failed", exc_info=True)
        if self._state.active or reason:
            self._state = ShareViewState(error=reason)
            self._publish(self._state)

    # ------------------------------------------------------------------ snapshot
    def refresh(self) -> bool:
        """Rebuild the shared snapshot (UI thread). Returns True when it changed."""
        try:
            snap = self._build(getattr(self, "_options", ShareOptions()))
        except Exception:
            _log.warning("classroom share snapshot failed", exc_info=True)
            return False
        snap = replace(snap, view=snap.view or self._view, second=snap.second or self._second,
                       frames=self.frames.versions())
        changed = replace(snap, version=0) != replace(self._snap, version=0)
        if changed:
            snap = replace(snap, version=self._snap.version + 1)
            self._snap = snap
        d = self._snap.to_public_dict()
        try:
            d["extra"] = dict(self.extra_snapshot() or {})
            for name, part in self.snapshot_parts.items():
                value = part()
                if value is not None:
                    d["extra"][name] = value
        except Exception:
            _log.warning("classroom share extra snapshot failed", exc_info=True)
            d["extra"] = {}
        with self._lock:
            if d != self._snap_dict:
                changed = True
            self._snap_dict = d
        return changed

    def _schedule(self) -> None:
        if self._scheduler is None:
            return

        def tick() -> None:
            self._timer = None
            if self._server is None:
                return
            self.refresh()
            self._publish(self.view_state())
            self._schedule()

        self._timer = self._scheduler.call_later(self._refresh_s, tick)

    def _cancel(self) -> None:
        if self._timer is not None:
            try:
                self._timer.cancel()
            except Exception:
                _log.debug("timer cancel failed", exc_info=True)
            self._timer = None
