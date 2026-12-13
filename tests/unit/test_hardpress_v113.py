"""Regression tests for the v1.1.3 hard-press findings (HP-* and HPB-*), non-UI parts.

Each test names the finding it guards. They were xfail repros on the hard-press branches;
here they assert the fixed behaviour.
"""
from __future__ import annotations

import json
import os
import stat
from datetime import datetime, timezone
from pathlib import Path

import pytest

from contracts.testing import FakeClock


# --- HPB-001: a huge PID in .pw/lock -------------------------------------------------------


@pytest.mark.parametrize("pid", [2**32, 2**63, 10**30])
def test_hpb001_huge_pid_in_lock_file_is_treated_as_stale(tmp_path: Path, pid: int) -> None:
    from infrastructure.persistence.project_lock import LockResult, ProjectLock, default_pid_alive

    proj = tmp_path / "proj"
    (proj / ".pw").mkdir(parents=True)
    (proj / ".pw" / "lock").write_text(
        json.dumps({"pid": pid, "started_utc": "2026-01-01T00:00:00Z", "project_id": "p1",
                    "hostname": "host"}),
        encoding="utf-8",
    )
    assert default_pid_alive(pid) is False
    assert ProjectLock(proj, "p1", FakeClock()).acquire() == LockResult.STALE


# --- HPB-003: journal rebuild after the clock stepped backwards ------------------------------


def test_hpb003_journal_rebuild_prefers_newer_snapshot_across_clock_jump(tmp_path: Path) -> None:
    from infrastructure.persistence.journal import RecoveryJournal

    jdir = tmp_path / "journal"
    clk = FakeClock(start_monotonic=100.0, start_utc=datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc))
    journal = RecoveryJournal(jdir, "proj-1", clk)
    journal.snapshot("src/main.py", "older_edit")
    clk._utc = datetime(2026, 12, 11, 11, 0, 0, tzinfo=timezone.utc)  # clock jumps back an hour
    journal.snapshot("src/main.py", "newer_edit")

    (jdir / "index.json").write_text("{corrupt", encoding="utf-8")
    rebuilt = RecoveryJournal(jdir, "proj-1", clk)
    latest = rebuilt.latest("src/main.py")
    assert latest is not None
    assert rebuilt.read_snapshot(latest) == "newer_edit"


# --- HP-007: the crash message only says what is true --------------------------------------


def test_hp007_crash_message_promises_nothing_by_itself() -> None:
    from core.crash_hook import _SAFE_CRASH_MESSAGE

    assert "saved" not in _SAFE_CRASH_MESSAGE.lower()


def test_hp007_crash_recovery_note_matches_what_happened() -> None:
    from bootstrap import crash_recovery_note

    assert "copied to the recovery folder" in crash_recovery_note(True)
    assert "could not copy" in crash_recovery_note(False)
    assert "Ctrl+S" in crash_recovery_note(False)
    assert "recovery folder" not in crash_recovery_note(None)


# --- HP-008 / HPB-004: settings.json that cannot be written ---------------------------------


def _settings(tmp_path: Path):
    from core.settings import SettingsStore

    path = tmp_path / "settings.json"
    path.write_text('{"version": 1, "values": {"appearance.theme": "dark"}}', encoding="utf-8")
    store = SettingsStore(path)
    store.load()
    return store, path


def test_hp008_read_only_settings_file_rolls_back_and_reports(tmp_path: Path) -> None:
    store, path = _settings(tmp_path)
    told: list[str] = []
    store.set_save_error_handler(told.append)
    changed: list[str] = []
    store.subscribe("appearance.", lambda k, v: changed.append(v))
    os.chmod(path, stat.S_IREAD)
    try:
        msg = store.set("appearance.theme", "light")
    finally:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    assert msg is not None and "not changed" in msg
    assert told == [msg]
    assert store.get("appearance.theme") == "dark", "the screen must not show a value that is not on disk"
    assert '"dark"' in path.read_text(encoding="utf-8")
    assert changed == []
    assert sorted(p.name for p in tmp_path.iterdir()) == ["settings.json"], "no hidden .tmp left behind"


@pytest.mark.skipif(os.name != "nt", reason="exclusive file locks are a Windows behaviour")
def test_hp008_locked_settings_file_rolls_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import ctypes
    import ctypes.wintypes as wintypes

    import core.atomicio as atomicio

    monkeypatch.setattr(atomicio.time, "sleep", lambda _s: None)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    store, path = _settings(tmp_path)
    handle = k32.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None)
    try:
        assert store.set("appearance.theme", "light") is not None
        assert store.reset("appearance.theme") is not None
    finally:
        k32.CloseHandle(handle)
    assert store.get("appearance.theme") == "dark"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["settings.json"]


def test_hp008_unlocked_save_still_persists(tmp_path: Path) -> None:
    store, path = _settings(tmp_path)
    assert store.set("appearance.theme", "light") is None
    assert '"light"' in path.read_text(encoding="utf-8")
    assert store.reset_all() is None


# --- HP-002a / HPB-019: presenter window with monitors that share a name ---------------------


def test_hp002a_presenter_screen_found_when_both_monitors_share_a_name() -> None:
    from application.presenter_view import ScreenInfo, choose_presenter_screen

    laptop = ScreenInfo("Generic PnP Monitor", True, (0, 0, 1920, 1080))
    proj = ScreenInfo("Generic PnP Monitor", False, (1920, 0, 1280, 720))
    assert choose_presenter_screen([laptop, proj], "Generic PnP Monitor") == laptop
    # Matched by position, so even the "wrong" way round is answered exactly.
    assert choose_presenter_screen([laptop, proj], proj) == laptop
    assert choose_presenter_screen([laptop, proj], laptop) == proj


def test_hpb019_presenter_screen_found_when_projector_has_no_name() -> None:
    from application.presenter_view import ScreenInfo, choose_presenter_screen

    laptop = ScreenInfo("Laptop", True, (0, 0, 1920, 1080))
    proj = ScreenInfo("", False, (1920, 0, 1920, 1080))
    assert choose_presenter_screen([laptop, proj], "") == laptop
    assert choose_presenter_screen([laptop, proj], None) is None
    unplugged = ScreenInfo("", False, (5000, 0, 800, 600))
    assert choose_presenter_screen([laptop, proj], unplugged) is None


# --- HP-001: a project file from a newer version is still validated ---------------------------

_MANIFEST = {
    "schema_version": 2,
    "project_id": "c2f0f4b0-1234-4c56-9abc-def012345678",
    "name": "Algorithms",
    "created_utc": "2026-01-01T00:00:00Z",
    "last_opened_utc": "2026-01-01T00:00:00Z",
    "files": {"open": ["src/main.c"], "active": "src/main.c"},
}


def test_hp001_newer_schema_manifest_with_bad_fields_is_refused() -> None:
    from contracts.errors import ValidationError
    from domain.manifest_schema import parse_manifest

    bad = dict(_MANIFEST, schema_version=3, name=12345, files="not-a-dict")
    with pytest.raises(ValidationError):
        parse_manifest(json.dumps(bad))


def test_hp001_newer_schema_manifest_with_new_keys_still_opens() -> None:
    from domain.manifest_schema import SchemaCompat, parse_manifest

    newer = dict(_MANIFEST, schema_version=3, some_future_feature={"x": 1})
    manifest, compat = parse_manifest(json.dumps(newer))
    assert compat == SchemaCompat.NEWER
    assert manifest.name == "Algorithms"


# --- HP-010 / HP-011 / HPB-012: generated decks PowerPoint would refuse -----------------------


def _parts_parse(pptx: Path) -> dict[str, bytes]:
    import xml.etree.ElementTree as ET
    import zipfile

    out: dict[str, bytes] = {}
    with zipfile.ZipFile(pptx) as zf:
        for name in zf.namelist():
            if name.endswith((".xml", ".rels")):
                data = zf.read(name)
                ET.fromstring(data)  # every part must be well-formed XML
                out[name] = data
    return out


def test_hp011_hpb012_control_characters_never_reach_the_deck(tmp_path: Path) -> None:
    from domain.ai_studio.deck_spec import DeckSpec, SlideSpec
    from infrastructure.powerpoint.pptx_builder import build_pptx_from_deck_spec

    evil = "Binary\x0bSearch\x0c\x00\x01\x1f end"
    ds = DeckSpec(deck_id="d", title=evil, author=evil, slides=[
        SlideSpec(slide_id="s1", layout="bullets", title=evil, bullets=[evil], speaker_notes=evil)])
    parts = _parts_parse(build_pptx_from_deck_spec(ds, tmp_path / "x.pptx").pptx_path)
    slide = parts["ppt/slides/slide1.xml"].decode("utf-8")
    assert "BinarySearch" in slide, "the text itself is kept, only the illegal characters go"


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_hp010_non_finite_chart_values_are_written_as_zero(tmp_path: Path, bad: float) -> None:
    from domain.ai_studio.deck_spec import ChartSeries, ChartSpec, DeckSpec, SlideSpec
    from infrastructure.powerpoint.pptx_builder import build_pptx_from_deck_spec

    chart = ChartSpec(title="t", kind="bar", categories=["a", "b"],
                      series=[ChartSeries(name="s", values=[bad, 2.5])])
    ds = DeckSpec(deck_id="d", title="Deck", slides=[
        SlideSpec(slide_id="s1", layout="chart", title="Chart", chart=chart)])
    parts = _parts_parse(build_pptx_from_deck_spec(ds, tmp_path / "c.pptx").pptx_path)
    charts = [v.decode("utf-8") for k, v in parts.items() if k.startswith("ppt/charts/chart")]
    assert charts, "the chart part was written"
    text = "".join(charts)
    assert "nan" not in text.lower() and "inf" not in text.lower()
    assert "<c:v>2.5</c:v>" in text


def test_xml_escape_helper_keeps_tabs_and_newlines() -> None:
    from core.xmltext import xml_escape, xml_number

    assert xml_escape("a\tb\nc\rd<&>\x0b") == "a\tb\nc\rd&lt;&amp;&gt;"
    assert xml_number("3") == "3.0" and xml_number(None) == "0" and xml_number(float("nan")) == "0"


# --- HPB-011 / HP-018: deck spec fields of the wrong type --------------------------------------


def test_hpb011_deck_spec_from_dict_tolerates_malformed_fields() -> None:
    from domain.ai_studio.deck_spec import DeckSpec, DeckThemeTokens, SlideSpec

    t = DeckThemeTokens.from_dict({"title_size_pt": "bad", "body_size_pt": None, "code_size_pt": float("nan")})
    assert (t.title_size_pt, t.body_size_pt, t.code_size_pt) == (30, 20, 14)
    assert SlideSpec.from_dict({"slide_id": "s1", "bullets": None}).bullets == []
    shape = SlideSpec.from_dict({"slide_id": "s2", "shapes": [{"x_pct": "abc"}]}).shapes[0]
    assert shape.x_pct == 0.08
    chart = SlideSpec.from_dict({"chart": {"series": [{"values": ["x", None, 3, float("inf")]}],
                                           "categories": 5}}).chart
    assert chart is not None and chart.series[0].values == [0.0, 0.0, 3.0, 0.0] and chart.categories == []
    deck = DeckSpec.from_dict({"schema_version": None, "title": ["list"], "slides": 1.5})
    assert deck.slides == [] and deck.schema_version >= 1


@pytest.mark.parametrize("value", ["big", None, [], float("inf"), True])
def test_hp018_bad_font_size_falls_back_and_never_shows_a_python_error(value) -> None:
    from domain.ai_studio.deck_spec import DeckSpec

    raw = {"deck_id": "d1", "title": "Sorting", "theme": {"body_size_pt": value},
           "slides": [{"slide_id": "s1", "title": "Why", "bullets": ["Faster"]}]}
    assert DeckSpec.from_dict(raw).theme.body_size_pt == 20


def test_hp018_fractional_font_size_is_rounded_not_truncated() -> None:
    from domain.ai_studio.deck_spec import DeckSpec, validate_deck_spec

    spec = DeckSpec.from_dict({"deck_id": "d", "title": "T", "theme": {"body_size_pt": 1.7},
                               "slides": [{"slide_id": "s1", "title": "x"}]})
    assert spec.theme.body_size_pt == 2
    # The validator then reports the tiny font in plain words.
    assert any(i.code == "DECK_FONT_TOO_SMALL" for i in validate_deck_spec(spec))


# --- HP-020 / HPB-015: a damaged checkpoint ----------------------------------------------------


@pytest.mark.parametrize("damage", [b"\xff\xfe\x00corrupt", "print('é')".encode("utf-8")[:8]])
def test_hp020_damaged_checkpoint_is_refused_in_plain_words(tmp_path: Path, damage: bytes) -> None:
    from application.checkpoint_service import CheckpointService
    from contracts.errors import AppError

    svc = CheckpointService(FakeClock())
    entry = svc.create(tmp_path, rel_path="src/main.py", label="cp1", content="print('ok')\n")
    (tmp_path / ".pw" / "checkpoints" / f"{entry.id}.snap").write_bytes(damage)
    with pytest.raises(AppError) as info:
        svc.restore(tmp_path, entry.id, current_content="current\n")
    msg = info.value.info.safe_message
    assert "cp1" in msg and "damaged" in msg and "codec" not in msg


def test_hp020_infinite_line_count_in_index_skips_only_that_entry(tmp_path: Path) -> None:
    from application.checkpoint_service import CheckpointService

    svc = CheckpointService(FakeClock())
    good = svc.create(tmp_path, rel_path="a.py", label="one", content="body")
    idx = tmp_path / ".pw" / "checkpoints" / "index.json"
    entries = json.loads(idx.read_text(encoding="utf-8"))
    entries.append({"id": "bad", "rel_path": "a.py", "label": "x", "line_count": float("inf")})
    idx.write_text(json.dumps(entries), encoding="utf-8")
    assert [e.id for e in svc.list_checkpoints(tmp_path)] == [good.id]


# --- HPB-014: NTFS alternate data streams in a project path ------------------------------------


@pytest.mark.parametrize("rel", ["file.txt:stream", "src/a.py:hidden:$DATA", "dir:x/file.py"])
def test_hpb014_resolve_inside_refuses_alternate_data_streams(tmp_path: Path, rel: str) -> None:
    from contracts.errors import ValidationError
    from core.pathsafe import check_archive_member, resolve_inside

    with pytest.raises(ValidationError):
        resolve_inside(tmp_path, rel)
    with pytest.raises(ValidationError):
        check_archive_member(rel)
    assert resolve_inside(tmp_path, "src/file.txt") == (tmp_path / "src" / "file.txt").resolve()


# --- HPB-013 / HP-019: archive member names ------------------------------------------------------


def _project_manifest(tmp_path: Path) -> str:
    from contracts.commands import ProjectSpec
    from infrastructure.persistence.project_repository import JsonProjectRepository

    src = JsonProjectRepository(FakeClock()).create(
        ProjectSpec(name="SrcProj", location=str(tmp_path / "src"), language="python"))
    return (src.root / "project.pw.json").read_text(encoding="utf-8")


def test_hpb013_import_refuses_names_that_differ_only_in_case(tmp_path: Path) -> None:
    import zipfile

    from contracts.errors import ValidationError
    from infrastructure.persistence.project_archive import import_project

    zp = tmp_path / "case.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("project.pw.json", _project_manifest(tmp_path))
        zf.writestr("src/Main.py", "# upper\n")
        zf.writestr("src/main.py", "# lower\n")
    with pytest.raises(ValidationError) as info:
        import_project(zp, tmp_path / "dest", name="Imported")
    assert "same file" in info.value.info.safe_message
    assert not (tmp_path / "dest" / "Imported").exists()


def test_hpb013_folder_entries_and_distinct_names_still_import(tmp_path: Path) -> None:
    import zipfile

    from infrastructure.persistence.project_archive import import_project

    zp = tmp_path / "ok.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("project.pw.json", _project_manifest(tmp_path))
        zf.writestr("src/", "")
        zf.writestr("src/main.py", "print(1)\n")
        zf.writestr("src/helper.py", "x = 1\n")
    import_project(zp, tmp_path / "dest", name="Imported")


def _raw_zip(members: list[tuple[bytes, bytes]]) -> bytes:
    """A stored ZIP written byte by byte, so member names are exactly what we write."""
    import struct
    import zlib

    local, central = bytearray(), bytearray()
    for name, data in members:
        crc = zlib.crc32(data) & 0xFFFFFFFF
        offset = len(local)
        local += struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 0, 0, 0, 0,
                             crc, len(data), len(data), len(name), 0) + name + data
        central += struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, 0, 0, 0, 0, crc,
                               len(data), len(data), len(name), 0, 0, 0, 0, 0, offset) + name
    off = len(local)
    return bytes(local + central + struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, len(members),
                                              len(members), len(central), off, 0))


def test_hp019_member_name_with_a_nul_is_refused(tmp_path: Path) -> None:
    from contracts.errors import ValidationError
    from infrastructure.persistence.project_archive import import_project

    manifest = _project_manifest(tmp_path).encode("utf-8")
    zp = tmp_path / "nul.zip"
    zp.write_bytes(_raw_zip([(b"proj/project.pw.json", manifest), (b"proj/evil.txt\x00.exe", b"x")]))
    with pytest.raises(ValidationError):
        import_project(zp, tmp_path / "dest", name="Imported")
    assert not (tmp_path / "dest" / "Imported").exists()


# --- HPB-016: --safe disables the teacher's own extensions too ---------------------------------


def test_hpb016_safe_mode_disables_user_extensions(tmp_path: Path) -> None:
    from application.extension_service import ExtensionService

    ext_dir = tmp_path / "extensions"
    ext_dir.mkdir()
    (ext_dir / "custom.pwext.json").write_text(json.dumps({
        "id": "teacher.custom-ext", "name": "Custom", "version": "1.0.0",
        "snippets": {"python": [{"prefix": "s", "body": ["print('hi')"], "description": "d"}]},
    }), encoding="utf-8")
    normal = ExtensionService(extensions_dir=ext_dir)
    assert "teacher.custom-ext" in [m.id for m in normal.enabled_manifests()]
    safe = ExtensionService(extensions_dir=ext_dir, safe_mode=True)
    assert safe.enabled_manifests() == ()
    assert "teacher.custom-ext" in [m.id for m in safe.all_manifests()], "listed, just not running"


# --- HP-004: a chatbot reply with fields of the wrong type -----------------------------------------


@pytest.mark.parametrize("value", [5, True, 3.5, 0, "", False, "text", {"a": 1}])
@pytest.mark.parametrize("field", ["objectives", "misconceptions", "polls", "sources"])
def test_hp004_non_list_field_is_reported_not_raised(field: str, value) -> None:
    from application.ai_studio.outline import parse_outline

    draft, issues = parse_outline({field: value})
    assert getattr(draft, field) == []
    assert any(f"'{field}' should be a list" in i.message for i in issues), issues


def test_hp004_poll_options_must_be_a_list() -> None:
    from application.ai_studio.outline import parse_outline

    for options in ("yes", 5):
        draft, issues = parse_outline({"polls": [{"question": "Pick one", "options": options}]})
        assert draft.polls == [], "a string must not become one option per letter"
        assert any("2-6 options" in i.message for i in issues)
    draft, _ = parse_outline({"polls": [{"question": "Pick one", "options": ["yes", "no"]}]})
    assert draft.polls[0].options == ["yes", "no"]


def test_hp004_end_to_end_from_pasted_text_never_raises() -> None:
    from application.ai_studio.outline import parse_outline, payload_from_text

    draft, issues = parse_outline(payload_from_text('{"objectives": 5, "polls": true}'))
    assert draft.empty and len(issues) == 2


# --- HPB-010: valid JSON is never rewritten by the copy-damage repair --------------------------------


def test_hpb010_repair_copied_json_leaves_valid_json_alone() -> None:
    from application.ai_studio.outline import payload_from_text, repair_copied_json

    obj = {"schema": 1, "code": "a && b", "entity": "&#x20;&amp;lt;div&gt;", "path": "C:\\\\x"}
    raw = json.dumps(obj, ensure_ascii=False)
    assert repair_copied_json(raw) == raw
    # The repair still fixes what a chatbot's Copy button does.
    damaged = '{\\\n&#x20;&#x20;"objectives": ["Explain https\\://x.org links"]\\\n}'
    assert payload_from_text(damaged) == {"objectives": ["Explain https://x.org links"]}


# --- HP-013 / HPB-009: terminal colour codes in program output ----------------------------------


@pytest.mark.parametrize("text", ["\x1b(Bhello\x1b", "\x1b\x1b[31mred\x1b[0m", "prefix\x1b", "progress \x1b"])
def test_hpb009_strip_ansi_leaves_no_escape_bytes(text: str) -> None:
    from infrastructure.execution.output_pipeline import strip_ansi

    assert "\x1b" not in strip_ansi(text)


@pytest.mark.parametrize("cut", range(1, len("\x1b[31mRED\x1b[0m\r\nok\x1b]0;t\x07!\n")))
def test_hp013_sequence_split_at_any_byte_is_still_removed(cut: int) -> None:
    from infrastructure.execution.output_pipeline import AnsiStripper, strip_ansi

    raw = "\x1b[31mRED\x1b[0m\r\nok\x1b]0;t\x07!\n"
    s = AnsiStripper()
    out = s.feed(raw[:cut]) + s.feed(raw[cut:]) + s.feed("", final=True)
    assert out == strip_ansi(raw) == "RED\nok!\n"


def test_hp013_unfinished_sequence_at_end_of_stream_is_dropped() -> None:
    from infrastructure.execution.output_pipeline import AnsiStripper

    s = AnsiStripper()
    assert s.feed("done \x1b[3") == "done "
    assert s.feed("", final=True) == ""
    assert s.feed("a\r") == "a" and s.feed("", final=True) == "\n"


def test_hp013_run_pane_gets_clean_text_when_a_sequence_spans_two_reads() -> None:
    from contracts.enums import StreamTag
    from infrastructure.execution.output_pipeline import AnsiStripper, OutputRingBuffer

    buf, s = OutputRingBuffer(), AnsiStripper()
    for chunk in ("\x1b[3", "1mRED\x1b[0m\n"):
        buf.append(StreamTag.STDOUT, s.feed(chunk))
    assert [ln.text for ln in buf.lines_since(0)] == ["RED"]


# --- HPB-008: one line bigger than the whole output budget ---------------------------------------


def test_hpb008_ring_buffer_keeps_the_newest_line_within_the_limit() -> None:
    from contracts.enums import StreamTag
    from infrastructure.execution.output_pipeline import OutputRingBuffer

    buf = OutputRingBuffer(max_lines=100, max_bytes=10)
    buf.append(StreamTag.STDOUT, "prev\n")
    buf.append(StreamTag.STDOUT, "0123456789ABCDEFGH\n")
    lines = [ln.text for ln in buf.lines_since(0)]
    assert len(lines) == 1 and lines[0].startswith("0123456")
    assert len(lines[0].encode("utf-8")) <= 10
    assert buf.truncated
    buf.append(StreamTag.STDOUT, "é" * 20 + "\n")  # never cuts a character in half
    assert [ln.text for ln in buf.lines_since(0)][-1].encode("utf-8").decode("utf-8")


# --- HP-016 / HPB-005: Find in Project limits are reported -----------------------------------------


def _find_project(tmp_path: Path, files: int, per_file: int, needle_file: int = -1) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    for i in range(files):
        body = "needle\n" * per_file if needle_file < 0 or i == needle_file else "hay\n"
        (root / f"f{i:04d}.py").write_text(body, encoding="utf-8")
    return root


def test_hp016_hit_cap_is_recorded_on_the_results(tmp_path: Path) -> None:
    from application.find_in_project import search_project

    root = _find_project(tmp_path, files=6, per_file=20)
    capped = search_project(root, "needle", max_hits=50)
    assert len(capped) == 50 and capped.limit == "hits"
    full = search_project(root, "needle", max_hits=500)
    assert len(full) == 120 and full.limit == ""


def test_hpb005_file_cap_is_recorded_on_the_results(tmp_path: Path) -> None:
    from application.find_in_project import search_project

    root = _find_project(tmp_path, files=30, per_file=1, needle_file=25)
    hits = search_project(root, "needle", max_files=20)
    assert hits == [] and hits.limit == "files"


# --- HPB-018: a C file with an emoji or accent in its name -------------------------------------------


def test_hpb018_build_output_name_is_ascii_and_unique(tmp_path: Path) -> None:
    from infrastructure.execution.run_plan import build_output_path

    src = tmp_path / "src"
    src.mkdir()
    a, b, plain = src / "lesson_\U0001f393.c", src / "lesson_é.c", src / "space & name.c"
    for p in (a, b, plain):
        p.write_text("int main(void){return 0;}\n", encoding="utf-8")
    out_a, out_b = build_output_path(tmp_path, a, exe_suffix=".exe"), build_output_path(tmp_path, b, exe_suffix=".exe")
    assert out_a.name.isascii() and out_b.name.isascii()
    assert out_a != out_b and out_a.name.startswith("lesson_")
    assert out_a.parent == tmp_path.resolve() / ".build"
    assert build_output_path(tmp_path, plain, exe_suffix=".exe").name == "space & name.exe"


@pytest.mark.requires_gcc
def test_hpb018_unicode_named_c_file_compiles(tmp_path: Path) -> None:
    import shutil
    import subprocess

    from infrastructure.execution.run_plan import CompilerInfo, build_c_compile_plan, build_output_path

    gcc = shutil.which("gcc")
    if not gcc:
        pytest.skip("gcc not available")
    src = tmp_path / "src" / "lesson_emoji_\U0001f393.c"
    src.parent.mkdir(parents=True)
    src.write_text('#include <stdio.h>\nint main(void){ puts("OK"); return 0; }\n', encoding="utf-8")
    (tmp_path / ".build").mkdir()
    out = build_output_path(tmp_path, src, exe_suffix=".exe")
    plan = build_c_compile_plan(CompilerInfo("gcc", gcc, ""), src, out, cwd=tmp_path)
    res = subprocess.run(plan.argv, cwd=plan.cwd, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


# --- HP-017: an arrow in Clip Studio narration broke the caption files ------------------------------


@pytest.mark.parametrize("narration", ["int *p; /* p --> value */", "--> device", "a --> b\n\nc --> d", "if (a < b && c)"])
def test_hp017_captions_keep_one_timing_line_per_cue(narration: str) -> None:
    import re

    from domain.clip_studio import Scene, captions, timeline, to_srt, to_vtt

    scenes = [Scene(kind="notes", title="one", narration="The first sentence."),
              Scene(kind="notes", title="two", narration=narration),
              Scene(kind="notes", title="three", narration="The last sentence.")]
    cues = captions(timeline(scenes))
    srt_text, vtt_text = to_srt(cues), to_vtt(cues)
    timing = re.compile(r"^\d\d:\d\d:\d\d[,.]\d{3} --> \d\d:\d\d:\d\d[,.]\d{3}$")
    for text in (srt_text, vtt_text):
        arrow_lines = [ln for ln in text.splitlines() if "-->" in ln]
        assert len(arrow_lines) == len(cues) and all(timing.match(ln) for ln in arrow_lines)
    blocks = [b for b in srt_text.strip().split("\n\n") if b]
    assert len(blocks) == len(cues), "no blank line inside a cue"
    assert "<" not in vtt_text.split("\n", 2)[2] or "&lt;" in vtt_text


def test_hp017_srt_parsers_read_back_every_cue() -> None:
    srt_lib = pytest.importorskip("srt")
    from domain.clip_studio import Scene, captions, timeline, to_srt

    scenes = [Scene(kind="notes", title="t", narration="The arrow --> means becomes.")]
    cues = captions(timeline(scenes))
    parsed = list(srt_lib.parse(to_srt(cues)))
    assert len(parsed) == len(cues)
    assert "\u2192" in parsed[0].content and "-->" not in parsed[0].content


# --- HP-006: two prices in one sentence are not an equation -------------------------

@pytest.mark.parametrize("text", [
    "price is $5 and $6",
    "I have $5 and $6 please",
    "I paid $5, you paid $6",
    "It is $5 or $6",
    "costs $ 5 and $ 6",
])
def test_hp006_prices_are_not_equations(text) -> None:
    from domain.classroom_share import equations_in
    assert equations_in(text) == ()


def test_hp006_real_equations_still_found() -> None:
    from domain.classroom_share import equations_in
    assert equations_in("Area is $\\pi r^2$ here.") == ("\\pi r^2",)
    assert equations_in("$$E = mc^2$$") == ("E = mc^2",)
    assert equations_in("$x$ and $y$") == ("x", "y")


# --- HP-014: shared notes, code and equations say when they were shortened ----------

OPEN_SHARE, CLOSE_SHARE = "<!-- share -->", "<!-- /share -->"


def test_hp014_long_notes_say_they_were_shortened() -> None:
    from domain.classroom_share import MAX_NOTES_CHARS, NOTES_SHORTENED, shared_notes
    out = shared_notes(OPEN_SHARE + "x" * 500_000 + CLOSE_SHARE)
    assert len(out) <= MAX_NOTES_CHARS
    assert out.endswith(NOTES_SHORTENED)
    assert shared_notes(OPEN_SHARE + "hello class" + CLOSE_SHARE) == "hello class"


def test_hp014_long_code_says_it_was_shortened() -> None:
    from domain.classroom_share import CODE_SHORTENED, MAX_CODE_CHARS, shared_code
    out = shared_code("y" * 300_000)
    assert len(out) <= MAX_CODE_CHARS
    assert out.endswith(CODE_SHORTENED)
    assert shared_code("print(1)") == "print(1)"


def test_hp014_equation_list_says_how_many_were_left_out() -> None:
    from domain.classroom_share import MAX_EQUATIONS, equations_in, equations_note
    text = " ".join(f"${i}$" for i in range(200))
    assert len(equations_in(text)) == MAX_EQUATIONS
    assert "first 50 of 200" in equations_note(text)
    assert equations_note("$x$") == ""


# --- HP-009: requests http.server rejects still count against the share's limit ------

def _hp009_raw(host, port, data, wait=0.3):
    import socket
    s = socket.create_connection((host, port), timeout=5)
    s.sendall(data)
    s.settimeout(wait)
    out = b""
    try:
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            out += chunk
    except socket.timeout:
        pass
    finally:
        s.close()
    return out


@pytest.fixture()
def hp009_server():
    from domain.classroom_share import ShareSnapshot
    from infrastructure.network.lan_server import ClassroomServer
    srv = ClassroomServer("127.0.0.1", 0, "123456",
                          lambda: ShareSnapshot(version=1).to_public_dict(),
                          "<html></html>", clock=lambda: 0.0)
    srv.start()
    try:
        yield srv
    finally:
        srv.stop()


def test_hp009_malformed_requests_use_up_the_budget(hp009_server) -> None:
    host, port = hp009_server.address
    flood = b"GET / HTTP/1.0\r\n" + b"X: y\r\n" * 600 + b"\r\n"
    for _ in range(70):
        _hp009_raw(host, port, flood, wait=0.05)
    after = _hp009_raw(host, port, b"GET / HTTP/1.0\r\n\r\n")
    assert b"429" in after.split(b"\r\n")[0]


def test_hp009_bad_request_answers_in_json(hp009_server) -> None:
    import json
    host, port = hp009_server.address
    out = _hp009_raw(host, port, b"GET / NOT-HTTP\r\n\r\n")
    head, _, body = out.partition(b"\r\n\r\n")
    assert head.split(b"\r\n")[0].split(b" ")[1] == b"400"
    assert b"application/json" in head
    assert "error" in json.loads(body.decode("utf-8"))
