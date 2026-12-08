"""LSP base protocol: JSON-RPC 2.0 messages framed by ``Content-Length`` headers (P3-28).

``encode`` frames one message; ``FrameDecoder.feed`` accepts arbitrary byte chunks (split
anywhere, several messages per chunk) and returns complete messages. A malformed frame
raises ``FramingError``; the client then stops that server rather than guess.
"""
from __future__ import annotations

import json
from typing import Any, List

MAX_MESSAGE_BYTES = 16 * 1024 * 1024
_SEP = b"\r\n\r\n"


class FramingError(ValueError):
    pass


def encode(message: dict) -> bytes:
    body = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return b"Content-Length: " + str(len(body)).encode("ascii") + _SEP + body


def request(id_: int, method: str, params: Any = None) -> dict:
    msg = {"jsonrpc": "2.0", "id": id_, "method": method}
    if params is not None:
        msg["params"] = params
    return msg


def notification(method: str, params: Any = None) -> dict:
    msg = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        msg["params"] = params
    return msg


class FrameDecoder:
    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, chunk: bytes) -> List[dict]:
        self._buf.extend(chunk)
        out: List[dict] = []
        while True:
            end = self._buf.find(_SEP)
            if end < 0:
                if len(self._buf) > 8192:
                    raise FramingError("header too long")
                return out
            if end > 8192:  # the header arrived whole in one big chunk
                raise FramingError("header too long")
            length = None
            for line in bytes(self._buf[:end]).split(b"\r\n"):
                name, _, value = line.partition(b":")
                if name.strip().lower() == b"content-length":
                    try:
                        length = int(value.strip())
                    except ValueError as exc:
                        raise FramingError("bad Content-Length") from exc
            if length is None or length < 0 or length > MAX_MESSAGE_BYTES:
                raise FramingError("missing or invalid Content-Length")
            start = end + len(_SEP)
            if len(self._buf) < start + length:
                return out
            body = bytes(self._buf[start:start + length])
            del self._buf[:start + length]
            try:
                msg = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, ValueError) as exc:
                raise FramingError("body is not JSON") from exc
            if isinstance(msg, dict):
                out.append(msg)
