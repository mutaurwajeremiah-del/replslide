# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller one-folder Windows specification for ReplSlide.

Builds dist/ReplSlide/ReplSlide.exe with dynamically linked
PySide6 / Qt 6 shared libraries (preserving LGPLv3 relinking rights and fast startup)
while excluding design/prototype/ and test fixtures.
"""
from pathlib import Path

ROOT = Path(SPECPATH).resolve()

datas = [
    (str(ROOT / "design" / "design_tokens.json"), "design"),
    (str(ROOT / "resources" / "icons"), "resources/icons"),
    (str(ROOT / "resources" / "fonts"), "resources/fonts"),
    (str(ROOT / "resources" / "lens"), "resources/lens"),
    (str(ROOT / "resources" / "app.ico"), "resources"),
    (str(ROOT / "resources" / "brand"), "resources/brand"),
    (str(ROOT / "resources" / "skills"), "resources/skills"),
    (str(ROOT / "resources" / "presenter"), "resources/presenter"),  # v2.1 Teaching Scenes
    (str(ROOT / "LICENSE"), "."),
    (str(ROOT / "THIRD_PARTY_NOTICES.md"), "."),
]

excludes = [
    "PyQt5",
    "PyQt6",
    "PySide2",
    "tkinter",
    "pytest",
    "tests",
    # Present in some development environments but never used by the app; PyInstaller
    # would follow their optional imports (matplotlib, pptx) and add hundreds of MB.
    "cv2",
    "playwright",
    "panel",
    "param",
    "bokeh",
    "holoviews",
    "botocore",
    "boto3",
    "s3transfer",
    "llvmlite",
    "numba",
    "notebook",
    "jupyterlab",
    "jupyter_server",
    "jupyter_client",
    "jupyter_core",
    "ipykernel",
    "ipywidgets",
    "IPython",
    "nbformat",
    "nbconvert",
    "zmq",
    "pyarrow",
    "pandas",
    "scipy",
    "sympy",
    "babel",
    "dask",
    "distributed",
    "torch",
    "sklearn",
    "tensorflow",
    "sphinx",
    "docutils",
    # AI Studio reads PDFs with pypdf; PyMuPDF is only a dev-machine fallback (large, AGPL).
    "fitz",
    "pymupdf",
]

a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "PySide6.QtSvg",
        "PySide6.QtPdf",
        "win32com",
        "win32com.client",
        "pythoncom",
        "pywintypes",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ReplSlide",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(ROOT / "resources" / "app.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ReplSlide",
)
