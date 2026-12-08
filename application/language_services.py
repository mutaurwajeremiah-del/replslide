"""Optional language services (P3-28): opt-in clangd / pyright / pylsp diagnostics merged into
Problems, plus an off-by-default, clearly separate completion list. Qt-free.

All server traffic runs on one worker thread, so the UI never blocks on a server. Server
notifications come back to the UI thread through ``gui_dispatch``. If nothing is installed,
or the setting is off, this does nothing at all.
"""
from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from domain.lsp_diagnostics import language_for, map_completions, map_diagnostics, path_to_uri, uri_to_path

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class LanguageServiceStatus:
    language: str
    server: str  # "" when none installed
    state: str  # "off" | "not installed" | "idle" | "starting" | "running" | "failed"
    detail: str = ""


class LanguageServices:
    def __init__(
        self,
        *,
        enabled: Callable[[], bool],
        discover: Callable[[], Dict[str, Any]],
        client_factory: Callable[..., Any],
        sink: Callable[[str, list], None],
        gui_dispatch: Callable[[Callable[[], None]], None],
        scheduler=None,
        debounce_s: float = 0.5,
        on_status: Callable[[], None] = lambda: None,
    ) -> None:
        self._enabled = enabled
        self._discover = discover
        self._factory = client_factory
        self._sink = sink
        self._dispatch = gui_dispatch
        self._scheduler = scheduler
        self._debounce = debounce_s
        self._on_status = on_status
        self._root: Optional[Path] = None
        self._specs: Optional[Dict[str, Any]] = None
        self._clients: Dict[str, Any] = {}  # server name -> client
        self._state: Dict[str, Tuple[str, str]] = {}  # server name -> (state, detail)
        self._uri_key: Dict[str, str] = {}
        self._versions: Dict[str, int] = {}
        self._texts: Dict[str, str] = {}
        self._timers: Dict[str, Any] = {}
        self._q: "queue.Queue[Optional[Callable[[], None]]]" = queue.Queue()
        self._worker: Optional[threading.Thread] = None
        self._opened: Dict[str, set] = {}  # worker thread only: server -> URIs sent didOpen
        # _clients / _state are touched by the UI, worker and LSP reader threads.
        self._lock = threading.RLock()
        # Bumped by stop_all(): work queued before a stop (project close, setting off) is dropped,
        # and a server that finishes initialising after the stop is shut down instead of kept.
        self._gen = 0

    # ------------------------------------------------------------------ lifecycle
    def _ensure_worker(self) -> None:
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._work, name="pw-lsp-worker", daemon=True)
            self._worker.start()

    def _work(self) -> None:
        while True:
            job = self._q.get()
            if job is None:
                return
            try:
                job()
            except Exception:
                _log.warning("language service job failed", exc_info=True)

    def _submit(self, job: Callable[[], None]) -> None:
        self._ensure_worker()
        self._q.put(job)

    def set_root(self, root: Optional[Path]) -> None:
        """Project opened (root) or closed (None): stop every server."""
        self.stop_all()
        self._root = root

    def stop_all(self, wait: bool = False) -> None:
        for t in self._timers.values():
            try:
                t.cancel()
            except Exception:
                _log.debug("timer cancel failed", exc_info=True)
        self._timers.clear()
        with self._lock:
            self._gen += 1
            clients, self._clients = dict(self._clients), {}
            self._state.clear()
        keys = list(self._uri_key.values())
        self._uri_key.clear()
        self._versions.clear()
        self._texts.clear()
        for k in keys:
            self._sink(k, [])

        def stop() -> None:
            for c in clients.values():
                try:
                    c.stop()
                except Exception:
                    _log.debug("stop failed", exc_info=True)

        if clients:
            self._submit(stop)
        if wait:
            self.drain()

    def drain(self, timeout: float = 10.0) -> None:
        """Wait for queued server work (tests, shutdown)."""
        done = threading.Event()
        self._submit(done.set)
        done.wait(timeout)

    def shutdown(self) -> None:
        self.stop_all(wait=True)
        if self._worker is not None:
            self._q.put(None)

    # ------------------------------------------------------------------ status
    def specs(self) -> Dict[str, Any]:
        if self._specs is None:
            try:
                self._specs = dict(self._discover())
            except Exception:
                _log.info("language server discovery failed", exc_info=True)
                self._specs = {}
        return self._specs

    def rediscover(self) -> None:
        self.stop_all()
        self._specs = None

    def status(self) -> List[LanguageServiceStatus]:
        out = []
        on = self._enabled()
        for lang in ("c", "cpp", "python"):
            spec = self.specs().get(lang)
            if spec is None:
                out.append(LanguageServiceStatus(lang, "", "not installed"))
            elif not on:
                out.append(LanguageServiceStatus(lang, spec.name, "off"))
            else:
                with self._lock:
                    st, detail = self._state.get(spec.name, ("idle", ""))
                out.append(LanguageServiceStatus(lang, spec.name, st, detail))
        return out

    def _set_state(self, server: str, state: str, detail: str = "") -> None:
        with self._lock:
            self._state[server] = (state, detail)
        self._dispatch(self._on_status)

    # ------------------------------------------------------------------ buffers
    def on_buffer(self, key: str, text: str, language_hint: str = "") -> None:
        """Called after each buffer analysis. Debounced; no-op unless opted in and installed."""
        if not self._enabled() or self._root is None:
            return
        lang = language_for(key, language_hint)
        if lang is None or lang not in self.specs():
            return
        self._texts[key] = text
        old = self._timers.pop(key, None)
        if old is not None:
            try:
                old.cancel()
            except Exception:
                _log.debug("timer cancel failed", exc_info=True)
        if self._scheduler is None or self._debounce <= 0:
            self._sync(key, lang)
        else:
            self._timers[key] = self._scheduler.call_later(self._debounce, lambda: self._sync(key, lang))

    def _sync(self, key: str, lang: str) -> None:
        self._timers.pop(key, None)
        text = self._texts.get(key, "")
        root = self._root
        if root is None:
            return
        uri = path_to_uri(str(root / key))
        self._uri_key[uri] = key
        version = self._versions.get(uri, 0) + 1
        self._versions[uri] = version
        spec = self.specs()[lang]
        with self._lock:
            gen = self._gen

        def job() -> None:
            with self._lock:
                if gen != self._gen:
                    return  # stopped (project closed / setting off) since this was queued
            client = self._client(spec, root, gen)
            if client is None:
                return
            opened = self._opened.setdefault(spec.name, set())
            if uri not in opened:
                client.did_open(uri, lang, version, text)
                opened.add(uri)
            else:
                client.did_change(uri, version, text)

        self._submit(job)

    def _client(self, spec, root: Path, gen: Optional[int] = None):
        """Worker thread only."""
        with self._lock:
            if gen is None:
                gen = self._gen
            c = self._clients.get(spec.name)
            if c is not None and c.alive:
                return c
            if self._state.get(spec.name, ("",))[0] == "failed":
                return None
        c = None
        self._set_state(spec.name, "starting")
        try:
            c = self._factory(spec, str(root), on_notification=self._on_notification,
                              on_exit=lambda reason, n=spec.name: self._on_exit(n, reason))
            c.start()
            c.initialize(path_to_uri(str(root)))
        except Exception as exc:
            _log.info("language server %s failed to start", spec.name, exc_info=True)
            self._set_state(spec.name, "failed", str(exc))
            try:
                if c is not None:
                    c.stop()
            except Exception:
                _log.debug("stop after failed start", exc_info=True)
            return None
        with self._lock:
            current = gen == self._gen and self._enabled() and self._root is not None
            if current:
                self._clients[spec.name] = c
                self._state[spec.name] = ("running", "")
        if not current:
            # Disabled or project closed while the server was starting: don't leak it.
            try:
                c.stop()
            except Exception:
                _log.debug("stop of superseded server failed", exc_info=True)
            return None
        self._opened[spec.name] = set()  # a fresh server must be sent didOpen again
        self._dispatch(self._on_status)
        return c

    def _on_exit(self, server: str, reason: str) -> None:
        with self._lock:
            gone = self._clients.pop(server, None) is not None
        if gone:
            self._set_state(server, "failed", reason)

    def _on_notification(self, method: str, params: Any) -> None:
        """Reader thread → UI thread."""
        if method != "textDocument/publishDiagnostics" or not isinstance(params, dict):
            return
        uri = str(params.get("uri", ""))

        def apply() -> None:
            key = self._uri_key.get(uri)
            if key is None:
                return
            with self._lock:
                clients = list(self._clients.values())
            server = next((getattr(getattr(c, "spec", None), "name", "") for c in clients), "") or "language server"
            lang = language_for(key)
            spec = self.specs().get(lang or "")
            if spec is not None:
                server = spec.name
            self._sink(key, map_diagnostics(params, file_key=key, server=server, text=self._texts.get(key)))

        self._dispatch(apply)

    def close(self, key: str) -> None:
        """The tab closed: forget its text and send didClose to any server that has it open."""
        old = self._timers.pop(key, None)
        if old is not None:
            try:
                old.cancel()
            except Exception:
                _log.debug("timer cancel failed", exc_info=True)
        self._texts.pop(key, None)
        root = self._root
        if root is None:
            return
        uri = path_to_uri(str(root / key))
        self._versions.pop(uri, None)
        with self._lock:
            gen = self._gen

        def job() -> None:
            with self._lock:
                if gen != self._gen:
                    return
                clients = dict(self._clients)
            for name, opened in self._opened.items():
                if uri not in opened:
                    continue
                opened.discard(uri)
                c = clients.get(name)
                if c is not None and c.alive:
                    try:
                        c.did_close(uri)
                    except Exception:
                        _log.debug("didClose failed", exc_info=True)

        self._submit(job)

    # ------------------------------------------------------------------ completions (separate list)
    def completions(self, key: str, line0: int, char: int, timeout_s: float = 1.5) -> List[str]:
        """Short, bounded wait. Only used when the separate completion list is opted in.
        Runs on the worker after any queued edit, so the server answers for the current text."""
        if self._root is None:
            return []
        lang = language_for(key)
        spec = self.specs().get(lang or "")
        with self._lock:
            c = self._clients.get(spec.name) if spec else None
        if c is None or not c.alive:
            return []
        pending = self._timers.pop(key, None)
        if pending is not None and lang is not None:  # flush the debounced didChange first
            try:
                pending.cancel()
            except Exception:
                _log.debug("timer cancel failed", exc_info=True)
            self._sync(key, lang)
        uri = path_to_uri(str(self._root / key))
        done = threading.Event()
        box: List[List[str]] = []

        def job() -> None:
            try:
                box.append(map_completions(c.completion(uri, line0, char)))
            except Exception:
                _log.info("completion request failed", exc_info=True)
            finally:
                done.set()

        self._submit(job)
        if not done.wait(timeout_s):
            return []
        return box[0] if box else []

    def key_for_uri(self, uri: str) -> Optional[str]:
        return self._uri_key.get(uri) or (uri_to_path(uri) or None)
