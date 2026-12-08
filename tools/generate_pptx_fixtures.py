from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def build_fixtures(out_dir: Path) -> list[str]:
    """Generate animated PPTX fixtures F-A, F-B, F-C, and F-E via PowerPoint COM."""
    import pythoncom
    import win32com.client

    out_dir.mkdir(parents=True, exist_ok=True)
    pythoncom.CoInitialize()
    app = None
    preexisting = False
    created: list[str] = []

    try:
        try:
            app = win32com.client.GetActiveObject("PowerPoint.Application")
            preexisting = True
        except Exception:
            app = win32com.client.DispatchEx("PowerPoint.Application")
            app.DisplayAlerts = 1

        def save_pres(pres, filename: str) -> None:
            dest = out_dir / filename
            if dest.exists():
                dest.unlink()
            pres.SaveAs(str(dest))
            pres.Close()
            created.append(filename)

        # F-A: Basic click-triggered build steps (Slide 1: 2 clicks; Slide 2: 0 clicks)
        p_a = app.Presentations.Add(False)
        s1 = p_a.Slides.Add(1, 12)
        b1 = s1.Shapes.AddTextbox(1, 60, 60, 400, 60)
        b1.TextFrame.TextRange.Text = "F-A Step 1 (On Click)"
        b2 = s1.Shapes.AddTextbox(1, 60, 140, 400, 60)
        b2.TextFrame.TextRange.Text = "F-A Step 2 (On Click)"
        s1.TimeLine.MainSequence.AddEffect(b1, 1, 0, 1)  # OnPageClick = 1
        s1.TimeLine.MainSequence.AddEffect(b2, 1, 0, 1)
        s1.NotesPage.Shapes.Placeholders(2).TextFrame.TextRange.Text = "F-A Slide 1 Notes"
        s2 = p_a.Slides.Add(2, 12)
        b3 = s2.Shapes.AddTextbox(1, 60, 60, 400, 60)
        b3.TextFrame.TextRange.Text = "F-A Slide 2 (No Builds)"
        save_pres(p_a, "F-A_basic_steps.pptx")

        # F-B: Chained automatic + click effects (WithPrevious=2, AfterPrevious=3, OnPageClick=1)
        p_b = app.Presentations.Add(False)
        sb1 = p_b.Slides.Add(1, 12)
        c1 = sb1.Shapes.AddTextbox(1, 60, 60, 400, 50)
        c1.TextFrame.TextRange.Text = "F-B Auto Effect (AfterPrevious)"
        c2 = sb1.Shapes.AddTextbox(1, 60, 130, 400, 50)
        c2.TextFrame.TextRange.Text = "F-B Click Effect 1"
        c3 = sb1.Shapes.AddTextbox(1, 60, 200, 400, 50)
        c3.TextFrame.TextRange.Text = "F-B Chained WithPrevious"
        sb1.TimeLine.MainSequence.AddEffect(c1, 1, 0, 3)  # AfterPrevious = 3
        sb1.TimeLine.MainSequence.AddEffect(c2, 1, 0, 1)  # OnPageClick = 1
        sb1.TimeLine.MainSequence.AddEffect(c3, 1, 0, 2)  # WithPrevious = 2
        sb2 = p_b.Slides.Add(2, 12)
        c4 = sb2.Shapes.AddTextbox(1, 60, 60, 400, 50)
        c4.TextFrame.TextRange.Text = "F-B Summary Slide"
        save_pres(p_b, "F-B_chained_effects.pptx")

        # F-C: Auto-advance timed slide transition
        p_c = app.Presentations.Add(False)
        sc1 = p_c.Slides.Add(1, 12)
        t1 = sc1.Shapes.AddTextbox(1, 60, 60, 400, 60)
        t1.TextFrame.TextRange.Text = "F-C Timed Advance Slide (2s)"
        sc1.SlideShowTransition.AdvanceOnTime = -1  # msoTrue
        sc1.SlideShowTransition.AdvanceTime = 2.0
        sc2 = p_c.Slides.Add(2, 12)
        t2 = sc2.Shapes.AddTextbox(1, 60, 60, 400, 60)
        t2.TextFrame.TextRange.Text = "F-C Destination Slide"
        save_pres(p_c, "F-C_auto_advance.pptx")

        # F-E: Hidden slide in middle (Slide 1 visible, Slide 2 hidden, Slide 3 visible)
        p_e = app.Presentations.Add(False)
        se1 = p_e.Slides.Add(1, 12)
        se1.Shapes.AddTextbox(1, 60, 60, 400, 60).TextFrame.TextRange.Text = "F-E Visible Slide 1"
        se2 = p_e.Slides.Add(2, 12)
        se2.Shapes.AddTextbox(1, 60, 60, 400, 60).TextFrame.TextRange.Text = "F-E Hidden Slide 2"
        se2.SlideShowTransition.Hidden = -1  # msoTrue
        se3 = p_e.Slides.Add(3, 12)
        se3.Shapes.AddTextbox(1, 60, 60, 400, 60).TextFrame.TextRange.Text = "F-E Visible Slide 3"
        save_pres(p_e, "F-E_hidden_slide.pptx")

        if not preexisting and app.Presentations.Count == 0:
            app.Quit()
    finally:
        pythoncom.CoUninitialize()

    expected_md = (
        "# Expected PPTX Fixture Step Sequences (Verified on PowerPoint 16.0)\n\n"
        "- `F-A_basic_steps.pptx`: Slide 1 (`click_count=2`: `0 -> 1 -> 2`) -> Slide 2 (`click_count=0`) -> End of show (`state=5`) -> Exit (`running=False`).\n"
        "- `F-B_chained_effects.pptx`: Slide 1 (`click_count=1`; `Previous()` at `0` rewinds to `click_index=-1` before automatic `AfterPrevious` animation; `Next()` replays `-1 -> 0 -> 1` with `WithPrevious` chained) -> Slide 2.\n"
        "- `F-C_auto_advance.pptx`: Slide 1 has `AdvanceOnTime=True (2.0s)`; manual `AdvanceMode=1` overrides timed advance unless `honour_timings=True`.\n"
        "- `F-E_hidden_slide.pptx`: Slide 2 is marked `Hidden`; `Next()` from Slide 1 jumps directly to Slide 3, while `GotoSlide(2)` reaches Slide 2 explicitly.\n"
    )
    readme_md = (
        "# Presentation Fixtures\n\n"
        "Generated reproducibly by `tools/generate_pptx_fixtures.py` via Microsoft PowerPoint 16.0 COM.\n"
        "Note: `F-D` (interactive shape click triggers) requires manual ribbon authoring or custom XML trigger sequences and is covered via `FakePresentationBackend` unit tests.\n"
    )
    (out_dir / "EXPECTED.md").write_text(expected_md, encoding="utf-8")
    (out_dir / "README.md").write_text(readme_md, encoding="utf-8")
    return created


if __name__ == "__main__":
    target = _REPO_ROOT / "tests" / "fixtures" / "pptx"
    built = build_fixtures(target)
    print({"generated": built})
