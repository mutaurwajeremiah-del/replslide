<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="resources/brand/replslide-primary-horizontal-dark.svg">
    <img src="resources/brand/replslide-primary-horizontal-light.svg" alt="ReplSlide" width="440">
  </picture>
</p>

**ReplSlide** is an offline Windows desktop app for presentations that involve live coding.
It puts your slides, your code, a whiteboard and a terminal in one window, and puts whatever
you choose on the projector: the slides, the code you are typing, or both side by side.

The name says what it joins: the **REPL** you code in and the **slides** you teach from.

| Part | What it is |
|---|---|
| **ReplSlide** | The desktop app |
| **ReplSlide Projects** | Your lecture folders: slides, code, notes and boards together |
| **Projector window** | What students see on the second display (`F11`) |
| **Lab** | The code workspace: Code, Notes, Whiteboard and Image modes |

## Download

Get the latest Windows build from the [Releases page](../../releases/latest).
Unzip it and run `ReplSlide.exe`. No installer, no internet and no account needed.

## What it does

### Present slides and code together
- Open a PowerPoint deck beside your code. With PowerPoint installed, the real slide show runs
  in the background, so animations, builds and video play as authored, while ReplSlide
  drives it (`PageUp` / `PageDown` work from any pane once the show is running).
- Without PowerPoint, slides still show as stills (via LibreOffice) or as a text outline.

### A projector that shows what you choose
- The **projector window** opens full screen on the second display (and opens by itself when you
  press Present with a projector connected).
- **Students see:** slides, code, code and output, whiteboard, a picture, slides and code, or
  slides and whiteboard. The live PowerPoint show is placed in the slides half of the projector.
- **Follow me** switches the projector to whatever you are working in, as you work. Speaker
  notes are never projected.
- Ink, highlights and Spotlight you draw over code or the whiteboard appear on the projector live.

### Live coding
- C, C++ and Python editor with syntax highlighting, checkpoints and a reference-backed
  `Tab` suggestion (only from code files you attach; no AI guessing).
- Run and build with your own installed `python`, `gcc`, `clang` or `cl`, with an
  interactive terminal, a Problems list and a step-by-step Execution Lens.
- Benchmark several implementations and chart the results (Complexity Studio).
- Session replay: play back through everything you typed during the lecture.

### Pointing things out
- Spotlight, pen, highlighter, box, arrow and pinned marks over slides, code, whiteboard
  and images, including on top of the live PowerPoint show.
- Whiteboard with maths stamps, handwriting-to-LaTeX (Math Ink) and equation history.

### In the classroom
- Presenter view with notes and timer on the laptop while the room sees the projector.
- Lecture cues: slides can switch the workspace to the right file or board for you.
- Share with the class: polls, quizzes and student work over the local network (QR code to join, no internet).
- Lesson packs and short explainer clips exported for students.
- Rehearsal and check before class, finished code that types itself as you talk, and slide timings.

### AI Studio: drafting a lesson (optional)
- Describe a lesson and get an editable PowerPoint deck, speaker notes, polls and short code
  examples. Attach your own files and the relevant pages are found and cited.
- Choose who writes it:

  | Choice | Cost | What leaves your computer |
  |---|---|---|
  | No AI (built-in outline) | Free | Nothing |
  | A free chatbot, by copy and paste | Free | What you paste into it |
  | A model on this computer (Ollama) | Free, can be slow | Nothing (Ollama "cloud" models do send) |
  | Your own Claude, OpenAI or Gemini key | Paid to the provider | What the consent box lists |

- Ask for changes in your own words ("make slide 3 simpler", "add a poll"). Only what you asked
  for changes, and every change can be undone. Files you edited by hand are copied aside first.
- AI-written code is never run for you, and nothing is presented or shared without your click.
  Check facts and code before you teach from them.

### Use your own assistant (MCP)
An assistant that speaks the Model Context Protocol (Claude Desktop, Claude Code, Cursor and
others) can build and edit a lesson with ReplSlide's own tools. Add this to its settings, with
your lesson folder:

```json
{"mcpServers": {"replslide": {"command": "C:\\path\\to\\ReplSlide.exe", "args": ["--mcp", "C:\\path\\to\\lesson folder"]}}}
```

The assistant sees that lesson and the files attached to it, so they go wherever the assistant
sends its conversations. It cannot run code, present or share anything.

Everything else works offline, and nothing is uploaded unless you choose it in AI Studio.

## Run from source

Requires Windows 10/11 and Python 3.10 or later.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

`requirements.txt` includes the optional extras (LaTeX preview in Notes, Classroom Share QR
codes); `pip install python-pptx` adds richer deck parsing. Microsoft PowerPoint enables the live slide show; without it the
app falls back to stills or an outline.

Useful flags: `python app.py --safe` (no PowerPoint automation or extensions) and
`python app.py "C:\path\to\project"` (open a project on start).

## Keyboard essentials

| Action | Shortcut |
|---|---|
| Start the show / from the current slide | `F5` / `Shift+F5` |
| Next / previous build or slide | `PageDown` / `PageUp` (during a show), `Alt+Right` / `Alt+Left` |
| Open or close the projector window | `F11` |
| Students see: next view | `Ctrl+Alt+P` |
| Spotlight / draw | `Ctrl+Shift+L` / `Ctrl+Shift+M` |
| Run / build / stop | `Ctrl+F5` / `Ctrl+Shift+B` / `Ctrl+Shift+F5` |
| Code, Notes, Whiteboard, Image | `Alt+1` … `Alt+4` |
| Search everything / all commands and shortcuts | `Alt+Q` / `F1` |

## Development

```powershell
pip install -r requirements.txt pytest ruff pyinstaller
python -m pytest tests -q          # unit + headless Qt UI tests
python tools\verify_pack.py        # layering, security and design-token checks
python tools\build_package.py      # builds dist\ReplSlide\ReplSlide.exe
```

Code layout: `ui/` (PySide6 widgets) → `application/` (services, no Qt) → `domain/` and
`infrastructure/` (PowerPoint COM, process execution, persistence), with shared types in
`contracts/` and `core/`. `ui/` never imports `infrastructure/`.

## Licence

MIT, see [LICENSE](LICENSE). Third-party components and their licences (Qt / PySide6 under
LGPLv3, dynamically linked) are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
