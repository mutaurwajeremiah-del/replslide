"""Human-friendly units for runtimes and memory sizes (Qt-free, shared by every layer)."""
from __future__ import annotations

from typing import Optional


def format_bytes(n: Optional[int]) -> str:
    """Human-friendly size: 812 KB, 3.4 MB, 1.20 GB."""
    if n is None or n < 0:
        return "—"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    if n < 1024 ** 3:
        mb = n / (1024 * 1024)
        return f"{mb:.1f} MB" if mb < 100 else f"{mb:.0f} MB"
    return f"{n / 1024 ** 3:.2f} GB"


def format_duration(seconds: float) -> str:
    """Compact runtime: 850 µs, 12.4 ms, 1.23 s, 2m 05s."""
    if seconds < 0:
        seconds = 0.0
    if seconds < 1e-3:
        return f"{seconds * 1e6:.0f} µs"
    if seconds < 1.0:
        return f"{seconds * 1e3:.1f} ms"
    if seconds < 60.0:
        return f"{seconds:.2f} s"
    minutes, rest = divmod(int(round(seconds)), 60)
    return f"{minutes}m {rest:02d}s"
