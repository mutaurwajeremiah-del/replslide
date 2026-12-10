# Third-Party Notices & Provenance Log

ReplSlide is original native Python 3.10+ / PySide6 desktop software licensed under the MIT License (`LICENSE`).

This document records:
1. All dynamically linked runtime libraries and bundled icon assets shipped with ReplSlide.
2. Every permissively licensed open-source repository whose schemas, API invariants, or algorithmic insights informed clean-room Python implementations in this repository, with exact upstream commit/version, path, license, and local target file(s).
3. Explicit license boundary confirmations (zero GPL/AGPL code, zero `PyQt`, zero `tldraw`, zero copied documentation prose, zero third-party brand trademarks).

---

## 1. Runtime Libraries & Dynamic Linking Notice

### Qt for Python (`PySide6`) & Qt 6 Libraries — LGPLv3 (Dynamically Linked)
- **Package:** `PySide6` / `shiboken6` / Qt 6 (`QtCore`, `QtGui`, `QtWidgets`, `QtSvg`, `QtPdf`)
- **Upstream:** The Qt Company Ltd. (`https://www.qt.io/`)
- **License:** GNU Lesser General Public License v3.0 (`LGPL-3.0-only`)
- **Dynamic Linking & User Relinking Notice:** ReplSlide uses unmodified `PySide6` and Qt 6 shared libraries (`.dll` / `.pyd`) via dynamic linking only. Users retain the freedom under LGPLv3 to inspect, modify, or replace the dynamically linked Qt / PySide6 shared libraries in the application folder (`_internal/PySide6/` in one-folder Windows builds, or via standard `pip` virtual environments in source checkouts) with compatible versions.

### Python Runtime & Standard Library — PSF License Version 2
- **Upstream:** Python Software Foundation (`https://www.python.org/`)
- **License:** Python Software Foundation License Version 2 (`PSF-2.0`)

### `pywin32` — PSF License
- **Upstream:** Mark Hammond & Contributors (`https://github.com/mhammond/pywin32`)
- **License:** PSF License
- **Used in:** `infrastructure/powerpoint/com_backend.py`, `infrastructure/powerpoint/capability_probe.py`, `infrastructure/powerpoint/aligned_window.py` (optional Windows STA COM automation when Microsoft PowerPoint is installed).

### `Send2Trash` — BSD-3-Clause License
- **Upstream:** Virgil Dupras & Contributors (`https://github.com/arsenetar/send2trash`)
- **License:** BSD 3-Clause License (`Copyright (c) 2010, Hardcoded Software`)

---

### `segno` — BSD-3-Clause License (P3-24 Classroom Share)
*   **Usage:** Generates the Classroom Share QR code locally (the address students open on the classroom network). Pure Python, no further dependencies, no network access. Optional: without it the app shows the address and PIN as text.
*   **License:** BSD-3-Clause, Copyright (c) 2016 - 2025, Lars Heuer (verified from segno 1.6.6 LICENSE). Redistribution in source and binary form is permitted provided the copyright notice, conditions and disclaimer are retained.
*   **Source:** https://github.com/heuer/segno

## 2. Bundled Icon Set (`resources/icons/*.svg`)

### Lucide Icons (and Feather-Derived Icons) — ISC License + MIT License
- **Upstream:** [`lucide-icons/lucide`](https://github.com/lucide-icons/lucide)
- **Local Target Files:** `resources/icons/*.svg`, `tools/generate_icons.py`, `theme/icons.py`
- **Licenses (Both Shipped Below as Required):**

#### Lucide ISC License Notice
```text
ISC License

Copyright (c) for portions of Lucide are held by Cole Bemis 2013-2023 as part of
Feather (MIT). All other copyright (c) for Lucide are held by Lucide Contributors
2025.

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
```

#### Feather Icons MIT License Notice (Portions Derived from Feather)
```text
The MIT License (MIT)

Copyright (c) 2013-2023 Cole Bemis

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## 3. Permissive Upstream Reference Log (Clean-Room Python Ports & API Patterns)

No verbatim C#, C++, TypeScript, Rust, or third-party documentation prose was pasted into this codebase. Every item below was adapted or implemented natively in Python 3.10+ / PySide6 from permissive open-source references:

| Upstream Repository | Inspected Commit / Ref | Upstream Path(s) | License | Local Target File(s) | Adapted Logic / Pattern |
|---|---|---|---|---|---|
| `microsoft/vscode` | `d70ca378e048df28af1ac61059254ca30f229131` | `src/vs/workbench/contrib/snippets/browser/snippetsFile.ts`, `src/vs/workbench/api/common/extHostCommands.ts` | MIT (© Microsoft Corporation) | `domain/extensions.py`, `application/extension_service.py` | Declarative contribution boundary & JSONC `.code-snippets` schema + TextMate `$1`/`${1:default}` placeholder cleanup. |
| `microsoft/vscode-docs` | `9635b8f8536b8d2b0dd83dab88f4073c55eab653` | `api/extension-capabilities/overview.md` (code/schema concepts only; zero CC BY 3.0 prose copied) | Code: MIT | `domain/extensions.py`, `docs/UPSTREAM_REFERENCE_REVIEW.md` | Extension capability classification (declarative vs. programmatic host). |
| `storytold/deckcraft` | `6a1e891e06c49b43189e2ee748e62fb524fc86fd` | `crates/pptx/src/cfb.rs`, `crates/pptx/src/xml.rs`, `crates/engine/src/guard.rs` (excluding `docs/brand/*`) | `MIT OR Apache-2.0` | `infrastructure/powerpoint/static_backend.py`, `application/extension_service.py` | OLE Compound File Binary (`D0 CF 11 E0...`) encrypted-PPTX magic check, bounded OOXML slide/notes extraction, and per-rule fault isolation. |
| `MicrosoftDocs/VBA-Docs` | Public Office VBA API specification (`main`) | `api/PowerPoint.SlideShowView.Next.md`, `api/PowerPoint.SlideShowView.GetClickIndex.md`, `api/PowerPoint.MsoClickState.md` (API semantics only; zero prose copied) | Code samples: MIT | `domain/presentation_state.py`, `infrastructure/powerpoint/fake_backend.py`, `infrastructure/powerpoint/com_backend.py`, `infrastructure/powerpoint/capability_probe.py` | Handling `SlideShowView.Next` closing show after the final slide and `GetClickIndex` returning `msoClickStateBeforeAutomaticAnimations` (`-1` / `-2`) after `Previous()` on auto-animated slides. |
| `geovens/gInk` & `pubpub-zz/ppInk` | MIT upstream design notes (© Weizhi Nai) | Win32 layered click-through overlay & mixed-DPI monitor origin notes | MIT (© Weizhi Nai) | `ui/overlays/stage_overlay_window.py` | Dynamic `WS_EX_LAYERED \| WS_EX_TRANSPARENT \| WS_EX_NOACTIVATE` toggling and `MonitorFromPoint` + `GetMonitorInfoW` physical-to-logical rect mapping across mixed-DPI displays. |
| `microsoft/PowerToys` | MIT upstream reference (`main`) | `src/modules/MouseUtils/MouseHighlighter/`, `src/modules/ZoomIt/ZoomIt/` | MIT (© Microsoft Corporation) | `domain/annotations.py`, `ui/overlays/annotation_overlay.py` | Non-destructive Spotlight dim-veil + soft-feathered radial alpha cutout concepts. |
| `microsoft/UFO` | MIT upstream reference (`main`) | `ufo/automator/app_apis/powerpoint/powerpointclient.py` | MIT (© Microsoft Corporation) | `infrastructure/powerpoint/com_backend.py` | Defensive Win32 STA COM PowerPoint invocation and slide export patterns. |
| `psf/pyperf` & `sharkdp/hyperfine` | MIT upstream methodology | Warm-up trial separation, median/IQR dispersion, and environment noise warnings | MIT | `domain/benchmark.py`, `application/benchmark_service.py`, `ui/dialogs/system_dialogs.py` | Excluding warm-up runs from measured timing statistics, reporting median & IQR, and warning against over-interpreting noisy classroom runs. |
| `pyzo/pyzo` & Qt for Python `codeeditor` example | BSD-2-Clause / BSD-3-Clause | Line-number gutter geometry & current-line `ExtraSelection` concepts (zero Qt GFDL doc prose copied) | BSD-2 / BSD-3 | `ui/widgets/code_editor.py`, `ui/widgets/line_number_area.py` | Digit-aware gutter viewport margins and current-line/bracket `ExtraSelection` highlighting in PySide6. |
| `excalidraw/excalidraw` | MIT | Freehand Ramer-Douglas-Peucker stroke simplification & bounding-box eraser hit-testing concepts | MIT | `domain/annotations.py`, `domain/whiteboard.py` | Stroke simplification and eraser hit-testing geometry. |
| `UN-GCPDS/qt-material` | BSD-2-Clause | Token-parameterised QSS selector techniques | BSD-2 | `theme/palette.py` | Token-driven Fusion QPalette + QSS styling without hard-coded widget hex literals. |

**AI Studio skills:** six public skill repositories were studied while writing the built-in skills (ideas only, no code or text copied). The record, with commits and licences, is [resources/skills/THIRD_PARTY_SKILLS.md](resources/skills/THIRD_PARTY_SKILLS.md).

---

## 4. Strict License & Asset Exclusions Verified

- **No GPL / AGPL Code:** Zero code was copied from `OpenBoard-org/OpenBoard` (GPL-3.0-only), `Cimbali/pympress` (GPL-2.0+), or `PyQt5`/`PyQt6` (GPL/Commercial). All Qt bindings use `PySide6` (LGPLv3) exclusively.
- **No Commercial-Key / Watermarked SDKs:** `tldraw` is not used anywhere.
- **No Copied Documentation Prose:** Zero documentation prose was copied from Qt Documentation (GFDL), `microsoft/vscode-docs` (CC BY 3.0), or `MicrosoftDocs/VBA-Docs`.
- **No Third-Party Trademarks or Prototype Assets:** Zero Microsoft/VS Code logos, zero Storytold/ArtCraft brand assets (`docs/brand/*`), and zero code/sample outputs from `design/prototype/Presentation-Workspace/` are imported or bundled in runtime code.

---

## Google Sans typeface (bundled in `resources/fonts/`)

- Files: `GoogleSans-Regular.ttf`, `GoogleSans-Medium.ttf`, `GoogleSans-SemiBold.ttf`, `GoogleSans-Bold.ttf`
- Upstream: Google Fonts (`https://fonts.google.com/specimen/Google+Sans+Flex`, `https://github.com/googlefonts/googlesans-flex`)
- Licence: SIL Open Font License, Version 1.1 (`https://openfontlicense.org`)
- Bundled unmodified for UI typography in ReplSlide.

## Inter typeface (bundled in `resources/fonts/`)

- Files: `Inter-Regular.otf`, `Inter-SemiBold.otf`, `Inter-Italic.otf`
- Copyright (c) 2016 The Inter Project Authors (https://github.com/rsms/inter)
- Licence: SIL Open Font License, Version 1.1 (https://openfontlicense.org)
- The fonts are redistributed unmodified and are not sold on their own. Under the OFL they may be
  bundled, embedded and redistributed with software; the licence text is available at the URL above.

---

## Addendum (P1-5): Offline Math Typesetting in Notes

### `matplotlib` — Matplotlib License (PSF-based, BSD-compatible)
- **Upstream:** Matplotlib Development Team (`https://matplotlib.org/`)
- **License:** Matplotlib License Agreement (based on the PSF license; permissive, allows redistribution in binary form with the notice). Fonts it ships: DejaVu (Bitstream Vera licence + public-domain changes) and STIX (SIL Open Font License 1.1).
- **Used in:** `infrastructure/rendering/mathtext_renderer.py` — `matplotlib.mathtext.math_to_image` renders `$…$` / `$$…$$` LaTeX in the Notes preview to PNG in memory. No pyplot, no GUI backend, no network; the font cache is written under the app's cache folder (`MPLCONFIGDIR`).
- **Optional:** listed in `requirements.txt` and as the `math` extra in `pyproject.toml`. Without it, formulas show as code (the previous behaviour).
- **Its runtime dependencies** (installed by pip with it), all permissive: NumPy (BSD-3-Clause), Pillow (MIT-CMU / HPND), kiwisolver (BSD-3-Clause), fonttools (MIT), cycler (BSD-3-Clause), pyparsing (MIT), contourpy (BSD-3-Clause), python-dateutil (Apache-2.0 / BSD-3-Clause), packaging (Apache-2.0 / BSD-2-Clause), six (MIT).
