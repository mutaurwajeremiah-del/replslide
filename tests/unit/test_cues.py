"""P1-1 Lecture Cue Engine: domain model, matching, broken cues, service modes, controller."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from application.cue_service import CueMode, CueOffer, CueService
from application.keyboard_router import KeyChord, RoutingContext, default_bindings, route_key
from application.workspace_controller import WorkspaceController, WorkspacePaths
from contracts.enums import FocusZone
from contracts.testing import FakeClock, FakeScheduler
from domain.cues import (
    Cue,
    CueFormatError,
    CueKind,
    broken_reason,
    cues_for_position,
    parse_cues,
    serialise_cues,
)
from infrastructure.powerpoint.fake_backend import FakeDeck, FakePresentationBackend, FakeSlide


def _cue(**kw) -> Cue:
    base = dict(id="c1", slide=2, kind=CueKind.OPEN_FILE, file="src/main.c", line_start=9, line_end=9)
    base.update(kw)
    return Cue(**base)


# ---------------------------------------------------------------- domain

def test_round_trip_keeps_unknown_keys() -> None:
    raw = {"id": "a", "slide": 4, "kind": "open_file", "file": "src/m.c", "line_start": 9, "line_end": 12,
           "future_field": {"x": 1}}
    cue = Cue.from_dict(raw)
    assert cue.describe() == "open m.c:9-12"
    out = cue.to_dict()
    assert out["future_field"] == {"x": 1}
    assert Cue.from_dict(out) == cue


@pytest.mark.parametrize(
    "raw",
    [{"slide": 0, "kind": "open_file"}, {"slide": 2, "kind": "laser"}, {"slide": "2", "kind": "run_file"},
     {"slide": 2, "kind": "run_file", "build_step": -1}, "nope"],
)
def test_bad_entries_raise_format_error(raw) -> None:
    with pytest.raises(CueFormatError):
        Cue.from_dict(raw)


def test_parse_is_lenient_and_lossless() -> None:
    raw = [
        {"id": "a", "slide": 1, "kind": "bottom_tab", "tab": "terminal"},
        {"slide": "oops"},
        {"id": "a", "slide": 2, "kind": "workbench_mode", "mode": "notes"},  # duplicate id
    ]
    cues, bad = parse_cues(raw)
    assert [c.slide for c in cues] == [1, 2]
    assert cues[0].id != cues[1].id
    assert len(bad) == 1 and bad[0].raw == {"slide": "oops"}
    assert {"slide": "oops"} in serialise_cues(cues, bad)
    assert parse_cues(None) == ([], [])


def test_matching_slide_and_build_step() -> None:
    arrive = _cue(id="arrive", slide=3)
    step2 = _cue(id="s2", slide=3, build_step=2)
    other = _cue(id="o", slide=4)
    cues = [arrive, step2, other]
    assert cues_for_position(cues, 3, 0) == [arrive]
    assert cues_for_position(cues, 3, None) == [arrive]  # static backends: step unknown
    assert cues_for_position(cues, 3, 2) == [step2]
    assert cues_for_position(cues, 3, 1) == []
    assert cues_for_position(cues, 0, None) == []


def test_broken_reasons() -> None:
    ok = dict(file_exists=lambda p: p == "src/main.c", checkpoint_exists=lambda c: c == "cp1")
    assert broken_reason(_cue(), **ok) is None
    assert "missing" in broken_reason(_cue(file="src/gone.c"), **ok)
    assert broken_reason(_cue(kind=CueKind.RESTORE_CHECKPOINT, checkpoint_id="x"), **ok) == "the checkpoint was deleted"
    assert "unknown mode" in broken_reason(_cue(kind=CueKind.WORKBENCH_MODE, mode="chalk"), **ok)
    assert "unknown tab" in broken_reason(_cue(kind=CueKind.BOTTOM_TAB, tab="debug"), **ok)
    assert "only 3 slides" in broken_reason(_cue(slide=9), slide_count=3, **ok)


def test_describe_texts() -> None:
    assert _cue().describe() == "open main.c:9"
    assert _cue(kind=CueKind.RUN_FILE).describe() == "run main.c"
    assert _cue(kind=CueKind.WORKBENCH_MODE, mode="board").describe() == "switch to Whiteboard"
    assert _cue(kind=CueKind.BOTTOM_TAB, tab="problems").describe() == "show Problems"
    assert _cue(kind=CueKind.SPOTLIGHT, pane="stage").describe() == "spotlight on Stage"
    assert _cue(label="Show the swap").describe() == "Show the swap"


# ---------------------------------------------------------------- service

class _Applier:
    def __init__(self, fail_ids: tuple[str, ...] = ()) -> None:
        self.applied: list[str] = []
        self.state = "before"
        self.fail_ids = fail_ids

    def apply_cue(self, cue: Cue) -> None:
        if cue.id in self.fail_ids:
            raise RuntimeError("boom")
        self.applied.append(cue.id)
        self.state = f"after:{cue.id}"

    def snapshot(self):
        return self.state

    def restore(self, snap) -> None:
        self.state = snap


def _service(cues, mode="prompt", files=("src/main.c",), deferred=None):
    store = {"cues": [c.to_dict() for c in cues], "mode": mode}
    published = []
    svc = CueService(
        load=lambda: store["cues"],
        save=lambda raw: store.__setitem__("cues", raw),
        file_exists=lambda p: p in files,
        checkpoint_exists=lambda _c: False,
        mode=lambda: store["mode"],
        publish=published.append,
        defer=(deferred.append if deferred is not None else (lambda fn: fn())),
    )
    applier = _Applier()
    svc.set_applier(applier)
    return svc, store, applier, published


def test_first_sighting_is_recorded_not_fired() -> None:
    svc, _s, _a, _p = _service([_cue(slide=2)])
    assert svc.observe(2, 0, running=False) is None
    assert svc.pending is None


def test_prompt_mode_offers_on_advance_and_applies_on_request() -> None:
    svc, _s, applier, published = _service([_cue(slide=2)])
    svc.observe(1, 0, running=True)
    offer = svc.observe(2, 0, running=True)
    assert isinstance(offer, CueOffer)
    assert offer.text == "Slide 2 cue: open main.c:9"
    assert published[-1].offer == offer
    assert applier.applied == []
    assert svc.apply_pending()
    assert applier.applied == ["c1"] and svc.pending is None
    # Same position again (e.g. a reconcile tick) does not fire twice.
    assert svc.observe(2, 0, running=True) is None


def test_prompt_mode_dismiss_and_off_mode() -> None:
    svc, store, applier, _p = _service([_cue(slide=2)])
    svc.observe(1, 0, running=True)
    svc.observe(2, 0, running=True)
    assert svc.dismiss_pending() and svc.pending is None
    store["mode"] = "off"
    svc.observe(1, 0, running=True)
    assert svc.observe(2, 0, running=True) is None
    assert applier.applied == []


def test_show_start_fires_cue_for_current_slide() -> None:
    svc, _s, _a, _p = _service([_cue(slide=1)])
    svc.observe(1, 0, running=False)  # deck opened at slide 1
    assert svc.observe(1, 0, running=True) is not None  # show started on slide 1


def test_auto_sync_applies_deferred_and_undo_restores() -> None:
    deferred: list = []
    svc, _s, applier, _p = _service([_cue(slide=2)], mode="auto", deferred=deferred)
    svc.observe(1, 0, running=True)
    svc.observe(2, 0, running=True)
    assert applier.applied == []  # deferred to the next event-loop turn
    deferred.pop()()
    assert applier.applied == ["c1"] and applier.state == "after:c1"
    assert svc.view_state().can_undo
    assert svc.undo_last() and applier.state == "before"
    assert not svc.undo_last()


def test_auto_sync_skips_stale_deferred_apply() -> None:
    deferred: list = []
    svc, _s, applier, _p = _service([_cue(slide=2)], mode="auto", deferred=deferred)
    svc.observe(1, 0, running=True)
    svc.observe(2, 0, running=True)
    svc.observe(3, 0, running=True)  # moved on before the deferred apply ran
    deferred.pop(0)()
    assert applier.applied == []


def test_broken_cue_is_reported_never_crashes() -> None:
    svc, _s, applier, _p = _service([_cue(slide=2, file="src/gone.c")])
    svc.observe(1, 0, running=True)
    offer = svc.observe(2, 0, running=True)
    assert offer is not None and not offer.cues
    assert "broken" in offer.text and "gone.c is missing" in offer.text
    assert not svc.apply_pending()
    assert svc.rows()[0].broken == "src/gone.c is missing"


def test_one_failing_cue_does_not_block_the_rest() -> None:
    svc, _s, applier, _p = _service([_cue(id="bad", slide=2), _cue(id="good", slide=2, kind=CueKind.BOTTOM_TAB, tab="terminal")])
    applier.fail_ids = ("bad",)
    svc.observe(1, 0, running=True)
    offer = svc.observe(2, 0, running=True)
    assert offer.text.endswith("(+1 more)")
    assert svc.apply_pending()
    assert applier.applied == ["good"]


def test_list_editing_persists() -> None:
    svc, store, _a, _p = _service([_cue(id="a", slide=1), _cue(id="b", slide=2)])
    added = svc.add(_cue(id="a", slide=3))  # clashing id is replaced
    assert added.id not in ("a", "b")
    assert [c["slide"] for c in store["cues"]] == [1, 2, 3]
    assert svc.move(added.id, -2)
    assert [c["slide"] for c in store["cues"]] == [3, 1, 2]
    assert svc.remove("a") and not svc.remove("a")
    svc.update(Cue(**{**_cue(id="b", slide=2).__dict__, "label": "Swap"}))
    assert store["cues"][-1]["label"] == "Swap"
    assert CueMode.parse("weird") is CueMode.PROMPT


# ---------------------------------------------------------------- keyboard routing

def test_enter_applies_and_escape_dismisses_pending_cue_on_stage() -> None:
    b = default_bindings()
    pending = RoutingContext(zone=FocusZone.STAGE, show_running=True, cue_pending=True)
    assert route_key(KeyChord("Enter", frozenset()), pending, b) == "cue.apply"
    assert route_key(KeyChord("Esc", frozenset()), pending, b) == "cue.dismiss"
    idle = RoutingContext(zone=FocusZone.STAGE, show_running=True)
    assert route_key(KeyChord("Enter", frozenset()), idle, b) == "present.next"
    assert route_key(KeyChord("Esc", frozenset()), idle, b) == "present.exit"
    # Typing in the editor: Enter is never taken, Alt+Enter applies.
    editor = RoutingContext(zone=FocusZone.WORKBENCH, text_input_focused=True, cue_pending=True)
    assert route_key(KeyChord("Enter", frozenset()), editor, b) is None
    assert route_key(KeyChord("Enter", frozenset({"Alt"})), editor, b) == "cue.apply"


# ---------------------------------------------------------------- controller integration

def _controller(tmp_path: Path, backend=None) -> WorkspaceController:
    clock = FakeClock()
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg", data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache", log_dir=tmp_path / "logs",
    )
    ctrl = WorkspaceController(
        clock=clock, scheduler=FakeScheduler(clock), paths=paths,
        backend_override=backend, safe_mode=backend is None,
    )
    ctrl.probe_environment(run_com_probe=False)
    return ctrl


def test_cues_persist_in_manifest_and_fire_in_outline_backend(tmp_path: Path) -> None:
    ctrl = _controller(tmp_path)
    try:
        ctrl.create_or_open_sample_project(tmp_path / "samples")
        root = ctrl.projects.root
        cue = ctrl.cues.add(_cue(id="", slide=2, file="src/main.c"))
        data = json.loads((root / "project.pw.json").read_text(encoding="utf-8"))
        assert data["schema_version"] == 2
        assert data["cues"][0]["id"] == cue.id
        assert ctrl.cues.pending is None  # adding never fires

        ctrl.presentation.goto_slide(2)
        assert ctrl.cues.pending is not None
        assert ctrl.cues.pending.cues[0].id == cue.id

        ctrl.close_project()
        assert ctrl.cues.cues == ()
        ctrl.open_project(root)
        assert [c.id for c in ctrl.cues.cues] == [cue.id]
        assert ctrl.cues.pending is None  # reopening (and resuming a slide) never fires
    finally:
        ctrl.shutdown()


def test_step_cue_fires_on_build_in_live_like_backend(tmp_path: Path) -> None:
    deck = FakeDeck(slides=(FakeSlide(clicks=0), FakeSlide(clicks=2), FakeSlide(clicks=0)))
    backend = FakePresentationBackend(deck=deck)
    ctrl = _controller(tmp_path, backend)
    try:
        ctrl.create_or_open_sample_project(tmp_path / "samples")
        ctrl.cues.add(_cue(id="", slide=2, build_step=2, kind=CueKind.BOTTOM_TAB, tab="terminal"))
        ctrl.presentation.start_show(from_current=False)
        offers = []
        for _ in range(3):  # slide 2 arrive, build 1, build 2
            ctrl.presentation.next_step()
            offers.append(ctrl.cues.pending)
        assert offers[0] is None and offers[1] is None
        assert offers[2] is not None and offers[2].step == 2
    finally:
        ctrl.shutdown()


def test_old_v1_project_opens_with_no_cues(tmp_path: Path) -> None:
    ctrl = _controller(tmp_path)
    try:
        ctrl.create_or_open_sample_project(tmp_path / "samples")
        root = ctrl.projects.root
        ctrl.close_project()
        mf = root / "project.pw.json"
        data = json.loads(mf.read_text(encoding="utf-8"))
        data["schema_version"] = 1
        data.pop("cues", None)
        mf.write_text(json.dumps(data), encoding="utf-8")
        ctrl.open_project(root)
        assert ctrl.cues.cues == ()
        assert ctrl.projects.manifest.schema_version == 2
    finally:
        ctrl.shutdown()
