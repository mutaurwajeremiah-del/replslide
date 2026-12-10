# Third-party provenance (AI Studio)

The repository-wide record is [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md). This page covers only what AI Studio adds.

## New runtime dependencies

None. AI Studio uses:

- the Python standard library: `urllib`, `json`, `zipfile`, `zlib`, `hashlib` and `ctypes`, the last for Windows Credential Manager through `advapi32`;
- PySide6, as before;
- NumPy, for Math Ink Stage 5 only. NumPy is already installed and shipped as a matplotlib dependency (BSD-3-Clause; see THIRD_PARTY_NOTICES.md under matplotlib). Stage 5 switches itself off when NumPy is missing.

`keyring` is used only if it is already installed. It is not required.

## Formats and APIs implemented from public specifications

| What | Specification | Code |
|---|---|---|
| PPTX packages | ECMA-376 Office Open XML (PresentationML, DrawingML, DrawingML Charts) | `infrastructure/powerpoint/pptx_builder.py`, `pptx_parts.py`, `pptx_qa.py` |
| Windows Credential Manager | Win32 `CredReadW` / `CredWriteW` / `CredDeleteW` / `CredFree` (documented Windows API) | `infrastructure/ai_studio/secrets_store.py` |
| OpenAI-compatible, Anthropic, Gemini and Ollama HTTP APIs | Each provider's public HTTP API documentation | `infrastructure/ai_studio/provider_http.py` |

No code was copied from SDKs or other repositories for these features.

## Content

- **Curated references** (`application/ai_studio/research_library.py`): bibliographic citations of five published papers (authors, year, title, venue). They are citations only; no text from the papers is reproduced.
- **Demo video link:** the demo prompt contains a teacher-style link to 3Blue1Brown, "Eigenvectors and eigenvalues | Chapter 14, Essence of linear algebra" (`https://www.youtube.com/watch?v=PFDu9oVAE-g`). Its title and URL were checked by a web search on 2026-12-09. The deck links to it; nothing is downloaded or embedded.
- **Research dossier** ([research/](research/)): supplied by the project owner, generated externally, and kept with a provenance header. Its claims, including that sources were "verified", have not been re-checked.
- **Math Ink templates and corpus:** synthetic stroke shapes generated in code (`domain/math_ink_stage5.py`, `domain/math_ink_corpus.py`). No third-party handwriting data is used.
- **Generated lesson content:** offline content comes from templates in `pedagogy_engine.py` and `builders.py`. Provider-drafted outlines are marked in provenance with the provider and model id.
- **Skills** (`resources/skills/`): written for ReplSlide. Six public skill repositories (MIT, one Apache-2.0) were studied for ideas; nothing was copied. Commits, licences and what was taken: [resources/skills/THIRD_PARTY_SKILLS.md](../../resources/skills/THIRD_PARTY_SKILLS.md).
