"""v2.9.0 part 5: the student's and the teacher's phone page, laid out by a real browser.

Skipped where Playwright or its Chromium is not installed: neither is needed to run ReplSlide.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from application.classroom_page import render_page  # noqa: E402
from application.presenter_remote_page import REMOTE_PAGE  # noqa: E402
from application.student_work_page import STUDENT_WORK_JS  # noqa: E402

TITLE = "Sorting Showdown — O(n²) vs O(n log n), and a good deal more than a phone has room for"
CODE = "int main(void) {\n        printf(\"%d and %s and a very long line that no phone can show in one go\", total, name);\n}\n"
UPRIGHT, SIDEWAYS, SMALL = (390, 844), (844, 390), (667, 375)
SLIDE = "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='1280' height='720'><rect width='1280' height='720' fill='white'/></svg>"


def _chromium() -> str | None:
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    found = sorted(base.glob("chromium_headless_shell-*/*/chrome-headless-shell.exe"))
    return str(found[-1]) if found else None


@pytest.fixture(scope="module")
def browser():
    exe = _chromium()
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(executable_path=exe, headless=True)
        except sync_api.Error:
            pytest.skip("no Chromium for Playwright on this computer")
        yield b
        b.close()


@pytest.fixture
def phone(browser):
    pages = []

    def open_(html: str, size: tuple[int, int]):
        ctx = browser.new_context(viewport={"width": size[0], "height": size[1]}, is_mobile=True, has_touch=True)
        pages.append(ctx)
        page = ctx.new_page()
        page.route("**/*", lambda r: r.fulfill(body=html, content_type="text/html"))  # nothing leaves the computer
        page.goto("http://phone.test/")
        return page

    yield open_
    for ctx in pages:
        ctx.close()


def _student(phone, size, *, second: str = "", extra: dict | None = None):
    page = phone(render_page(STUDENT_WORK_JS), size)
    page.evaluate(
        """([slide, title, code, second, extra]) => {
            document.getElementById('login').style.display = 'none';
            document.getElementById('app').style.display = 'block';
            frames.slide.url = slide;
            render({version: 1, deck: 'Sorting', slide_index: 12, slide_count: 34, slide_title: title, view: 'slides',
                    second: second, code: code, file: 'src/main.c', language: 'c', code_line: 2, notes: 'n', extra: extra});
            if (second) setMode('second', true);
            hideInvite();
        }""",
        [SLIDE, TITLE, CODE, second, extra or {}],
    )
    page.wait_for_timeout(150)
    return page


def _slide_length(page) -> float:
    """The long side of the slide as drawn inside its picture (which keeps 16:9)."""
    return page.evaluate("(() => { const i = document.querySelector('#p-main img'); return Math.min(i.offsetWidth, i.offsetHeight * 16 / 9); })()")


def _box(page, sel: str) -> dict:
    box = page.locator(sel).first.bounding_box()
    assert box, sel
    return box


def _apart(a: dict, b: dict) -> bool:
    return (a["x"] + a["width"] <= b["x"] + 0.5 or b["x"] + b["width"] <= a["x"] + 0.5
            or a["y"] + a["height"] <= b["y"] + 0.5 or b["y"] + b["height"] <= a["y"] + 0.5)


@pytest.mark.parametrize("size", (UPRIGHT, SIDEWAYS, SMALL))
@pytest.mark.parametrize("extra", ({}, {"submit": {"open": True}}))
def test_the_title_the_buttons_and_the_slide_never_overlap(phone, size, extra) -> None:
    page = _student(phone, size, extra=extra)
    chip, tools, slide = _box(page, "#chip"), _box(page, "#tools"), _box(page, "#p-main img")
    assert _apart(chip, tools) and _apart(chip, slide) and _apart(tools, slide)
    for b in (chip, tools):
        assert b["x"] >= 0 and b["y"] >= 0 and b["x"] + b["width"] <= size[0] and b["y"] + b["height"] <= size[1]
    assert "12 / 34" in page.locator("#chip").inner_text().replace("\u00a0", " ")


def test_the_slide_is_as_big_as_the_phone_allows(phone) -> None:
    assert _slide_length(_student(phone, UPRIGHT)) == 390
    assert _slide_length(_student(phone, SIDEWAYS)) >= 693, "sideways the whole height is the slide's"


@pytest.mark.parametrize("already_full", (False, True))  # joining goes full screen where the phone allows
def test_an_upright_phone_can_turn_the_slide_itself(phone, already_full) -> None:
    """An iPhone page cannot turn the screen: the big button turns the slide instead."""
    page = _student(phone, UPRIGHT)
    page.evaluate("Element.prototype.requestFullscreen = undefined")
    if already_full:
        page.evaluate("Object.defineProperty(document, 'fullscreenElement', {get: () => document.documentElement})")
    page.click("#fsBtn")
    page.wait_for_timeout(500)
    assert _slide_length(page) >= 680, "nearly twice as long"
    assert _apart(_box(page, "#p-main img"), _box(page, "#tools"))
    page.click("#fsBtn")
    page.wait_for_timeout(500)
    assert _slide_length(page) == 390


def test_the_slide_beside_the_code_is_never_turned(phone) -> None:
    page = _student(phone, UPRIGHT, second="code")
    page.evaluate("setMode('split', true)")
    before = _box(page, "#p-main img")
    page.click("#fsBtn")
    page.wait_for_timeout(500)
    assert _box(page, "#p-main img") == before
    page.evaluate("setMode('main', true)")
    assert _slide_length(page) == 390, "nor afterwards, by surprise"


@pytest.mark.parametrize("size", (UPRIGHT, SIDEWAYS))
def test_long_code_lines_wrap_on_the_phone(phone, size) -> None:
    page = _student(phone, size, second="code")
    wide, seen = page.evaluate("(() => { const c = document.querySelector('.code'); return [c.scrollWidth, c.clientWidth]; })()")
    assert wide <= seen
    first, long = (page.locator(".ln").nth(i).bounding_box() for i in (0, 1))
    if size == UPRIGHT:
        assert long["height"] > first["height"] * 1.8
    assert _apart(_box(page, ".code .file"), _box(page, "#tools"))


def test_the_teacher_sees_the_whole_slide_and_the_counter_on_one_line(phone) -> None:
    page = phone(REMOTE_PAGE, UPRIGHT)
    page.evaluate(
        """title => { screen('home'); document.getElementById('curTitle').textContent = title;
                      document.getElementById('pos').textContent = '12 / 34'; }""", TITLE)
    tag, thumb, title, pos = (_box(page, s) for s in (".live .tag", "#curThumb", "#curTitle", "#pos"))
    assert _apart(tag, thumb) and _apart(tag, title) and _apart(pos, title) and _apart(pos, tag)
    assert pos["height"] < 30, "one line"
