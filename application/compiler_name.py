"""A compiler's name as a teacher would say it."""
from __future__ import annotations

import re

_NAMES = {"gcc": "GCC", "g++": "GCC", "clang": "Clang", "cl": "Microsoft C++", "msvc": "Microsoft C++"}


def compiler_name(name: str, version: str) -> str:
    """'GCC 14.2' from what the compiler says about itself, which can be a whole line."""
    shown = _NAMES.get(name.lower(), name)
    numbers = re.findall(r"\b\d+\.\d+(?:\.\d+)*", version)
    return f"{shown} {'.'.join(numbers[-1].split('.')[:2])}" if numbers else shown
