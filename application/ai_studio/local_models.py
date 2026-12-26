"""What to tell a teacher about a model on their computer before they wait for it."""
from __future__ import annotations

import ctypes
import os
import sys
from dataclasses import dataclass
from typing import Optional

#: Output of a whole lesson (objectives, slides with notes, code, polls), in tokens.
LESSON_TOKENS = 2500


@dataclass(frozen=True)
class LocalModel:
    name: str
    size_bytes: int = 0
    parameters: str = ""
    quantization: str = ""
    remote: bool = False  # listed by Ollama but run on Ollama's servers


def is_cloud_model(name: str) -> bool:
    """Ollama marks its cloud models with a "cloud" tag."""
    tag = name.rsplit(":", 1)[-1].lower()
    return tag == "cloud" or tag.endswith("-cloud")


def physical_memory_bytes() -> Optional[int]:
    try:
        if sys.platform == "win32":

            class _Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (n, ctypes.c_ulonglong) for n in ("total", "free", "page", "page_free", "virtual", "virtual_free", "extended")
                ]

            status = _Status()
            status.length = ctypes.sizeof(status)
            return int(status.total) if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else None
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, OSError, ValueError):
        return None


def speed_note(model: LocalModel, tokens_per_second: Optional[float], ram_bytes: Optional[int] = None) -> str:
    """One honest paragraph: where the text goes, whether it fits, and how long it takes."""
    if model.remote or is_cloud_model(model.name):
        return f"{model.name} is a cloud model: your lesson text leaves this computer, and Ollama's limits apply."
    ram = ram_bytes if ram_bytes is not None else physical_memory_bytes()
    if ram and model.size_bytes > 0.7 * ram:
        return (
            f"{model.name} is large for this computer's memory ({model.size_bytes / 1e9:.0f} GB model, "
            f"{ram / 2**30:.0f} GB memory): expect it to be very slow or not to load. Choose a smaller one."
        )
    if tokens_per_second and tokens_per_second > 0:
        minutes = max(1, round(LESSON_TOKENS / tokens_per_second / 60))
        return (
            f"Measured here: {model.name} writes a full lesson in about {minutes} minute{'s' if minutes != 1 else ''}. "
            "Small changes are quicker."
        )
    return (
        "A model on this computer is private and free, but can be slow: a full lesson can take from a few "
        "minutes to half an hour without a graphics card. Small changes are quicker. You can cancel at any time."
    )
