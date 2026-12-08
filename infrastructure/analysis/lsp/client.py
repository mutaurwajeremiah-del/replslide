"""Minimal LSP client for optional, local language servers (P3-28).

* Discovered on PATH only (clangd, pyright-langserver, pylsp); never bundled, never required.
* Runs as a child process with no console window. On Windows it is put in a kill-on-close
  Job Object, so it dies with the app.
* Every request has a timeout. A server that misbehaves (bad framing, crash, no reply) is
  stopped and reported, and the app carries on with its own checks.
* Full-text sync only (simple and robust for lecture-sized files).
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Sequence

from infrastructure.analysis.lsp.jsonrpc import FrameDecoder, FramingError, encode, notification, request

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class LspServerSpec:
    name: str  # "clangd" | "pyright" | "pylsp"
    languages: tuple
    argv: tuple


# (name, executable, extra args, languages): first found per language wins
_CANDIDATES = (
    ("clangd", "clangd", ("--background-index=false", "--log=error"), ("c", "cpp")),
    ("pyright", "pyright-langserver", ("--stdio",), ("python",)),
    ("pylsp", "pylsp", (), ("python",)),
)


def discover_servers(which: Callable[[str], Optional[str]] = shutil.which) -> Dict[str, LspServerSpec]:
    """language id -> server found on PATH."""
    found: Dict[str, LspServerSpec] = {}
    for name, exe, extra, langs in _CANDIDATES:
        path = which(exe)
        if not path:
            continue
        spec = LspServerSpec(name, langs, (path, *extra))
        for lang in langs:
            found.setdefault(lang, spec)
    return found


class LspError(RuntimeError):
    pass


class LspClient:
    def __init__(
        self,
        spec: LspServerSpec,
        root: str,
        *,
        on_notification: Callable[[str, Any], None] = lambda m, p: None,
        on_exit: Callable[[str], None] = lambda reason: None,
        popen: Callable[..., Any] = subprocess.Popen,
        timeout_s: float = 10.0,
        use_job_object: bool = os.name == "nt",
    ) -> None:
        self.spec = spec
        self.root = root
        self._on_notification = on_notification
        self._on_exit = on_exit
        self._popen = popen
        self.timeout_s = timeout_s
        self._use_job = use_job_object
        self._proc = None
        self._job = None
        self._next_id = 0
        self._pending: Dict[int, list] = {}
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._reader: Optional[threading.Thread] = None
        self._alive = False
        self.capabilities: dict = {}

    # ------------------------------------------------------------------ process
    def start(self) -> None:
        flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        self._proc = self._popen(list(self.spec.argv), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, cwd=self.root or None, creationflags=flags)
        if self._use_job:
            try:
                from infrastructure.execution.job_object import JobObject, job_objects_available

                if job_objects_available():
                    self._job = JobObject(kill_on_close=True)
                    self._job.assign_pid(self._proc.pid)
            except Exception:
                _log.info("language server not placed in a Job Object", exc_info=True)
        self._alive = True
        self._reader = threading.Thread(target=self._read_loop, name=f"pw-lsp-{self.spec.name}", daemon=True)
        self._reader.start()

    @property
    def alive(self) -> bool:
        return self._alive

    def _read_loop(self) -> None:
        dec = FrameDecoder()
        reason = "exited"
        try:
            out = self._proc.stdout
            while True:
                chunk = out.read1(65536) if hasattr(out, "read1") else out.read(4096)
                if not chunk:
                    break
                for msg in dec.feed(chunk):
                    self._dispatch(msg)
        except FramingError as exc:
            reason = f"protocol error: {exc}"
        except Exception as exc:  # pipe closed under us
            reason = f"stopped: {exc}"
        finally:
            self._alive = False
            with self._lock:
                for slot in self._pending.values():
                    slot[1] = {"error": {"message": reason}}
                    slot[0].set()
                self._pending.clear()
            self._on_exit(reason)

    def _dispatch(self, msg: dict) -> None:
        if "id" in msg and ("result" in msg or "error" in msg) and "method" not in msg:
            rid = msg["id"]
            if not isinstance(rid, (int, str)) or isinstance(rid, bool):
                return  # not one of our ids (ours are ints)
            with self._lock:
                slot = self._pending.pop(rid, None)
            if slot is not None:
                slot[1] = msg
                slot[0].set()
            return
        method = msg.get("method", "")
        if "id" in msg:  # a request from the server: answer harmlessly so it never waits on us
            result: Any = None
            if method == "workspace/configuration":
                params = msg.get("params")
                items = params.get("items") if isinstance(params, dict) else None
                result = [None] * len(items) if isinstance(items, list) else []
            self._send({"jsonrpc": "2.0", "id": msg["id"], "result": result})
            return
        try:
            self._on_notification(method, msg.get("params"))
        except Exception:
            _log.warning("LSP notification handler failed", exc_info=True)

    def _send(self, msg: dict) -> None:
        if self._proc is None or not self._alive:
            raise LspError("language server is not running")
        data = encode(msg)
        with self._write_lock:
            try:
                self._proc.stdin.write(data)
                self._proc.stdin.flush()
            except (OSError, ValueError) as exc:
                raise LspError(f"could not talk to {self.spec.name}: {exc}") from exc

    def request(self, method: str, params: Any = None, timeout_s: Optional[float] = None) -> Any:
        with self._lock:
            self._next_id += 1
            rid = self._next_id
            slot = [threading.Event(), None]
            self._pending[rid] = slot
        try:
            self._send(request(rid, method, params))
        except Exception:
            with self._lock:
                self._pending.pop(rid, None)
            raise
        if not slot[0].wait(timeout_s or self.timeout_s):
            with self._lock:
                self._pending.pop(rid, None)
            raise LspError(f"{self.spec.name} did not answer {method} in time")
        resp = slot[1] if isinstance(slot[1], dict) else {}
        if "error" in resp:
            err = resp["error"]
            message = err.get("message", "error") if isinstance(err, dict) else err
            raise LspError(str(message or "error"))
        return resp.get("result")

    def notify(self, method: str, params: Any = None) -> None:
        self._send(notification(method, params))

    # ------------------------------------------------------------------ LSP
    def initialize(self, root_uri: str) -> dict:
        res = self.request("initialize", {
            "processId": os.getpid(),
            "rootUri": root_uri,
            "clientInfo": {"name": "ReplSlide"},
            "capabilities": {
                "textDocument": {
                    "synchronization": {"didSave": False},
                    "publishDiagnostics": {"relatedInformation": False},
                    "completion": {"completionItem": {"snippetSupport": False}},
                },
                "workspace": {"configuration": True},
            },
            "workspaceFolders": None,
        })
        self.capabilities = (res or {}).get("capabilities", {}) if isinstance(res, dict) else {}
        self.notify("initialized", {})
        return self.capabilities

    def did_open(self, uri: str, language_id: str, version: int, text: str) -> None:
        self.notify("textDocument/didOpen", {"textDocument": {"uri": uri, "languageId": language_id,
                                                              "version": version, "text": text}})

    def did_change(self, uri: str, version: int, text: str) -> None:
        self.notify("textDocument/didChange", {"textDocument": {"uri": uri, "version": version},
                                               "contentChanges": [{"text": text}]})

    def did_close(self, uri: str) -> None:
        self.notify("textDocument/didClose", {"textDocument": {"uri": uri}})

    def completion(self, uri: str, line: int, character: int) -> Any:
        return self.request("textDocument/completion", {"textDocument": {"uri": uri},
                                                        "position": {"line": line, "character": character}},
                            timeout_s=min(self.timeout_s, 3.0))

    def stop(self) -> None:
        if self._proc is None:
            return
        if self._alive:
            try:
                self.request("shutdown", None, timeout_s=2.0)
                self.notify("exit")
            except LspError:
                pass
        try:
            self._proc.wait(timeout=2.0)
        except Exception:
            try:
                self._proc.kill()
                self._proc.wait(timeout=2.0)  # reap it: no zombie / open handles
            except Exception:
                _log.debug("kill failed", exc_info=True)
        for stream in (getattr(self._proc, "stdin", None), getattr(self._proc, "stdout", None)):
            try:
                if stream is not None:
                    stream.close()
            except Exception:
                _log.debug("close failed", exc_info=True)
        if self._job is not None:
            try:
                self._job.close()
            except Exception:
                _log.debug("job close failed", exc_info=True)
        reader = self._reader
        if reader is not None and reader is not threading.current_thread():
            reader.join(timeout=2.0)  # stdout is closed, so the read loop ends
        self._reader = None
        self._alive = False
        self._proc = None
