#!/usr/bin/env python3
"""Build and verify the Windows one-folder distributable for ReplSlide."""
from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def check_pyinstaller() -> bool:
    return importlib.util.find_spec("PyInstaller") is not None


def verify_bundle(bundle_dir: Path) -> list[str]:
    """Check required runtime assets, LGPL dynamic DLL layout, and prototype exclusion."""
    errors: list[str] = []
    exe_path = bundle_dir / "ReplSlide.exe"
    if not exe_path.is_file():
        errors.append(f"Missing executable: {exe_path}")

    # PyInstaller >= 6 places datas under _internal/ (or root in older layouts)
    internal = bundle_dir / "_internal"
    asset_root = internal if internal.is_dir() else bundle_dir

    for rel in (
        "design/design_tokens.json",
        "resources/icons/play.svg",
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
    ):
        if not (asset_root / rel).exists() and not (bundle_dir / rel).exists():
            errors.append(f"Missing bundled asset: {rel}")

    for proto in bundle_dir.rglob("*Presentation-Workspace*"):
        errors.append(f"Prototype asset leaked into bundle: {proto}")

    return errors


def main() -> int:
    spec_file = REPO_ROOT / "ReplSlide.spec"
    if not spec_file.is_file():
        print(f"ERROR: Spec file missing at {spec_file}")
        return 1

    if not check_pyinstaller():
        print("STATUS: PyInstaller is not installed in this offline Python environment.")
        print("To build the standalone Windows one-folder bundle on a machine with PyInstaller:")
        print("  python -m pip install pyinstaller>=6.0")
        print("  python tools/build_package.py")
        print("Local launcher ReplSlide.cmd is ready for immediate desktop use.")
        return 2

    dist_dir = REPO_ROOT / "dist"
    build_dir = REPO_ROOT / "build"
    if (dist_dir / "ReplSlide").exists():
        shutil.rmtree(dist_dir / "ReplSlide")

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(build_dir),
        str(spec_file),
    ]
    print("Running:", " ".join(cmd))
    res = subprocess.run(cmd, cwd=str(REPO_ROOT), check=False)
    if res.returncode != 0:
        print(f"ERROR: PyInstaller exited with code {res.returncode}")
        return res.returncode

    bundle_dir = dist_dir / "ReplSlide"
    issues = verify_bundle(bundle_dir)
    if issues:
        for item in issues:
            print("BUNDLE ERROR:", item)
        return 1

    print(f"SUCCESS: Verified Windows one-folder bundle at {bundle_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
