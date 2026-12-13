# Hard-press fixes for v1.1.3

Two bug hunters pressed hard on ReplSlide v1.1.1:

* **Hunter A** (DeepSeek, branch `hardpress/v1.1.3`): findings HP-001 to HP-022.
* **Hunter B** (branch `hardpress/v1.1.3-b`): findings HPB-001 to HPB-021.

Every finding was reproduced on this branch before it was touched. Each fix has a normal
regression test (no xfail) in `tests/unit/test_hardpress_v113.py` (**U**) or
`tests/ui/test_hardpress_v113_ui.py` (**UI**), unless the row says otherwise.

**Totals: 45 finding IDs. Fixed 35 (2 checked in real PowerPoint, 3 still need a live check on real screens), duplicates 7, not a bug 3, deferred 0.**

| Verdict | Count |
|---|---|
| Fixed | 30 |
| Fixed and checked in real PowerPoint | 2 |
| Fixed, needs a live check (real screens) | 3 |
| Duplicate (fixed under the other ID) | 7 |
| Not a bug | 3 |
| Deferred | 0 |

| ID(s) | What a teacher would notice | Verdict | Regression test |
|---|---|---|---|
| HP-001 | A project file made by a newer ReplSlide opened without any checks, so a damaged one could load wrong data. | Fixed | U `test_hp001_newer_schema_manifest_with_bad_fields_is_refused`, `test_hp001_newer_schema_manifest_with_new_keys_still_opens` |
| HP-002a | With two monitors that have the same name, the presenter window never opened. | Fixed, needs live check (two identical-name monitors, e.g. Spacedesk) | U `test_hp002a_presenter_screen_found_when_both_monitors_share_a_name` |
| HP-002b | With two monitors that have the same name, the Stage opened on the laptop instead of the projector. | Fixed, needs live check (same as above) | UI `test_hp002b_stage_goes_to_the_projector_when_names_are_shared` |
| HP-003 | (Stage preference set to "primary".) | Not a bug: the hunter withdrew it; the code already prefers the external screen. | none needed |
| HP-004 | A badly shaped chatbot reply showed a Python `TypeError` instead of a plain message. | Fixed | U `test_hp004_non_list_field_is_reported_not_raised`, `test_hp004_end_to_end_from_pasted_text_never_raises` |
| HP-004f | Wrongly typed but empty reply fields disappeared without any warning. | Fixed | U `test_hp004_poll_options_must_be_a_list`, `test_hp004_non_list_field_is_reported_not_raised` |
| HP-005 | Two tests timed things with a stopwatch and failed when the computer was busy (not a problem in the app). | Fixed (tests now wait for the result / take the best of three) | `tests/ui/test_every_command_answers.py::test_projector_preset_switches_quickly_and_still_resizes`, `tests/ui/test_pace_along_ui.py::test_pace_along_types_interrupts_and_undoes` |
| HP-006 | "$5 and $6" in shared notes was shown to the class as a maths equation. | Fixed | U `test_hp006_prices_are_not_equations`, `test_hp006_real_equations_still_found` |
| HP-007 | After a crash the message said "your work was saved" even when nothing had been saved. | Fixed | U `test_hp007_crash_recovery_note_matches_what_happened`; UI `test_hp007_crash_dialog_flushes_unsaved_work_before_promising_it` |
| HP-008 | If OneDrive or another program locked the settings file, a changed setting was silently lost and a crash box appeared. | Fixed | U `test_hp008_read_only_settings_file_rolls_back_and_reports`, `test_hp008_locked_settings_file_rolls_back` |
| HP-009 | A student could send unlimited broken requests to the class share page without being slowed down. | Fixed | U `test_hp009_malformed_requests_use_up_the_budget`, `test_hp009_bad_request_answers_in_json` |
| HP-010 | An AI Studio chart with a missing or infinite number made a deck PowerPoint refused to open. | Fixed, checked in real PowerPoint 2026-12-13 | U `test_hp010_non_finite_chart_values_are_written_as_zero` |
| HP-011 | A hidden control character in a title or bullet made a deck PowerPoint refused to open. | Fixed, checked in real PowerPoint 2026-12-13 | U `test_hp011_hpb012_control_characters_never_reach_the_deck` |
| HP-012 | PageDown seemed to work only inside the Stage. | Not a bug: PageDown already advances the show from the code editor; the repro looked for a widget that doesn't exist. Locked in with a test. | UI `test_hp012_pagedown_from_the_code_editor_advances_a_running_show` |
| HP-013 | Coloured program output sometimes showed junk like `31m` when a colour code was split across two reads. | Fixed | U `test_hp013_sequence_split_at_any_byte_is_still_removed`, `test_hp013_run_pane_gets_clean_text_when_a_sequence_spans_two_reads` |
| HP-014 | Very long shared notes, code or equation lists were cut off with no message. | Fixed (the class now sees a short "shortened" note) | U `test_hp014_long_notes_say_they_were_shortened`, `test_hp014_long_code_says_it_was_shortened`, `test_hp014_equation_list_says_how_many_were_left_out` |
| HP-015 | With the pen or Spotlight on, the first Esc on the projector turns the pen off instead of closing the projector. | Not a bug: this is the documented Esc order (close the smallest thing first, like PowerPoint's pen); the hunter wrote a test but never reported it. | none needed |
| HP-016 | Find in Project said "500 matches found" when there were more. | Fixed (it now says the list stopped early) | U `test_hp016_hit_cap_is_recorded_on_the_results`; UI `test_hp016_find_dialog_says_when_results_are_cut_off` |
| HP-017 | Narration containing `-->` broke the exported caption files. | Fixed | U `test_hp017_captions_keep_one_timing_line_per_cue`, `test_hp017_srt_parsers_read_back_every_cue` |
| HP-018 | A deck theme with a font size like "big" showed a Python error. | Fixed (falls back to the normal size) | U `test_hp018_bad_font_size_falls_back_and_never_shows_a_python_error`, `test_hp018_fractional_font_size_is_rounded_not_truncated` |
| HP-019 | A project ZIP with a hidden character in a file name was checked under the wrong name. | Fixed | U `test_hp019_member_name_with_a_nul_is_refused` |
| HP-020 | Restoring a damaged checkpoint showed a codec error and the crash box. | Fixed (plain message; other checkpoints untouched) | U `test_hp020_damaged_checkpoint_is_refused_in_plain_words`, `test_hp020_infinite_line_count_in_index_skips_only_that_entry` |
| HP-021 | When OneDrive or antivirus held a file open, saving froze the whole window for 1.6 seconds or more. | Fixed (it now gives up within about 0.15 s and says "try again in a moment") | UI `test_hp021_locked_file_save_fails_fast_and_plainly` |
| HP-022 | Renaming the open project folder made saves go into a new, empty copy of the old folder while showing success. | Duplicate of HPB-006 (same fix) | UI `test_hp022_save_after_folder_rename_says_so_and_keeps_the_edit` |
| HPB-001 | A damaged lock file with a huge number in it stopped the project from opening. | Fixed | U `test_hpb001_huge_pid_in_lock_file_is_treated_as_stale` |
| HPB-002 | A read-only project file made opening fail and left the project half-open and locked. | Fixed (opens read-only with a reason) | UI `test_hpb002_read_only_project_file_opens_read_only_with_a_reason` |
| HPB-003 | After the computer clock jumped back, crash recovery could offer an older copy of your work. | Fixed | U `test_hpb003_journal_rebuild_prefers_newer_snapshot_across_clock_jump` |
| HPB-004 | A read-only settings file made toggling the theme show the crash box. | Duplicate of HP-008 | UI `test_hpb004_read_only_settings_theme_toggle_shows_message_not_crash` |
| HPB-005 | Find in Project stopped at 2,000 files and said "0 matches found". | Duplicate of HP-016 | U `test_hpb005_file_cap_is_recorded_on_the_results` |
| HPB-006 | If the project folder vanished while open, saving built an empty ghost folder. | Fixed (plain message, nothing recreated) | UI `test_hpb006_save_after_project_folder_moved_fails_plainly_and_makes_no_ghost` |
| HPB-007 | Showing the focus tip and then the projector made the app crash on exit. | Fixed | UI `test_hpb007_focus_tip_then_projector_then_quit_exits_cleanly`, `test_hpb007_focus_tip_shows_on_the_stage_window` |
| HPB-008 | A single very long line of program output vanished completely. | Fixed (kept, shortened with "…") | U `test_hpb008_ring_buffer_keeps_the_newest_line_within_the_limit` |
| HPB-009 | Some colour codes left invisible junk characters in program output. | Fixed | U `test_hpb009_strip_ansi_leaves_no_escape_bytes` |
| HPB-010 | "Repair copied JSON" changed text that was already correct. | Fixed | U `test_hpb010_repair_copied_json_leaves_valid_json_alone` |
| HPB-011 | A slightly wrong AI Studio deck file crashed instead of loading with defaults. | Fixed | U `test_hpb011_deck_spec_from_dict_tolerates_malformed_fields` |
| HPB-012 | Hidden control characters made a corrupt PowerPoint file. | Duplicate of HP-011 | U `test_hp011_hpb012_control_characters_never_reach_the_deck` |
| HPB-013 | Importing a project ZIP with `Main.py` and `main.py` silently overwrote one with the other. | Fixed (import refused with a plain reason) | U `test_hpb013_import_refuses_names_that_differ_only_in_case`, `test_hpb013_folder_entries_and_distinct_names_still_import` |
| HPB-014 | A file name with a colon could write to a hidden Windows side-stream. | Fixed | U `test_hpb014_resolve_inside_refuses_alternate_data_streams` |
| HPB-015 | A damaged checkpoint crashed on restore. | Duplicate of HP-020 | U `test_hp020_damaged_checkpoint_is_refused_in_plain_words` |
| HPB-016 | Safe mode (`--safe`) still loaded your own extensions. | Fixed | U `test_hpb016_safe_mode_disables_user_extensions` |
| HPB-017 | Opening a file with one enormous line froze the editor for several seconds. | Fixed (that line is left uncoloured) | UI `test_hpb017_very_long_line_is_left_plain_and_later_lines_are_coloured` |
| HPB-018 | C or C++ files with emoji or accents in the name would not build. | Fixed | U `test_hpb018_build_output_name_is_ascii_and_unique`, `test_hpb018_unicode_named_c_file_compiles` |
| HPB-019 | With an unnamed or same-named projector, the presenter window never opened. | Duplicate of HP-002a | U `test_hpb019_presenter_screen_found_when_projector_has_no_name` |
| HPB-020 | The Stage landed on the laptop when the projector shared its name. | Duplicate of HP-002b | UI `test_hp002b_stage_goes_to_the_projector_when_names_are_shared` |
| HPB-021 | On a laptop at 150% with a projector at 100%, overlays (pen, Spotlight) were the wrong size or on the wrong screen. | Fixed, needs live check (real mixed-scaling screens) | UI `test_hpb021_qt_path_picks_the_screen_holding_the_physical_rect`, `test_hpb021_win32_path_maps_the_100_percent_projector_at_full_size` |

## Needs a live check

These were fixed from what the code shows and tested with simulated screens, but were
**not** observed on real hardware (on 2026-12-13 only the laptop screen was connected):

* **HP-002a, HP-002b (and HPB-019, HPB-020)** - two monitors that report the same name (for
  example two Spacedesk displays): the presenter window and the Stage should each go to the
  right screen.
* **HPB-021** - laptop at 150% scaling with a projector at 100%: the pen and Spotlight overlays
  should cover exactly the projected slide.

## Checked in real PowerPoint (2026-12-13, after the merge)

PowerPoint 16 (installed in Office16) was started just for this check. Each deck was opened read-only, inspected, then closed:

| Deck | v1.1.1 code (before) | Fixed code (after) |
|---|---|---|
| Normal deck (control) | opens | opens |
| HP-010: chart with a blank (NaN) value | **PowerPoint refuses to open it** | opens; chart shows 0 and 2.5 |
| HP-010: chart with an infinite value | **PowerPoint refuses to open it** | opens; chart shows 0 and 2.5 |
| HP-011: title, bullet and notes with hidden control characters | **PowerPoint refuses to open it** | opens; title reads "BinarySearch end" |

So HP-010 and HP-011 (and HPB-012) are confirmed fixed in real PowerPoint.

## Added by Hunter A after this work started

These were not in Hunter A's report when this branch began and were picked up later:

* **HP-021** - a locked file froze the window during save. Fixed.
* **HP-022** - renaming the open project folder. Already fixed by HPB-006; test added.
* **HP-005 addendum** - a second stopwatch test (`test_pace_along_types_interrupts_and_undoes`). Fixed with HP-005.
* **HP-015** - a repro test only (no report entry). Not a bug, see the table.
