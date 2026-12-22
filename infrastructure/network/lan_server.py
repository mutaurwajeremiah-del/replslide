"""Classroom Share HTTP server (P3-24): stdlib ``http.server`` on one chosen LAN address.

* Fixed routes only (``/``, ``POST /auth``, ``GET /state``): no file serving at all, so
  ``.pw/``, private notes and anything outside the shared snapshot cannot be reached.
* ``/state`` needs a session token from ``/auth`` (6-digit PIN, attempts rate-limited).
* Per-address request rate limit; small request bodies only; no outbound connections.
* Security headers: no caching, no framing, a strict Content-Security-Policy.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Optional, Tuple

from domain.classroom_share import RateLimiter, TokenRegistry, pin_matches, route_for

_log = logging.getLogger(__name__)
MAX_BODY = 4096


class _ExclusiveHTTPServer(ThreadingHTTPServer):
    """On Windows, address reuse lets two programs open the same port, and students would reach
    either one. Opening it exclusively makes a busy port fail, so the caller tries the next."""

    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def server_bind(self) -> None:
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class ClassroomServer:
    def __init__(
        self,
        host: str,
        port: int,
        pin: str,
        snapshot: Callable[[], dict],
        page: str,
        *,
        clock: Callable[[], float],
        post_hook: Optional[Callable[[str, dict, str], Tuple[int, dict]]] = None,
        extra_post_routes: frozenset = frozenset(),
        frames: Optional[Callable[[str], Optional[Tuple[int, bytes]]]] = None,
        remote: Optional[object] = None,
        route_max_body: Optional[dict[str, int]] = None,
        routes: Optional[dict[str, Tuple[Callable[[dict, str, str], Tuple[int, dict]], int]]] = None,
    ) -> None:
        self.pin = pin
        self._snapshot = snapshot
        self._page = page.encode("utf-8")
        self._clock = clock
        self._frames = frames  # latest JPEG per shared surface (slide, board)
        self.tokens = TokenRegistry()
        self.auth_limit = RateLimiter(5, 60.0, clock)  # PIN guesses per address per minute
        # Requests per address per 5 s: a phone polls state and fetches a few frames a second.
        self.req_limit = RateLimiter(60, 5.0, clock)
        self.post_hook = post_hook  # extra POST routes (P3-25 polls) receive (path, body, token)
        self.extra_routes = frozenset(("POST", r) for r in extra_post_routes)
        # Presenter Remote (its own pairing and token; viewer tokens never reach it).
        self.remote = remote
        self.remote_routes = frozenset(remote.routes()) if remote is not None else frozenset()
        self.extra_routes = self.extra_routes | self.remote_routes
        # R3-7: POST routes with their own handler(body, token, address) and body limit.
        self.routes = dict(routes or {})
        self.extra_routes = self.extra_routes | frozenset(("POST", r) for r in self.routes)
        self._route_max_body = {**(route_max_body or {}), **{r: cap for r, (_h, cap) in self.routes.items()}}
        handler = self._make_handler()
        self._httpd = _ExclusiveHTTPServer((host, port), handler)
        self._thread: Optional[threading.Thread] = None

    @property
    def address(self) -> Tuple[str, int]:
        return self._httpd.server_address[0], self._httpd.server_address[1]

    def start(self) -> None:
        self._thread = threading.Thread(target=self._httpd.serve_forever, kwargs={"poll_interval": 0.2},
                                        name="pw-classroom-share", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        try:
            self._httpd.shutdown()
        finally:
            self._httpd.server_close()
            self.tokens.clear()
            self.auth_limit.clear()
            self.req_limit.clear()
            if self._thread is not None:
                self._thread.join(3)

    # ------------------------------------------------------------------ handler
    def _make_handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "ReplSlide"
            sys_version = ""
            # Socket timeout: a half-open (Slowloris-style) client cannot pin a thread forever.
            timeout = 10

            def log_message(self, fmt, *args):  # never log student addresses to disk
                _log.debug("share: " + fmt, *args)

            def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
                self.send_response(code)
                binary = ctype.startswith("image/")
                self.send_header("Content-Type", ctype if binary else f"{ctype}; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy",
                                 "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                 "connect-src 'self'; img-src 'self' data: blob:; base-uri 'none'; form-action 'none'")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _json(self, code: int, obj: dict) -> None:
                self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

            def send_error(self, code, message=None, explain=None):
                # http.server answers a request it cannot parse (bad request line, too many or
                # too long headers, a huge URL) here, before do_GET/_gate runs. Count it against
                # the same per-address budget and answer in the server's own JSON shape.
                self.close_connection = True
                if getattr(self, "request_version", "") == "HTTP/0.9":
                    self.request_version = "HTTP/1.0"  # a garbage line still gets a status line
                if not server.req_limit.allow(self.client_address[0]):
                    code, message = 429, "Too many requests. Wait a moment."
                self._json(code, {"error": message or "Bad request"})

            def _gate(self, method: str) -> Optional[str]:
                if not server.req_limit.allow(self.client_address[0]):
                    self._json(429, {"error": "Too many requests. Wait a moment."})
                    return None
                # CPython >= 3.11 collapses a leading "//" in self.path before we see it (gh-87389),
                # so check the raw request target too; route_for's own "//" guard can't fire.
                parts = (self.requestline or "").split(" ")
                raw_target = parts[1] if len(parts) >= 2 else self.path
                route = None if raw_target.startswith("//") else route_for(method, self.path, server.extra_routes)
                if route is None:
                    self._json(404, {"error": "Not found"})
                    return None
                return route

            def _token(self) -> Optional[str]:
                return self.headers.get("X-PW-Token")

            def _remote(self, method: str, route: str, body: Optional[dict]) -> None:
                query = self.path.split("?", 1)[1] if "?" in self.path else ""
                try:
                    code, ctype, payload = server.remote.handle(
                        method, route, query, self.headers.get("X-PW-Remote"), body,
                        str(self.headers.get("User-Agent") or "")[:300])
                except Exception:
                    _log.warning("presenter remote request failed", exc_info=True)
                    code, ctype, payload = 500, "application/json", b'{"status":"error"}'
                self._send(code, payload, ctype)

            def do_GET(self):  # noqa: N802
                route = self._gate("GET")
                if route is None:
                    return
                if ("GET", route) in server.remote_routes:
                    self._remote("GET", route, None)
                    return
                if route == "/":
                    self._send(200, server._page, "text/html")
                elif route == "/favicon.ico":
                    self._send(204, b"", "image/x-icon")
                elif route == "/state":
                    if not server.tokens.valid(self._token()):
                        self._json(401, {"error": "Enter the PIN first."})
                        return
                    self._json(200, server._snapshot())
                elif route.startswith("/frame/"):
                    if not server.tokens.valid(self._token()):
                        self._json(401, {"error": "Enter the PIN first."})
                        return
                    got = server._frames(route[len("/frame/"):]) if server._frames is not None else None
                    if got is None:
                        self._send(204, b"", "image/jpeg")
                        return
                    self._send(200, got[1], "image/jpeg")

            def _body(self, route: str = "") -> Optional[dict]:
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = -1
                cap = server._route_max_body.get(route, MAX_BODY)
                if n < 0 or n > cap:
                    self._json(413, {"error": "Request too large."})
                    return None
                try:
                    data = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                except (ValueError, UnicodeDecodeError, RecursionError):
                    self._json(400, {"error": "Bad request."})
                    return None
                return data if isinstance(data, dict) else {}

            def do_POST(self):  # noqa: N802
                route = self._gate("POST")
                if route is None:
                    return
                if route in server.routes and not server.tokens.valid(self._token()):
                    self._json(401, {"error": "Enter the PIN first."})  # before reading a large body
                    return
                body = self._body(route)
                if body is None:
                    return
                if ("POST", route) in server.remote_routes:
                    if route == "/remote/pair" and not server.auth_limit.allow(self.client_address[0]):
                        self._json(429, {"status": "rate_limited", "error": "Too many tries. Wait a minute."})
                        return
                    self._remote("POST", route, body)
                    return
                if route == "/auth":
                    if not server.auth_limit.allow(self.client_address[0]):
                        self._json(429, {"error": "Too many tries. Wait a minute."})
                        return
                    if not pin_matches(server.pin, str(body.get("pin", ""))):
                        self._json(403, {"error": "Wrong PIN."})
                        return
                    self._json(200, {"token": server.tokens.issue(server._clock())})
                    return
                if not server.tokens.valid(self._token()):
                    self._json(401, {"error": "Enter the PIN first."})
                    return
                own = server.routes.get(route)
                if own is None and server.post_hook is None:
                    self._json(404, {"error": "Not found"})
                    return
                try:
                    if own is not None:
                        code, obj = own[0](body, self._token() or "", self.client_address[0])
                    else:
                        code, obj = server.post_hook(route, body, self._token() or "")
                except Exception:
                    _log.warning("share POST hook failed", exc_info=True)
                    code, obj = 500, {"error": "Something went wrong."}
                self._json(code, obj)

            def do_PUT(self):  # noqa: N802
                self._json(405, {"error": "Read-only"})

            do_DELETE = do_PATCH = do_PUT  # noqa: N815

        return Handler
