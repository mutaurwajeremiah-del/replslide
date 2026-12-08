"""P2-13: Student Lesson Packager — plan (preview), private-notes default, end-of-class bundle."""
from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from application.lesson_packager import (
    PackageOptions,
    SlideInfo,
    default_zip_name,
    plan_package,
    toolchain_readme,
    write_package,
)


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "src" / "main.c").write_text("int main(void){return 1;}\n", encoding="utf-8")
    (root / "src" / "sort.py").write_text("print(1)\n", encoding="utf-8")
    return root


def _opts(root: Path, tmp_path: Path, **kw) -> PackageOptions:
    img = tmp_path / "s2.png"
    img.write_bytes(b"\x89PNG fake")
    ref = tmp_path / "ref.c"
    ref.write_text("int main(void){return 0;}\n", encoding="utf-8")
    base = dict(
        lesson_name="Week 3: Sorting",
        slides=(SlideInfo(1, "Intro", ("why sort",)), SlideInfo(2, "Bubble", (), str(img)), SlideInfo(3, "Quick")),
        starter_files=("src/main.c", "src/sort.py"),
        reference_files=(ref,),
        languages=frozenset({"c", "python"}),
        notes_markdown="SECRET: exam question 4",
        instructions="Fill in the TODOs.",
    )
    base.update(kw)
    return PackageOptions(**base)


def test_lesson_pack_contents_and_private_notes_excluded_by_default(project: Path, tmp_path: Path) -> None:
    plan = plan_package(project, _opts(project, tmp_path, chosen_slides={1, 2}))
    names = plan.names()
    assert names[0] == "README.md"
    assert {"slides/outline.md", "slides/slide_02.png", "starter/main.c", "starter/sort.py",
            "reference/ref.c", "TOOLCHAIN.md"} <= set(names)
    assert not any(n.startswith("notes/") for n in names)
    outline = next(e for e in plan.entries if e.arcname == "slides/outline.md").content.decode()
    assert "Intro" in outline and "Bubble" in outline and "Quick" not in outline
    readme = plan.entries[0].content.decode()
    assert "Fill in the TODOs." in readme and "`starter/main.c`" in readme
    assert plan.total_size > 0


def test_notes_only_when_asked_and_missing_files_warn(project: Path, tmp_path: Path) -> None:
    plan = plan_package(project, _opts(project, tmp_path, include_private_notes=True,
                                       starter_files=("src/main.c", "src/gone.c"), include_deck=True))
    assert "notes/notes.md" in plan.names()
    assert any("gone.c" in w for w in plan.warnings) and any("deck" in w for w in plan.warnings)


def test_end_of_class_bundle_and_zip(project: Path, tmp_path: Path) -> None:
    (project / "src" / "main.c").write_text("int main(void){return 0;}\n", encoding="utf-8")
    opts = _opts(
        project, tmp_path, end_of_class=True,
        starting_checkpoint=("src/main.c", "int main(void){return 1;}\n"),
        notes_html="<html><body>notes</body></html>",
        board_pngs={"whiteboard.png": b"\x89PNG board"},
        benchmark_csv="impl,median\nmain.c,1\n",
    )
    plan = plan_package(project, opts)
    names = plan.names()
    for expected in ("final/main.c", "final/main.c.diff", "notes/notes.html", "whiteboard/whiteboard.png", "benchmark/results.csv"):
        assert expected in names, names
    assert "notes/notes.md" not in names  # private markdown still excluded
    diff = next(e for e in plan.entries if e.arcname == "final/main.c.diff").content.decode()
    assert "-int main(void){return 1;}" in diff and "+int main(void){return 0;}" in diff

    dest = tmp_path / "out" / default_zip_name(opts)
    assert dest.name == "Week 3_ Sorting_end_of_class.zip"
    write_package(plan, dest, top_folder="Week3")
    with zipfile.ZipFile(dest) as zf:
        got = set(zf.namelist())
    assert {f"Week3/{n}" for n in names} == got
    assert not list(dest.parent.glob(".*.zip"))  # temp file cleaned up


def test_duplicate_names_get_suffixes(project: Path, tmp_path: Path) -> None:
    (project / "lib").mkdir()
    (project / "lib" / "main.c").write_text("x\n", encoding="utf-8")
    plan = plan_package(project, _opts(project, tmp_path, starter_files=("src/main.c", "lib/main.c")))
    assert {"starter/main.c", "starter/main_2.c"} <= set(plan.names())


def test_toolchain_readme() -> None:
    assert "C17" in toolchain_readme(frozenset({"c"})) and "Python 3.10" in toolchain_readme(frozenset({"python"}))
    assert "No compiler" in toolchain_readme(frozenset())
