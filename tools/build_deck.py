#!/usr/bin/env python3
"""Rebuild an editable .pptx from a saved deck spec (``*.deckspec.json``).

    python tools/build_deck.py spec.json out.pptx [--check] [--render DIR]

AI Studio always writes the deck spec next to the deck, so a deck can be rebuilt
after the spec is edited by hand. ``--check`` runs the structural QA (OOXML
validity, shapes inside the slide, notes present) and the deck-spec schema check.
``--render DIR`` also exports every slide through desktop PowerPoint (Windows,
PowerPoint installed) and inspects the pictures for blank or clipped slides.
Exit code 0 when the deck was built and nothing failed, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from domain.ai_studio import json_schema_lite  # noqa: E402
from domain.ai_studio.deck_spec import DeckSpec  # noqa: E402
from infrastructure.powerpoint.pptx_builder import build_pptx_from_deck_spec  # noqa: E402
from infrastructure.powerpoint.pptx_qa import inspect_pptx  # noqa: E402

SCHEMA = _ROOT / "resources" / "skills" / "pptx-builder" / "schemas" / "deckspec.schema.json"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("spec", type=Path, help="deck spec JSON (as written by AI Studio)")
    ap.add_argument("out", type=Path, help="where to write the .pptx")
    ap.add_argument("--check", action="store_true", help="run schema and structural QA")
    ap.add_argument("--render", type=Path, default=None, metavar="DIR", help="render slides with PowerPoint into DIR and inspect them")
    args = ap.parse_args(argv)

    raw = json.loads(args.spec.read_text(encoding="utf-8"))
    failed = False
    if args.check:
        problems = json_schema_lite.check(raw, json.loads(SCHEMA.read_text(encoding="utf-8")))
        for p in problems:
            print(f"schema: {p}")
        failed |= bool(problems)
    spec = DeckSpec.from_dict(raw)
    res = build_pptx_from_deck_spec(spec, args.out, deckspec_out=args.out.with_suffix(".deckspec.json"))
    print(f"built {res.pptx_path} ({res.slide_count} slides, {res.chart_count} charts, {res.table_count} tables, {res.picture_count} pictures)")
    if res.missing_images:
        print(f"missing pictures on slides: {', '.join(res.missing_images)}")
        failed = True
    if args.check:
        rep = inspect_pptx(res.pptx_path, spec=spec)
        for i in rep.issues:
            print(f"qa: {i.severity.value} {i.code} {i.message}")
        failed |= not rep.ok
    if args.render is not None:
        from infrastructure.powerpoint.slide_render import RenderUnavailable, inspect_renders, render_with_powerpoint

        try:
            files = render_with_powerpoint(res.pptx_path, args.render)
        except RenderUnavailable as exc:
            print(f"render: not available ({exc})")
            return 1
        found = inspect_renders(files)
        for f in found:
            print(f"render: slide {f['slide']} {f['severity']} {f['code']} {f['message']}")
        print(f"rendered {len(files)} slides into {args.render}")
        failed |= any(f["severity"] == "error" for f in found)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
