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
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Optional, Tuple

from domain.classroom_share import RateLimiter, TokenRegistry, pin_matches, route_for

_log = logging.getLogger(__name__)
MAX_BODY = 4096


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
    ) -> None:
        self.pin = pin
        self._snapshot = snapshot
        self._page = page.encode("utf-8")
        self._clock = clock
        self.tokens = TokenRegistry()
        self.auth_limit = RateLimiter(5, 60.0, clock)  # PIN guesses per address per minute
        self.req_limit = RateLimiter(30, 5.0, clock)  # requests per address per 5 s
        self.post_hook = post_hook  # extra POST routes (P3-25 polls) receive (path, body, token)
        self.extra_routes = frozenset(("POST", r) for r in extra_post_routes)
        handler = self._make_handler()
        self._httpd = ThreadingHTTPServer((host, port), handler)
        self._httpd.daemon_threads = True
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
                self.send_header("Content-Type", f"{ctype}; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy",
                                 "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                 "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _json(self, code: int, obj: dict) -> None:
                self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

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

            def do_GET(self):  # noqa: N802
                route = self._gate("GET")
                if route is None:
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

            def _body(self) -> Optional[dict]:
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = -1
                if n < 0 or n > MAX_BODY:
                    self._json(413, {"error": "Request too large."})
                    return None
                try:
                    data = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                except (ValueError, UnicodeDecodeError):
                    self._json(400, {"error": "Bad request."})
                    return None
                return data if isinstance(data, dict) else {}

            def do_POST(self):  # noqa: N802
                route = self._gate("POST")
                if route is None:
                    return
                body = self._body()
                if body is None:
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
                if server.post_hook is None:
                    self._json(404, {"error": "Not found"})
                    return
                try:
                    code, obj = server.post_hook(route, body, self._token() or "")
                except Exception:
                    _log.warning("share POST hook failed", exc_info=True)
                    code, obj = 500, {"error": "Something went wrong."}
                self._json(code, obj)

            def do_PUT(self):  # noqa: N802
                self._json(405, {"error": "Read-only"})

            do_DELETE = do_PATCH = do_PUT  # noqa: N815

        return Handler
