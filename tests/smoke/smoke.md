# Manual Classroom Smoke-Test Checklist (`tests/smoke/smoke.md`)

Run through this 10-minute pre-lecture smoke checklist on target Windows classroom hardware:

- [ ] **1. Cold Launch & Home Readiness:** Launch `PresentationWorkspace.cmd` (or `python app.py`). Confirm the Home screen opens in `< 2 s` and **Machine Readiness** accurately lists PowerPoint, Python, and C/C++ compiler status.
- [ ] **2. Sample Project Flow:** Click **Try Sample Project**. Confirm `Sorting_Algorithms_Lesson` opens with `main.c` and `sort_demo.py` tabs, `sort_ref.c` attached in the Reference bar, and 4 lecture slides loaded in the Stage pane.
- [ ] **3. Live Code Build & Interactive Run:** Press `Ctrl+F5` on `main.c`. Confirm sorted numbers appear in **Terminal** and status returns to `Finished`.
- [ ] **4. Reference Completion & Comparison:** Place cursor inside `main.c`, press `Tab`, and confirm a suggestion with `sort_ref.c` provenance appears (or inspect `Differs` in **Problems** and click **Mark Intentional**).
- [ ] **5. Live Slide Stepping While Coding:** Press `F5` to start the slide show, click inside the code editor, and press `Alt+Right` / `Alt+Left` to step slides without losing editor focus.
- [ ] **6. Spotlight & Ephemeral Marks:** Press `Ctrl+Shift+L` to enable Spotlight, move the cursor, press `F` to pin, `Esc` to unpin, and `Esc` again to turn Spotlight off. Press `Ctrl+Shift+M`, draw a red circle, and confirm it fades after `2.5 s`.
- [ ] **7. Projector Preset:** Press `Alt+Shift+P` and confirm Light high-contrast classroom sizing activates; press `Alt+Shift+P` again and confirm your previous theme and font sizes return.
- [ ] **8. Empirical Benchmark:** Open **Tools → Benchmark…**, run `main.c` vs. `sort_demo.py`, and confirm **Benchmark Results** renders median/IQR rows and the bar chart with `Correct = Passed`.
- [ ] **9. Classroom Extensions:** Open **Tools → Extensions…**, toggle `C++17 Classroom Language Support`, and confirm `.vsix` files are rejected with a clear message if selected.
- [ ] **10. Clean Exit & Reopen:** Close the window (`Ctrl+Q`) and confirm zero orphan `POWERPNT.EXE` slideshow windows or compiler subprocesses remain running.
