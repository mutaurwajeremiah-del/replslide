#!/usr/bin/env python3
"""Build the five skills-phase samples offline (no API key, no network).

    python tools/build_skill_samples.py [OUT_DIR] [--render]

OUT_DIR defaults to docs/ai-studio/samples. Each sample gets its own folder with
what AI Studio wrote and a SAMPLE.md naming the request, the skills that ran and
why, and every check result. ``--render`` also renders the decks through desktop
PowerPoint and inspects the pictures (Windows with PowerPoint only).
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from application.ai_studio.service import AIStudioService  # noqa: E402
from application.ai_studio.skills import SkillLibrary  # noqa: E402
from domain.ai_studio.models import LearnerBand, StudioRequest, StudioSettings  # noqa: E402

SAMPLES = [
    (
        "1-academic-lecture-deck",
        "Prepare a 50-minute academic lecture on eigenvalues for second-year students as an editable PPTX with a poll",
        dict(presentation_style="academic_lecture", learner_band=LearnerBand.INTERMEDIATE),
    ),
    (
        "2-technical-presentation",
        "Make a technical presentation PPTX on binary search: invariants, off-by-one bugs and complexity",
        dict(presentation_style="technical", technical_depth="deep", tone="formal"),
    ),
    (
        "3-cs-lesson-plan",
        "Write a 20-minute lesson plan on binary search with a quiz",
        dict(duration_min=20),
    ),
    (
        "4-concept-explanation",
        "Explain recursion with worked examples and intuition",
        dict(),
    ),
    (
        "5-interactive-lesson-blueprint",
        "Prepare a 40-minute interactive lesson on binary search with live coding in Python and a poll",
        dict(interactivity_level="high"),
    ),
]

# what the samples keep (everything else AI Studio writes is reproducible by running this tool)
KEEP_SUFFIXES = {".pptx", ".json", ".md", ".py", ".cpp"}


def build_one(out: Path, name: str, prompt: str, overrides: dict, render: bool) -> list[str]:
    folder = out / name
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    svc = AIStudioService(skills=SkillLibrary(user_dir=None))
    svc.bind_project(folder)
    req = StudioRequest(prompt=prompt, settings=StudioSettings(**overrides))
    svc.create_plan(req)
    svc.gather_research(req)
    svc.build_artifacts(folder)
    render_note = "not run (pass --render on a machine with PowerPoint)" if svc.state.built_files.get("pptx") else "no deck in this sample"
    if render and svc.state.built_files.get("pptx"):
        rep = svc.render_and_inspect()
        render_note = f"{rep['status']}: {len(rep.get('files', []))} slides, {len(rep.get('findings', []))} findings"
        if rep.get("message"):
            render_note += f" ({rep['message']})"
    sel = svc.skill_selection(req)
    lines = [
        f"# Sample: {name}",
        "",
        f"**Request:** {prompt}",
        "",
        f"**Settings changed from the defaults:** {', '.join(f'{k}={getattr(v, 'value', v)}' for k, v in overrides.items()) or 'none'}",
        "",
        f"**Plan:** {svc.state.plan.intent.value.replace('_', ' ')}; modules {', '.join(svc.state.plan.selected_modules)}; "
        f"{svc.state.plan.estimated_duration_min} min",
        "",
        "## Skills that ran, in pipeline order",
        "",
    ]
    lines += [f"{i}. {ln}" for i, ln in enumerate(sel.summary_lines(), start=1)]
    if sel.skipped:
        lines += ["", "Skipped: " + "; ".join(f"{sid} ({why})" for sid, why in sel.skipped)]
    lines += ["", "## Files", ""]
    for kind, path in sorted(svc.state.built_files.items()):
        p = Path(path)
        if p.is_file() and p.suffix in KEEP_SUFFIXES:
            lines.append(f"- `{p.relative_to(folder).as_posix()}` ({kind})")
    lines += ["", "## Checks", ""]
    issues = svc.state.validation.issues if svc.state.validation else []
    if not issues:
        lines.append("No issues.")
    for i in issues:
        lines.append(f"- **{i.severity.value}** `{i.code}`: {i.message}")
    lines += ["", f"Rendered-slide inspection: {render_note}", "",
              "Built offline with the scaffold (no AI provider), so the wording is the built-in teaching text;"
              " with a provider the same skills shape the drafted content.", ""]
    (folder / "SAMPLE.md").write_text("\n".join(lines), encoding="utf-8")
    # keep the sample lean: drop the app's working state, caches and build leftovers
    shutil.rmtree(folder / ".pw", ignore_errors=True)
    for p in sorted(folder.rglob("*"), reverse=True):
        if p.is_file() and p.suffix not in KEEP_SUFFIXES:
            p.unlink()
        elif p.is_dir() and not any(p.iterdir()):
            p.rmdir()
    return [f"{name}: {len(issues)} issues, {len(sel.ids())} skills"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", type=Path, default=_ROOT / "docs" / "ai-studio" / "samples")
    ap.add_argument("--render", action="store_true")
    args = ap.parse_args(argv)
    for name, prompt, overrides in SAMPLES:
        for line in build_one(args.out, name, prompt, overrides, args.render):
            print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
