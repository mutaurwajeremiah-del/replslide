#!/usr/bin/env python3
"""Main desktop entry point for ReplSlide."""
from __future__ import annotations

import sys
from typing import Optional, Sequence

from bootstrap import create_application


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Bootstrap ReplSlide, show the main window, and run the Qt event loop."""
    boot = create_application(argv)
    try:
        boot.window.show()
        if boot.startup_notice:
            boot.window.statusBar().showMessage(boot.startup_notice, 12000)
        boot.window.show_first_run_if_needed()
        return int(boot.app.exec())
    finally:
        boot.uninstall_crash_hook()


if __name__ == "__main__":
    raise SystemExit(main())
