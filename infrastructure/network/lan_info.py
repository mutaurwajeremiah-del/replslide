"""LAN address discovery and QR matrices for Classroom Share (P3-24). No network traffic:
addresses come from the local resolver only, and the QR code is generated locally."""
from __future__ import annotations

import ipaddress
import logging
import socket
from typing import Callable, List, Optional, Sequence, Tuple

_log = logging.getLogger(__name__)


def is_private_lan(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.version == 4 and a.is_private and not a.is_loopback and not a.is_link_local


def lan_addresses(resolve: Callable[[str], Sequence[str]] = None, hostname: Callable[[], str] = socket.gethostname) -> List[str]:
    """Private IPv4 addresses of this PC (classroom Wi-Fi / Ethernet), best first."""
    def _default(name: str) -> Sequence[str]:
        try:
            return [i[4][0] for i in socket.getaddrinfo(name, None, socket.AF_INET)]
        except OSError:
            return []

    resolve = resolve or _default
    seen: List[str] = []
    for ip in resolve(hostname()):
        if is_private_lan(ip) and ip not in seen:
            seen.append(ip)
    # 192.168.x first (typical classroom Wi-Fi), then 10.x, then 172.16/12
    seen.sort(key=lambda ip: (0 if ip.startswith("192.168.") else 1 if ip.startswith("10.") else 2, ip))
    return seen


def qr_matrix(text: str) -> Optional[List[List[bool]]]:
    """QR modules (True = dark) generated locally with segno (BSD-3), or None if unavailable."""
    try:
        import segno
    except ImportError:
        return None
    try:
        q = segno.make(text, error="m", micro=False)
        return [[bool(v) for v in row] for row in q.matrix]
    except Exception:
        _log.info("QR generation failed", exc_info=True)
        return None
