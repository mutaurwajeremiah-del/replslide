# Expected PPTX Fixture Step Sequences (Verified on PowerPoint 16.0)

- `F-A_basic_steps.pptx`: Slide 1 (`click_count=2`: `0 -> 1 -> 2`) -> Slide 2 (`click_count=0`) -> End of show (`state=5`) -> Exit (`running=False`).
- `F-B_chained_effects.pptx`: Slide 1 (`click_count=1`; `Previous()` at `0` rewinds to `click_index=-1` before automatic `AfterPrevious` animation; `Next()` replays `-1 -> 0 -> 1` with `WithPrevious` chained) -> Slide 2.
- `F-C_auto_advance.pptx`: Slide 1 has `AdvanceOnTime=True (2.0s)`; manual `AdvanceMode=1` overrides timed advance unless `honour_timings=True`.
- `F-E_hidden_slide.pptx`: Slide 2 is marked `Hidden`; `Next()` from Slide 1 jumps directly to Slide 3, while `GotoSlide(2)` reaches Slide 2 explicitly.
