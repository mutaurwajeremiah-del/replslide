"""Minimal HTTP/1.0 client over a raw socket, for loopback tests of the Classroom Share server
(P3-24). Uses ``socket`` only, so the offline rule (no client network libraries) still holds
for the whole repo."""
from __future__ import annotations

import socket
from typing import Dict, Optional, Tuple


def request(host: str, port: int, method: str, path: str, body: Optional[bytes] = None,
            headers: Optional[Dict[str, str]] = None, timeout: float = 5.0,
            source: Optional[str] = None) -> Tuple[int, bytes, Dict[str, str]]:
    """``source``: connect from this loopback address (one per simulated phone)."""
    hdrs = {"Host": f"{host}:{port}", "Connection": "close", **(headers or {})}
    if body is not None:
        hdrs["Content-Length"] = str(len(body))
    head = f"{method} {path} HTTP/1.0\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items()) + "\r\n"
    with socket.create_connection((host, port), timeout=timeout,
                                  source_address=(source, 0) if source else None) as s:
        s.sendall(head.encode("latin-1") + (body or b""))
        chunks = []
        while True:
            data = s.recv(65536)
            if not data:
                break
            chunks.append(data)
    raw = b"".join(chunks)
    head_b, _, payload = raw.partition(b"\r\n\r\n")
    lines = head_b.decode("latin-1").split("\r\n")
    status = int(lines[0].split()[1])
    out = {}
    for ln in lines[1:]:
        k, _, v = ln.partition(":")
        out[k.strip()] = v.strip()
    return status, payload, out
