from __future__ import annotations

import importlib.util
import ntpath
import os
import shutil
from typing import Callable, Mapping, Optional, Protocol

from contracts.view_states import EnvItem

class RegistryReader(Protocol):
    """Read a value from a Windows registry key."""

    def read(
        self,
        hive: str,
        key: str,
        value: str = "",
    ) -> Optional[str]:
        """Return the registry value or None when unavailable."""
        ...

def winreg_reader() -> RegistryReader:
    """Create a registry reader that works safely across operating systems."""
    class Reader:
        """Provide lazy Windows registry access."""

        def read(
            self,
            hive: str,
            key: str,
            value: str = "",
        ) -> Optional[str]:
            """Read a registry value without propagating platform errors."""
            if os.name != "nt":
                return None

            try:
                import winreg

                hives = {
                    "HKCR": winreg.HKEY_CLASSES_ROOT,
                    "HKLM": winreg.HKEY_LOCAL_MACHINE,
                    "HKCU": winreg.HKEY_CURRENT_USER,
                }

                root = hives.get(hive)
                if root is None:
                    return None

                with winreg.OpenKey(
                    root,
                    key,
                    0,
                    winreg.KEY_READ,
                ) as registry_key:
                    result, _ = winreg.QueryValueEx(
                        registry_key,
                        value,
                    )
                    return str(result)

            except (OSError, ImportError):
                return None

    return Reader()

def detect_powerpoint(
    reader: Optional[RegistryReader] = None,
) -> EnvItem:
    """Detect an automatable Microsoft PowerPoint installation."""
    registry = reader or winreg_reader()

    version_value = registry.read(
        "HKCR",
        "PowerPoint.Application\\CurVer",
    )

    if version_value:
        prefix = "PowerPoint.Application."

        if version_value.startswith(prefix):
            version = version_value[len(prefix):]
        else:
            version = version_value.rsplit(".", 1)[-1]

        if version.isdigit():
            return EnvItem(
                found=True,
                version=version,
                note=(
                    f"PowerPoint 2016/2019/2021/365 "
                    f"({version}.0)"
                ),
            )

    return EnvItem(
        found=False,
        note=(
            "Microsoft PowerPoint wasn't found. You can still view "
            "slides as images, but animations won't play. "
            "The Microsoft Store/web 'new' variants cannot be automated."
        ),
    )

def detect_libreoffice(
    *,
    which: Callable[[str], Optional[str]] = shutil.which,
    exists: Callable[[str], bool] = os.path.exists,
    env: Optional[Mapping[str, str]] = None,
) -> EnvItem:
    """Find LibreOffice through PATH or standard Windows installations."""
    path = which("soffice")

    if path:
        return EnvItem(
            found=True,
            version="",
            note=f"LibreOffice executable found: {path}",
        )

    environment = os.environ if env is None else env
    program_files = environment.get(
        "ProgramFiles",
        r"C:\Program Files",
    )
    program_files_x86 = environment.get(
        "ProgramFiles(x86)",
        r"C:\Program Files (x86)",
    )

    candidates = (
        ntpath.join(
            program_files,
            "LibreOffice",
            "program",
            "soffice.exe",
        ),
        ntpath.join(
            program_files_x86,
            "LibreOffice",
            "program",
            "soffice.exe",
        ),
    )

    for candidate in candidates:
        if exists(candidate):
            return EnvItem(
                found=True,
                version="",
                note=f"LibreOffice executable found: {candidate}",
            )

    return EnvItem(
        found=False,
        version="",
        note="LibreOffice wasn't found.",
    )

def detect_qtpdf() -> bool:
    """Check whether the Qt PDF module is discoverable without importing it."""
    try:
        return importlib.util.find_spec("PySide6.QtPdf") is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False

def detect_python_pptx() -> bool:
    """Check whether python-pptx is installed without importing it."""
    try:
        return importlib.util.find_spec("pptx") is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False
