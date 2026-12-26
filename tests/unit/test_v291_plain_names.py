"""v2.9.1 stage 7.3: commands, buttons and menus in plain words, with the old names still found."""
from __future__ import annotations

import re

import pytest

from application import ribbon_map as rm
from contracts.commands import COMMAND_BY_ID, COMMAND_TABLE, FORMER_NAMES

#: Names of things keep their capitals.
NAMES = {"AI", "Studio", "LaTeX", "Tab", "ReplSlide", "Clip", "PowerPoint", "Math", "Ink", "Execution", "Lens", "Python", "Recycle", "Bin", "Code", "Notes", "Whiteboard", "Image", "Slide", "Show", "Benchmark"}
JARGON = ("Stage", "Preflight", "Empirical", "Toolchain", "Zone", "Pace-Along", "Interpreter", "Language Server",
          "Revoke", "%", "Workbench")


def _capitals(text: str) -> list[str]:
    words = re.findall(r"[A-Za-z][A-Za-z-]*", text)
    return [w for w in words[1:] if w[0].isupper() and w not in NAMES]


def test_the_drawn_names() -> None:
    drawn = {"file.new_project": "New project", "file.open_project": "Open project", "file.save_all": "Save all",
             "run.run": "Run program", "present.start": "Present lesson", "view.command_palette": "Search everything",
             "file.export_project": "Export project", "annot.spotlight_toggle": "Spotlight"}
    assert {cid: COMMAND_BY_ID[cid].label.rstrip("…") for cid in drawn} == drawn


@pytest.mark.parametrize("spec", COMMAND_TABLE, ids=lambda s: s.id)
def test_each_name_is_plain(spec) -> None:
    label = spec.label.split(": ", 1)[-1]
    assert not _capitals(label), spec.label
    assert not [w for w in JARGON if w.casefold() in spec.label.casefold()], spec.label


def test_names_are_not_shared() -> None:
    labels = [c.label for c in COMMAND_TABLE]
    assert len(labels) == len(set(labels))


def test_old_names_are_kept_for_searching() -> None:
    assert set(FORMER_NAMES) <= set(COMMAND_BY_ID)
    assert FORMER_NAMES["view.command_palette"] == "Command Palette" and "Preflight" in FORMER_NAMES["tools.preflight"]
    assert all(FORMER_NAMES[cid].casefold() != COMMAND_BY_ID[cid].label.rstrip("…").casefold() for cid in FORMER_NAMES)


def test_menus_and_toolbar_use_the_same_plain_words() -> None:
    def walk(items):
        for it in items:
            yield it
            yield from walk(it.children)

    said = [it.label for menu in (rm.FILE_MENU, rm.RUN_MENU, rm.HELP_MENU) for it in walk(menu) if it.label]
    said += [it.label for tab in rm.TABS for g in tab.groups for it in walk(g.items) if it.label]
    assert not {t for t in said if _capitals(t) or any(w.casefold() in t.casefold() for w in JARGON)}

