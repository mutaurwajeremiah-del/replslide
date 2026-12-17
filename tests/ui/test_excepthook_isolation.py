"""v2.4 merge: the full run hung for 20 minutes. A test booted the app and never removed its
crash hook, so a later Qt callback error opened a modal crash box nobody can close offscreen.
Each test must start with the hooks it would have had with no app booted."""
from __future__ import annotations

import sys
import threading

_LEAK: dict[str, object] = {}


def test_a_leaky_test_installs_a_hook_and_forgets_it() -> None:
    _LEAK["sys"] = sys.excepthook = lambda *a: None  # what a forgotten install_crash_hook leaves
    _LEAK["thread"] = threading.excepthook = lambda *a: None


def test_the_next_test_starts_with_the_original_hooks() -> None:
    assert "sys" in _LEAK, "run in file order"
    assert sys.excepthook is not _LEAK["sys"]
    assert threading.excepthook is not _LEAK["thread"]
