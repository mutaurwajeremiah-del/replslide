# Live checks still to do (Spacedesk + real hardware)

Run these **after** `dist\ReplSlide\ReplSlide.exe` has been rebuilt from master, and only with
the teacher's OK (they take over the laptop and the Spacedesk screen). Tick each box only after
seeing it on screen. Record results (PASS / FAIL + note) in this file and commit it.

Set-up used last time: Spacedesk screen DISPLAY20, 1600x720 at x=1920; laptop 1920x1080 @150%.
Open a project with code files (the "Algorithm Lab" acceptance project works).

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
- [ ] Export R script from the live app (Complexity Studio > Export R).
- [ ] Annotation ink drawn on the projected slide shows on the Spacedesk screen.
- [ ] Classroom Share (see section D for the new join slide).
- [ ] AI Studio: open the generated PPTX in PowerPoint (PowerPoint is single-instance: close other decks first).
- [ ] AI Studio: one real provider call with the teacher's own key (needs consent in the dialog).

## C. Whiteboard handwriting cleaner (new, this wave)

- [ ] Whiteboard toolbar shows the **Tidy handwriting** button ("Aa").
- [ ] Turn **Auto-tidy** on, write two words with the pen/finger/stylus, pause: after about a
      second the words become smoother, level and the chosen size. They still look handwritten
      (not typed text).
- [ ] Change **Writing size** (16 / 20 / 24 / 32 / 40 px) and **Strength** (Light / Balanced /
      Strong); new writing follows the new choice.
- [ ] **Preview tidy** (auto-tidy off): the tidied version is shown as a preview; *Accept* keeps it,
      *Cancel* leaves the board as it was.
- [ ] **Restore original writing** puts the raw strokes back; Ctrl+Z undoes a tidy.
- [ ] A drawing (big shape drawn freehand) is only smoothed, not shrunk to text size.
- [ ] Projector shows the board (Presenter View > Shows: Whiteboard): the tidied writing appears on
      the Spacedesk screen too.
- [ ] Close and reopen the project: tidied writing and "Restore original" both still work.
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

Filled in as each piece lands; see the "AI Studio" section of the PR description.
