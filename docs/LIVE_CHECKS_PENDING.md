# Live checks still to do (Spacedesk + real hardware)

Run these **after** `dist\ReplSlide\ReplSlide.exe` has been rebuilt from master, and only with
the teacher's OK (they take over the laptop and the Spacedesk screen). Tick each box only after
seeing it on screen. Record results (PASS / FAIL + note) in this file and commit it.

Set-up used last time: Spacedesk screen DISPLAY20, 1600x720 at x=1920; laptop 1920x1080 @150%.
Open a project with code files (the "Algorithm Lab" acceptance project works).

## Results of the 2026-12-09 evening run (exe built from master 212ba945)

Seen on screen (laptop + Spacedesk DISPLAY20). Items not listed here are still open.

| Check | Result | What was seen |
|---|---|---|
| A3 Studio verdicts | PASS | Python bubble/insertion N=100..3000, 3 runs: "O(n²) or O(n³)" tie, no decisive O(n³). |
| A4 Flat series | PASS | C sorts flat: note says "runtime barely grows", no "fit about equally well" tie. Projector axes read 1 s / 500 ms / 1k 2k 3k, unit not clipped. (Origin label reads "0 µs" while the rest is ms/s: cosmetic.) |
| A5 Caption wraps | PASS | Six-file caption wraps to 2 lines; projector window stays 1600 px wide. |
| A6 Caption separators | PASS | "vs" and "—" read cleanly. |
| A7 Presenter View bottom row | PASS | Control > Whole app, then "Back to the Presenter View": button row in the same place, not clipped. |
| A8 Console tail | **FAIL** | bubble_sort.py with stdin "5 5 3 1 4 2" + EOF: the output holds "1 2 3 4 5", but Compact shows the command line, an empty output row and "finished". The printed line is not visible. |
| B1 Slide stepping | PASS | Presenter View Next/Prev moves the projector (Live PowerPoint). Presenter View catches up about 1 s after the projector. |
| C1 Tidy button | **FAIL (partly)** | The "Tidy handwriting" menu works (Auto-tidy, Writing size, Strength, Tidy Now, Preview Tidy, Restore Original Writing), but in the Split layout the button has no visible icon: it sits under the Clear-board button. |
| C2 Auto-tidy | PASS | Two big words written with the mouse became small, level, still hand-drawn "HI IT" after the pause. |
| C5 Undo a tidy | PASS (toolbar Undo) | Undo brought the untidied stroke back. Ctrl+Z not checked (the key went to another widget). |
| C6 Drawings not shrunk | **FAIL** | One long freehand stroke (a drawing, ~550 px) was shrunk to letter size; Undo restored it. |
| C7 Board on projector | PASS | Projector Shows: Whiteboard shows the tidied "HI IT" on DISPLAY20. |
| C9 Settings saved | PASS (saved; restart not done) | settings.json holds whiteboard.ink_refine=true, size 24, balanced. |
| D1 Join slide | PASS | Start Classroom Share with the projector open: full-screen join slide (QR, address, PIN) on DISPLAY20; laptop shows only the status chip. Share page answered HTTP 200 on the LAN address. |
| D3 Hide join slide | PASS | Status-bar Hide and Esc on the projector both return it to the slides; sharing kept running. |
| D4 Show join slide | PASS | Presenter View "Show or hide the class join slide" brings it back. |
| D5 Stop removes it | PASS | Stop Classroom Share closes the join slide and the chip; the share address stops answering. |
| E6 Commons search (core) | PASS (no UI) | Real search for "photosynthesis": 5 images + 5 videos with licence and author; one picture downloaded (502 KB). Not yet clicked through in the dialog. |
| E4 Gemini key | UNTESTED | No working key yet. The key tried was pasted into the *model* field (plain text in settings.json) and Google answered 403 PERMISSION_DENIED for every model with it. |
| E5, E7, B6 (real provider calls, AI pictures, Remove Key) | UNTESTED | Waiting for a working API key from the teacher. |

Still open: B2-B5, C3, C4, C8, D2 (phone scan), E1-E3, E8, E9.
Untested until a working key is available: E4, E5, E7, B6.

Fixed on branch fix/live-run-a8-c1-c6. Re-checked live on 2026-12-10, running from source (not the exe), laptop and Spacedesk: all three now PASS.

- **A8:** the console output now always keeps room for one whole line at the current font size. A shorter output area made Qt scroll past the last line, which showed an empty row. Live: "1 2 3 4 5" shows under the run in Compact, and "0 6 7 8 9" with the projector open.
- **C1:** the Tidy button is now an icon button (sparkles) like its neighbours, so a crowded toolbar can no longer squeeze it blank. Live: the sparkles icon shows next to the bin in the Split layout.
- **C6:** besides very tall strokes, big shapes (at least 150 x 150 px) and long, nearly straight slanted lines (150 px or longer, rising 100 px or more) now count as drawings and are only smoothed. Flat underlines still move with their words. Live: with auto-tidy on, a long slanted line kept its size, while a short stroke drawn next to it shrank to letter size.

## 2026-12-10, skills branch: PowerPoint checks without Spacedesk

Run on this laptop with desktop PowerPoint 16.0 through PowerPoint's own automation (COM): PowerPoint ran hidden and opened each deck read-only. Nobody clicked through the app's UI.

| Check | Result | What was seen |
|---|---|---|
| B5 / E9 Open the generated deck in PowerPoint, **exe from master f3e20873** | **FAIL** | PowerPoint refuses every deck the current builder writes. The Dec 9 demo deck and a fresh 3-slide deck both fail to open (COM error 0x80CBA00B; other zip readers accept them). Cause: `.rels` parts declared with the `officedocument` content type instead of `package`. |
| B5 / E9 Same, **skills branch** (after the fix) | PASS | The three sample decks (10, 8 and 10 slides) open, and every slide exports as a picture. A picture deck opens: picture shown, alt text "Diagram of a leaf cross-section" read back from PowerPoint, credit caption under the picture readable. |
| Rendered QA (new) | PASS | Render & inspect flagged the lecture deck's code slide, where content reached the bottom edge, and the picture confirmed it. After the builder fix, all three sample decks rendered with no findings. |

Still to see by hand: double-clicking a deck from the rebuilt exe opens it without a repair prompt.

### App run from source (skills branch), driven through its UI

| Check | Result | What was seen |
|---|---|---|
| E1 Setup guide | PASS | First open of AI Studio (Ctrl+Shift+A, clean settings) showed the 4-step guide; Finish saved `ai_studio.onboarded`. The second open, and the open after restarting the app, showed no guide. The Setup Guide button reopened it at step 1. |
| E8 Ask AI, offline | FAIL, then PASS after a fix | First run: stuck on "Choosing features..." with an empty list. The background worker was collected before it ran. Fixed on this branch (`ui/dialogs/ai_studio_extras.py`, test `tests/ui/test_ai_studio_async.py`). After the fix: 5 suggestions in under a second (live poll, Classroom Share, Benchmark, presenter cues, Stage + Presenter View), each with its reason, "Answered by ReplSlide's built-in advisor (offline)". |
| E8 Open Selected Feature | Not checked | Tried from the Home screen with no project open; nothing visible happened. Needs a project open. |

Not run this time: E2 (attach Word/PDF/PowerPoint files), E3 (copy prompt), B2 (Export R), C3/C4/C8 (whiteboard tidy). They need no Spacedesk and are still open.

## 2026-12-10 afternoon: the checks that need no Spacedesk (app from source, master 4b5c6945 + fixes)

Run on the laptop only, from source with a throwaway profile, slides in outline mode so the
teacher's own open PowerPoint was not touched. Project: the Sorting_Algorithms_Lesson sample.

| Check | Result | What was seen |
|---|---|---|
| E8 Open Selected Feature | PASS | Ask AI: "Measure how the running time of sorting algorithms grows with input size: empirical complexity" suggested Empirical Complexity Studio; Open Selected Feature opened it on top. Note: the offline advisor does not match plurals ("benchmarks") or "sort" for "sorting". |
| B2 Export R | PASS | Complexity Studio study (main.c and sort_demo.py, N 100-3000, 6 sizes, 3 runs) > Export R script: a 274-line script; `Rscript` (R 4.6.2) ran it and drew the graph. Small issues: the legend covers the top-left points; the table says "Sure 97%" for an O(1) fit whose R² is 0; one y-axis label reads "0 µs" among ms labels. |
| E2 Attach files | PASS (content notes) | A .pptx, .docx, .pdf and a scanned (image-only) PDF: character counts 1,802 / 396 / 402; the scanned PDF shows "not usable: no text found (a scanned PDF needs OCR first)". Offline build: "From Your Materials" is slide 3 (after a poll, not straight after the title); the lesson notes have a "From your attached materials" section. Content notes: some noisy bullets, a CS-style poll and a "Python vs C++" slide in a biology lesson; the lesson plan used the 30 minutes in the request while the Duration box still said 50. |
| E3 Free account bridge | PASS as far as it goes | Copy Prompt put a 7,985-character prompt (with the attached materials) on the clipboard; Open ChatGPT / Claude / Gemini each opened the site in the browser. A reply with no JSON gave a plain error; a chatbot-style reply (JSON in a code fence with chatter around it) built a deck that used its poll and objectives. **Not done:** pasting into a real chatbot and sending (that would send from the teacher's account). |
| Find Sources (Research tab), first live run | PASS | With online sending off: a plain refusal. With it on, the consent box named the bytes and host (OpenAlex 233 bytes to api.openalex.org; Wikipedia 195 bytes to en.wikipedia.org) and Show Details gave the exact URL. No: "Nothing was sent." Yes: 10 real results each (e.g. "Photosynthesis: Carbon Fixation", Kumar & Singh 1976; "C4 carbon fixation"). Add to Sources added it as "not yet verified". |
| C4 Preview tidy, Accept / Cancel | FAIL, then PASS after fixes | Two bugs. (1) Writing "HIT": the T's crossbar became a line of its own and was blown up to writing height (5x longer) while "HI" shrank. Fixed in `domain/ink_refinement.py` (flat straight strokes such as crossbars, dashes and underlines now follow their letters and never set the letter size); test `test_crossbars_stay_with_their_letters` uses the exact strokes. (2) The Accept / Cancel buttons were in the accessibility tree but not on screen: the toolbar had no room left. They now sit in their own bar under the toolbar during a preview ("Tidy preview (blue): keep it?"). After both fixes: the preview reads "HIT" correctly, Cancel leaves the board as it was, Accept keeps it ("Tidied 6 strokes"). |
| C3 Writing size and strength | PASS (via Preview Tidy) | Menu > Writing size > 40 px and Strength > Strong: saved to settings at once; Preview Tidy at 40 px made the word about twice the height of the 24 px preview. Auto-tidy of *new* writing was not tried. |
| C8 Close and reopen | PASS | After Accept, the app was closed and started again and the project reopened: the tidied writing was there, and Restore Original Writing brought back the raw "HIT" ("Original writing restored (6 strokes)"). The 40 px size choice also survived the restart. |
| AI Studio Generate Plan | FAIL, then PASS after a fix | Generate Plan jumped to the Free Account tab (it switched to tab number 1, which moved when Free Account was added). Now it switches by name and lands on Plan. |
| AI Studio Research tab width | FAIL, then PASS after a fix | Long service names made the tab wider than the window: Find Sources showed as "F" and the YouTube and picture buttons were cut off. The dropdowns now have a fixed width (full name in the list and the tooltip) and YouTube moved down a row; the whole tab now fits with no sideways scrollbar. |

Still not run: E4-E7 and E9 (need a real key or PowerPoint), the real chatbot round-trip in E3,
A3/A4 as formal runs, and everything that needs Spacedesk. Ctrl+Z after a tidy and auto-tidy of
new writing were not tried live (both are covered by tests).

## 2026-12-10 night: ChatGPT round-trip and the last click-run bugs (from source, recorded)

**Real chatbot round-trip: PASS** (video docs/recordings/v1.1.1-chatbot-round-trip.mp4, gitignored).
Sorting lecture request > Free Account > Copy Prompt > the teacher pasted it into ChatGPT (free
account) and copied the reply with ChatGPT's own Copy button > pasted in ReplSlide > Build.
- First try FAILED: "The pasted reply has no JSON object in it." ChatGPT's Copy button turns the
  JSON into Markdown text: a backslash at the end of every line, indents as `&#x20;`, links as
  `https\://`. Fixed: the pasted reply is repaired before reading (valid JSON escapes kept); a
  reply that has JSON but can't be read now says so instead of "no JSON".
- After the fix: "Built from your chatbot's reply". ChatGPT's 4 objectives, 2 misconceptions, poll
  (question, options, right answer, why each wrong answer is wrong) and 2 sources are in the deck
  and files, sources marked unverified.

**Found by the round-trip and fixed**
| Problem | Before | After |
|---|---|---|
| Sorting lecture content | binary-search slides, `binary_search.py/.cpp`, "linear vs logarithmic" chart, "monotonic ordering" takeaway: any topic with "sort", "algorithm" or "complexity" used the search template | sorting slides, a Bubble Sort vs Quick Sort demo in Python and C++ (same comparison counts: 10 and 7 on [5, 2, 9, 1, 7]), O(n²) vs O(n log n) chart and table |
| Topics with no built-in content (e.g. recursion) | got the binary-search code and Big-O chart | no borrowed code or chart |
| Title slide / prompt "Topic:" line | "Prepare a 20-minute lecture comparing Bubble Sort and Quick Sort for fir" | "Bubble Sort and Quick Sort"; a long topic is cut between words with "…" |
| Build when the project already has a file of the same name | **overwrote it silently** | keeps the teacher's file and says so in Validate |

**Click-run leftovers, fixed**
| Problem | After |
|---|---|
| Opening a project froze the window ~4.6 s while PowerPoint opened the deck | PowerPoint opens the deck in the background; the Stage says "Opening the slides in PowerPoint…" and the code is usable at once; closing or reopening meanwhile is safe (the late deck is closed, never shown) |
| Only the starter tabs came back on reopen | every open code tab and the active one are saved on close and restored (deleted files skipped) |
| Ctrl+Shift+A "did nothing" once | works from the editor, the Stage and the menu bar (test). It also opened a new, identical AI Studio window over the last one each time, which looks like nothing happened: now the open window is brought to the front |

**Live re-checks after the fixes (same night, real PowerPoint, recorded)**
| Check | Result |
|---|---|
| Window freeze while the sample project opens (UI thread timed every 50 ms) | PASS: longest stall 1.0 s right at the click (was 4.6 s); slides ready at 4.5 s while the window keeps working |
| Reopen from Recent Projects, twice | PASS: longest stall 0.22 s, slides ready in about 0.5 s |
| Ctrl+Shift+A in the real app | PASS: AI Studio opened (setup guide first, as on a fresh profile) |
| Sorting lecture built offline in the real app (video kept locally) | PASS: "Bubble Sort and Quick Sort", 10 slides all about sorting, no binary search; `src/sort_compare.py` and `.cpp` built, compiled and printed the same counts (10 and 7) |

Rendering that deck through PowerPoint showed four layout flaws, all fixed and re-rendered:
- The opening question slide's long title ran into "Make a guess before we start." Long title-slide
  headings now step down in size so they fit in two lines.
- The poll slide showed the four answers but not the question. A content slide's subtitle (the
  poll's question) is now drawn under the title, and the content moves down to make room.
- The step-count chart curved below zero (PowerPoint smoothing steep data). Line charts now use
  straight segments.
- The sketch graph drew O(n²) under O(n log n) for small n. The faster curve now stays above the
  slower one everywhere, and the binary-search graph had its two labels swapped (O(log n) on the
  steep curve): fixed.

Found by the full test run afterwards, fixed:
- **Opening a 1-2 MB code file froze the window 1.5-5 s.** Full syntax colouring costs about 1.4 s
  per MB on the UI thread, and only files over 2 MB got the light colouring. The cut-off is now
  0.25 MB (Settings > Editor, now in steps of 0.05 MB), so any open stays under about half a second;
  a 2 MB file opens in well under a second (test).
- Closing the app while the R/LaTeX/NumPy check was still running logged an error (the check wrote
  to a Home screen label that was already gone). A late report is now ignored.

## 2026-12-10 evening: recorded click run (from source, real PowerPoint, laptop screen)

Fresh profile (throwaway APPDATA), app run from source, every click a real mouse click, screen
recorded (9 min video, kept locally as docs/recordings/v1.1.1-click-run-2x.mp4, 2x speed).

| Action | Clicks | Result |
|---|---|---|
| Welcome > Get Started | 1 | PASS, closed in about 0.5 s |
| Try Sample Project | 1 | PASS, open with the live slide aligned in the Stage in 4.8 s (see freeze note) |
| Run main.c | 1 | PASS, compiled and ran in 390 ms, right output, exit code 0 |
| Present | 1 | PASS, show started, Do Not Disturb tip shown, Got It closed it |
| Next x4 / Previous | 1 each | PASS, one bullet per click, back exactly one |
| Draw on the live slide (top Annotate, Stage pen, Ctrl+Shift+M) | - | **FAIL, fixed below** |
| End Show | 1 | PASS (label kept "Step 3 of 4", fixed below) |
| Whiteboard: draw | 1 | PASS, ink where the mouse went |
| sort_demo.py > Run | 1 | PASS, Python ran in 458 ms, complexity label changed |
| Presets > Live Coding | 1 + 1 | PASS, layout changed at once, slide rescaled cleanly |
| Present again in the narrow Stage | 1 | PASS, resumed on slide 2, slide fits its box at 16:9 |
| Home | 1 | PASS, project listed under Recent Projects |
| File > Close Project | 2 | PASS (the old close-and-reopen crash did not come back) |
| Reopen from Recent Projects | double-click | PASS, Live Coding layout and slide 2 kept |
| Close the app (X) | 1 | PASS, closed with its PowerPoint, nothing left running |

Fixed after the run (tests in tests/ui/test_bad_cases.py; all fail on the old code):
- **Ink on a live slide drew nothing.** The Stage pen armed only the layer under PowerPoint's
  window; Ctrl+Shift+M inked the code because focus stayed in the editor; and the on-top ink
  window let every stroke through to PowerPoint, because Windows passes clicks through fully
  transparent pixels. Now the Stage pen and Spotlight drive the on-top window (both ways),
  starting a show moves keyboard focus to the Stage, and the armed window paints an invisible
  1/255 fill so it catches the pen. Checked with real mouse strokes and a screen grab: the ink
  shows on the slide, from the pen button and from Ctrl+Shift+M.
- After End Show the Stage and status bar still said "Step 3 of 4"; now "Slide 2 of 4".
- While PowerPoint opened the deck the Stage showed "Slide 0" and "Separate Slide Show Window";
  now "Opening the slides in PowerPoint…".

Not fixed yet (both fixed later the same night, see "night: ChatGPT round-trip" below):
- ~~Opening a project with live PowerPoint freezes the window for about 4.6 s~~
- ~~Only the active file tab comes back on reopen~~

## 2026-12-10 late: slide checks with real PowerPoint (from source, laptop screen only)

PowerPoint freed by the teacher. Live show (com_live) in the Stage, 1920x1080 @125%. Every step
pressed with Next; at each fully built slide the Stage frame was compared with PowerPoint's own
export of the same slide (mean pixel difference out of 255, and how far the content box moved).
Test decks only; the teacher's greedy deck was checked through a copy, the original never opened.

| Deck | Steps vs PowerPoint | Picture vs PowerPoint |
|---|---|---|
| F-A basic steps (2 clicks) | PASS 1.0 > 1.1 > 1.2 > 2.0 > end | PASS diff 0.3 / 0.2, no shift |
| F-B chained effects | PASS 1.0 > 1.1 > 2.0 > end | PASS diff 0.5 / 0.1 |
| F-C auto advance | PASS slides move on by themselves | PASS diff 0.2 / 0.1 |
| F-E hidden slide | PASS 1 > 3, hidden 2 skipped | PASS diff 0.1 |
| Sample project deck (4 slides, 3 clicks each) | PASS | PASS diff 1.1-1.7, shift 0.2% |
| AI Studio deck (8 slides, slide 6 hidden) | PASS, 6 skipped | PASS diff 0.4-2.4 |
| Teacher's greedy deck copy (12 slides) | PASS after fix (slide 1 said "Step 3 of 2") | PASS diff 0.8-5.6 (5.6 = a text-heavy slide: same layout, the export just draws text a little bolder) |
| 4:3 deck | PASS steps | FIXED: pictures were squashed into 16:9 |

**Fixed (tests in tests/unit/test_slide_show_hardening.py, tests/ui/test_bad_cases.py)**
- The Stage showed black with only the slide's top-left corner at the bottom right: PowerPoint
  re-centres its show window on the screen for ~1.3 s after starting, after the embed retries ran
  out. The poll now puts the show back in its box (moved: always; refused size: 3 tries).
- Slide 1 of the greedy deck (an automatic animation, then 3 clicks) showed "Step 3 of 2":
  PowerPoint itself reports click 3 of 2 there. The step shown is capped at the step count.
- 4:3 (and portrait) decks: slide pictures for previews, phones and picture mode were exported at
  16:9 and came out stretched. They now keep the deck's own shape (480x360, 960x720).
- Esc pressed in PowerPoint, or PowerPoint crashing, ended the show with no word. Now: "The slide
  show was closed outside ReplSlide ... Press Shift+F5 to carry on from slide N." Shift+F5 after
  killing PowerPoint mid-show restarted on the right slide.
- After ReplSlide itself crashed mid-show, F5 failed with "PowerPoint couldn't complete that
  action." (PowerPoint kept the dead show). Leftover shows of the deck are now ended first, and a
  stuck show is cleared and retried once; the teacher's own decks and shows are never touched.
  Crash then F5: 5 of 5 started.
- Deck saved over while showing: the Reload button showed for one poll (0.15 s) and vanished. It
  now stays until Reload; the running show carries on with the old version.

**Checked and fine**
- Teacher's own deck open in PowerPoint while ReplSlide shows another: still open, unsaved
  changes untouched, PowerPoint left running and visible after ReplSlide closed.
- Picture mode (com_stills) start and Next on the 16:9 and 4:3 decks.
- PowerPoint busy recovering a crashed deck: "PowerPoint isn't responding." in plain words.

**Not covered:** a modal dialog open inside PowerPoint during a show; PowerPoint not installed
(outline and PDF fallbacks are covered by the existing tests only); the projector screen itself
(v1.1.2, needs Spacedesk or a real projector).

## 2026-12-10 evening: v1.1.1 hardening sweep (branch hardening/v1.1.1, from source, offscreen)

Automated, laptop only, throwaway profiles, slides in outline mode (the teacher's PowerPoint was
not touched). Every one of the app's commands pressed once, then 25 bad cases one process each.

**The three suspected click bugs from the live run**
- "The app ignores Close / Alt+F4": not a bug. A real click on X and a real WM_CLOSE close it at
  once; the automation tool's UI-Automation "invoke" and posted Alt+F4 are not real input.
- "Ctrl+Shift+A does nothing with the whiteboard focused": not a bug (works from code, board and notes).
- Enter in an AI Studio box pressed a button the teacher never touched (opened the Setup Guide): REAL, fixed.

**Fixed (each has a test)**
| Problem | Before | After |
|---|---|---|
| Close Project, then open one again | **app crashed** (access violation / heap corruption) within 1-7 tries, also on a real display | 75 cycles clean; test runs 12 every time |
| Projector Preset | froze ~3.8 s | ~0.1 s |
| Highlight (key 3) after a pen | kept drawing the pen colour | yellow highlighter |
| Apply / Dismiss / Undo Cue, Back to Presenter View with nothing to act on | did nothing, said nothing | say what is missing |
| Save a read-only / locked file | silent; edit stayed unsaved | "Couldn't save main.c: the file is read-only, or another program has it open..." |
| Close > Save All when the save fails | **closed anyway, edits lost** | stays open and says why |
| Damaged project.pw.json | opened the backup copy silently | opens the backup and says so |
| Empty C file / no main() | raw "undefined reference to `WinMain'" and "Compilation failed. 0 errors." | "Compilation failed. 1 error: No main() function..." |
| Any compile error | summary said only the count | summary names the first error |
| Blank lines a program prints | vanished from the Terminal | kept |
| Program printing very fast (300k lines) | window froze 1-3.5 s at a time | worst stall 0.2-0.4 s |
| 4 MB source file | hung for minutes (parse + highlighter + complexity hint) | opens in 0.6 s |
| Binary file named .c | opened as garbage (and saving would wreck it) | refused in plain words |
| Source saved in Windows-1252 (é, ñ) | accents became U+FFFD; next save made it permanent | accents kept |
| Zero-byte / random file named .pptx | "Attached presentation" with no slides | refused: "isn't a PowerPoint file ReplSlide can read" |
| Random bytes named .png | "Imported image" showing nothing | refused |

**Checked and fine:** opening a folder that is not a project; an empty project file (schema
message); corrupt settings.json at start-up (kept a .corrupt copy, started with defaults);
corrupt whiteboard file; Unicode and spaces in project and file names (Python and C both run,
"¡Hola, 世界!" prints right); bad new-file names (`../`, `con.c`, `a:b.c`, blank, 300 chars);
infinite loop then Stop (stops in under 0.5 s); a program waiting for input (prompt shown);
Python syntax error (shown in the Terminal and Output); missing .pptx; offline AI with sending
off (plain refusal before anything is sent).

**Not covered here:** the network actually down while AI sending is on; a C compiler set to a path
that doesn't exist (the app quietly falls back to the one it finds: worth a notice later);
slide quality and animations; the recorded live click run on the built exe.

## A. Fixes from the 2026-12-09 Spacedesk run (merged in PR #3, never re-checked live)

- [ ] **5. Projector caption wraps.** Complexity Studio > compare 3+ files > *Show on Projector*.
      The long "a vs b vs c — runtime against input size" header wraps; the projector window
      stays 1600 px wide (it grew to 1768 px before).
- [ ] **6. Caption separators.** Same caption: "vs" and the dash read cleanly, no stray entities.
- [ ] **7. Presenter View bottom row.** Presenter View > Control > *Whole app*, then press the
      "Presenter View" status-bar button (or Ctrl+Alt+V). The bottom button row is not lower or clipped.
- [ ] **8. Console tail.** Run a program that prints a final line (e.g. bubble_sort.py with stdin).
      The laptop terminal (Compact) shows the printed line, not only the echoed input + "finished".
- [ ] **3. Studio verdicts.** Python bubble/insertion sort N=100..3000, 3 runs: no decisive
      "measured O(n³)"; a tie (O(n²) or O(n³)) is acceptable.
- [ ] **4. Flat series.** bubble_sort.c (flat): no "fit about equally well" tie note; axis labels
      read like "1M" / "s", and the y-axis unit is not clipped.

## B. Never checked live at all

- [ ] PowerPoint slide stepping on the projector (Present, Next/Prev from the Presenter View).
- [x] Export R script from the live app (Complexity Studio > Export R). PASS 2026-12-10, R 4.6.2 drew the graph.
- [ ] Annotation ink drawn on the projected slide shows on the Spacedesk screen.
- [ ] Classroom Share (see section D for the new join slide).
- [ ] AI Studio: open the generated PPTX in PowerPoint (PowerPoint is single-instance: close other decks first).
- [ ] AI Studio: one real provider call with the teacher's own key (needs consent in the dialog).

## C. Whiteboard handwriting cleaner (new, this wave)

- [x] Whiteboard toolbar shows the **Tidy handwriting** button ("Aa"). (2026-12-10: a sparkle icon, not "Aa".)
- [ ] Turn **Auto-tidy** on, write two words with the pen/finger/stylus, pause: after about a
      second the words become smoother, level and the chosen size. They still look handwritten
      (not typed text).
- [~] Change **Writing size** (16 / 20 / 24 / 32 / 40 px) and **Strength** (Light / Balanced /
      Strong); new writing follows the new choice. (2026-12-10: PASS through Preview Tidy; auto-tidy of new writing not tried.)
- [x] **Preview tidy** (auto-tidy off): the tidied version is shown as a preview; *Accept* keeps it,
      *Cancel* leaves the board as it was. (2026-12-10: PASS after two fixes, see the table above.)
- [ ] **Restore original writing** puts the raw strokes back; Ctrl+Z undoes a tidy.
- [ ] A drawing (big shape drawn freehand) is only smoothed, not shrunk to text size.
- [ ] Projector shows the board (Presenter View > Shows: Whiteboard): the tidied writing appears on
      the Spacedesk screen too.
- [x] Close and reopen the project: tidied writing and "Restore original" both still work. (2026-12-10 PASS, after an app restart.)
- [ ] Settings survive a restart (auto-tidy on/off, size, strength).

## D. Classroom Share join slide (new, this wave)

- [ ] Start Classroom Share while the projector is open: the projector shows a full **join
      slide** (big QR code, address and PIN). The laptop does **not** show a large QR.
- [ ] A phone scans the QR from the Spacedesk screen and joins.
- [ ] **Hide join slide** (button in the share panel, or Esc on the projector) returns the
      projector to what it showed before (slides / code / board). Sharing keeps running.
- [ ] **Show join slide** brings it back for late students.
- [ ] Stopping the share removes the join slide automatically.

## E. AI Studio additions (new, this wave)

None of these needs Spacedesk; they need the laptop and, for E4-E7, an internet connection and
the teacher's own key or account. Every online step must show the consent box with the exact
text first; nothing may be sent if you press No.

- [ ] **E1. Setup guide on first open.** Tools > AI Studio: the 4-step Setup Guide appears once;
      it does not appear on the next open; the *Setup Guide* button reopens it.
- [x] **E2. Attach files.** (2026-12-10 PASS, content notes above.) Attach a real Word handout, a PowerPoint and a PDF. Each shows its
      character count (a scanned PDF shows "not usable"). Build offline: the deck has a
      "From Your Materials" slide after the title and the lesson notes list the key points.
- [x] **E3. Free account bridge.** (2026-12-10 night: PASS with real ChatGPT, after the copy-button fix.) Free Account tab > Copy Prompt > Open ChatGPT (and Claude,
      Gemini): the chatbot opens in the browser. Paste, send, copy the whole reply back, Build:
      the deck uses the chatbot's objectives and polls. A reply with no JSON gives a plain error.
- [ ] **E4. Test Connection** with a real key (OpenAI, Anthropic, Gemini): the status line says
      Text / JSON / Pictures. A wrong key gives a plain error, not a crash.
- [ ] **E5. Remove Key** deletes the key: Windows Credential Manager no longer lists it.
- [ ] **E6. Wikimedia Commons search** (Research tab): pictures come back with licence and author;
      "Add Selected" puts the picture on its own slide with a credit line; a video adds a linked
      video reference. *Never called for real yet: the request shape is from the API docs only.*
- [ ] **E7. Generate Picture with AI** (OpenAI or Gemini key): the picture is saved under
      `assets/ai_images` and appears on a slide at the next build. Anthropic / Ollama /
      offline keep the button disabled with a reason. *Never called for real yet.*
- [x] **E8. Ask AI** tab (offline part, 2026-12-10 PASS; online picks need a key): offline advice lists real features; *Open Selected Feature* opens it
      (for example Complexity Studio). With an online provider, consent first, then the AI's picks.
- [ ] **E9. Open the built deck in PowerPoint** (close any running PowerPoint first): the
      pictures show, their alt text is set, and the credit caption is readable.
