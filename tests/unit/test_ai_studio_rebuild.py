"""AI Studio rebuild: defects found reviewing spec/ai-studio-master-build against the master spec."""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from application.ai_studio.builders import build_code_artifacts
from application.ai_studio.consent import ConsentToken
from application.ai_studio.outline import parse_outline, payload_from_text
from application.ai_studio.router import _infer_topic_title, classify_intent
from application.ai_studio.service import AIStudioService
from contracts.errors import AppError, PermissionDeniedError, ValidationError
from domain.ai_studio.models import ClaimRecord, IntentKind, LearningObjective, StudioRequest, StudioSettings
from infrastructure.ai_studio.provider_http import AnthropicProvider, OllamaLocalProvider, OpenAICompatibleProvider
from infrastructure.ai_studio.secrets_store import MemorySecretStore, WindowsCredentialStore


class _Resp:
    def __init__(self, payload: dict) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


OUTLINE = {
    "schema": 1,
    "objectives": ["Compute eigenvalues of a 2x2 matrix from its characteristic polynomial.", "x"],
    "misconceptions": [{"misconception": "Every matrix has real eigenvalues.", "probe_prompt": "Rotation by 90 degrees?",
                        "counterexample": "[[0,-1],[1,0]]", "repair_explanation": "Its eigenvalues are +-i."}],
    "polls": [
        {"question": "Which vector keeps its direction under [[2,0],[0,3]]?", "options": ["(1,0)", "(1,1)", "(2,1)"],
         "correct_option": "(1,0)", "explanation": "Axis vectors are only scaled."},
        {"question": "Broken poll", "options": ["a", "b"], "correct_option": "c"},
    ],
    "sources": [{"title": "Linear Algebra Done Right", "author_or_institution": "Axler", "year": "2015", "url": "not a url"}],
}


# -- router ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "prompt, intent",
    [
        ("Explain how to decode base64", IntentKind.CONCEPT_EXPLANATION),  # "decode" is not "code"
        ("I devote this session to closures", IntentKind.CONCEPT_EXPLANATION),  # "devote" is not "vote"
        ("Write a Python program that reverses a list", IntentKind.CODE_EXAMPLE),
        ("Build a deck on quicksort with a C++ benchmark", IntentKind.COMPLETE_TEACHING_BUNDLE),
    ],
)
def test_router_matches_whole_words(prompt: str, intent: IntentKind) -> None:
    assert classify_intent(prompt) is intent


def test_topic_is_the_subject_not_the_audience() -> None:
    assert _infer_topic_title("Prepare a 50-minute lecture on eigenvalues for first-year students.") == "Eigenvalues"
    assert _infer_topic_title("Explain how to decode base64") == "Decode base64"
    assert _infer_topic_title("Make slides about binary search trees") == "Binary search trees"
    assert _infer_topic_title(
        "Prepare a 20-minute lecture comparing Bubble Sort and Quick Sort for first-year students: a trace."
    ) == "Bubble Sort and Quick Sort"
    long_title = _infer_topic_title("Build " + "wonderful " * 12 + "things")
    assert long_title.endswith("…") and " wonderful…" in " " + long_title and len(long_title) <= 73


# -- models ---------------------------------------------------------------------------


def test_a_string_field_is_not_split_into_characters() -> None:
    obj = LearningObjective.from_dict({"id": "o", "statement": "s", "prerequisites": "linear algebra"})
    assert obj.prerequisites == []
    assert ClaimRecord.from_dict({"claim": "c"}).status == "unverified"
    assert ClaimRecord("c").status == "unverified"


# -- research: nothing invented offline -----------------------------------------------


def test_offline_research_invents_no_verified_sources_videos_or_grounded_claims() -> None:
    svc = AIStudioService(secrets=MemorySecretStore())
    req = StudioRequest("Lecture on eigenvalues and linear maps, with slides", settings=StudioSettings())
    st = svc.gather_research(req)
    assert st.sources and all(not s.verified for s in st.sources)
    assert {s.source_type for s in st.sources} == {"library_reference"}
    assert st.video_references == [], "no video is suggested unless the teacher linked one"
    assert all(c.status != "grounded" for c in st.claims)

    req2 = StudioRequest("Slides on eigenvalues, use https://www.youtube.com/watch?v=abc&t=65", settings=StudioSettings())
    st2 = AIStudioService(secrets=MemorySecretStore()).gather_research(req2)
    assert [(v.url, v.start_time, v.requires_internet) for v in st2.video_references] == [
        ("https://www.youtube.com/watch?v=abc&t=65", "01:05", True)
    ]


def test_unverified_sources_are_flagged_in_notes_slides_and_validation(tmp_path: Path) -> None:
    svc = AIStudioService(secrets=MemorySecretStore())
    req = StudioRequest("Lecture on eigenvalues and linear maps, with slides", settings=StudioSettings())
    svc.create_plan(req)
    svc.gather_research(req)
    st = svc.build_artifacts(tmp_path)
    notes = Path(st.built_files["lesson_notes"]).read_text(encoding="utf-8")
    assert notes.count("not independently verified") == len(st.sources)
    cites = next(s for s in st.deck_spec_dict["slides"] if s["slide_id"] == "s9_citations")
    assert cites["bullets"][-1] == "Unverified: check before citing"
    report = svc.validate_all()
    assert not any(i.code == "SLIDE_DENSITY_HIGH" and i.artifact_id == "s9_citations" for i in report.issues)
    report = svc.validate_all()
    assert any(i.code == "SOURCES_UNVERIFIED" and i.severity.value == "info" for i in report.issues)


def test_no_media_slide_is_made_up_without_a_teacher_link(tmp_path: Path) -> None:
    def deck(prompt: str, out: Path) -> list:
        svc = AIStudioService(secrets=MemorySecretStore())
        req = StudioRequest(prompt, settings=StudioSettings())
        svc.create_plan(req)
        svc.gather_research(req)
        return svc.build_artifacts(out).deck_spec_dict["slides"]

    plain = deck("Lecture on eigenvalues with slides", tmp_path / "a")
    assert not any(s.get("media") for s in plain)
    linked = deck("Lecture on eigenvalues with slides, show https://youtu.be/PFDu9oVAE-g", tmp_path / "b")
    media = [s["media"] for s in linked if s.get("media")]
    assert [m["url"] for m in media] == ["https://youtu.be/PFDu9oVAE-g"]


def test_every_offline_artifact_names_its_origin_in_provenance(tmp_path: Path) -> None:
    svc = AIStudioService(secrets=MemorySecretStore())
    req = StudioRequest("Lecture on binary search with a Python demo and slides", settings=StudioSettings())
    svc.create_plan(req)
    svc.gather_research(req)
    st = svc.build_artifacts(tmp_path)
    assert st.provenance
    assert {(p.provider_id, p.model_id) for p in st.provenance} == {("local_offline", "offline-scaffold")}


# -- provider output is used, validated, and consented --------------------------------


def _anthropic_service(reply: dict, sent: list) -> tuple[AIStudioService, StudioRequest]:
    secrets = MemorySecretStore({"anthropic_api_key": "sk-test"})
    svc = AIStudioService(secrets=secrets)
    provider = AnthropicProvider(secrets=secrets, opener=lambda req, timeout: sent.append(req) or _Resp(reply))
    svc.get_provider = lambda _request: provider  # type: ignore[method-assign]
    settings = StudioSettings(provider_id="anthropic", allow_external_transmission=True)
    return svc, StudioRequest("Prepare a lecture on eigenvalues with slides and a poll", settings=settings)


def test_provider_outline_replaces_the_scaffold_after_consent(tmp_path: Path) -> None:
    sent: list = []
    reply = {"stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": ""},
                                                     {"type": "text", "text": "```json\n" + json.dumps(OUTLINE) + "\n```"}]}
    svc, req = _anthropic_service(reply, sent)
    manifest = svc.prepare_transmission_manifest(req)
    assert manifest.file_names == [] and "eigenvalues" in manifest.preview
    token = ConsentToken(manifest.digest, "anthropic", confirmed_by_user=True)
    svc.create_plan(req)
    st = svc.build_artifacts(tmp_path, consent_token=token)

    assert len(sent) == 1
    body = json.loads(sent[0].data)
    assert body["model"] == "claude-opus-5-5" and body["messages"][0]["content"] == manifest.preview
    assert body["fallbacks"] == "default" and sent[0].get_header("Anthropic-beta") == "server-side-fallback-2026-07-01"
    lesson = st.lesson_plan
    assert [o.statement for o in lesson.objectives] == [OUTLINE["objectives"][0]]  # "x" dropped
    assert lesson.misconceptions[0].counterexample == "[[0,-1],[1,0]]"
    assert [p.question for p in lesson.polls] == [OUTLINE["polls"][0]["question"]]  # broken poll dropped
    suggested = [s for s in st.sources if s.source_type == "model_suggested"]
    assert len(suggested) == 1 and not suggested[0].verified and suggested[0].url == ""
    codes = {i.code for i in st.validation.issues}
    assert "PROVIDER_OUTLINE_ITEM_DROPPED" in codes
    assert any(p.model_id == "claude-opus-5-5" for p in st.provenance)


def test_unusable_provider_reply_keeps_the_offline_draft(tmp_path: Path) -> None:
    sent: list = []
    svc, req = _anthropic_service({"content": [{"type": "text", "text": "Sorry, here is prose."}]}, sent)
    token = ConsentToken(svc.prepare_transmission_manifest(req).digest, "anthropic", confirmed_by_user=True)
    svc.create_plan(req)
    st = svc.build_artifacts(tmp_path, consent_token=token)
    assert st.lesson_plan.polls, "the offline scaffold is kept"
    assert "PROVIDER_OUTLINE_INVALID" in {i.code for i in st.validation.issues}


def test_no_bytes_leave_without_matching_consent(tmp_path: Path) -> None:
    sent: list = []
    svc, req = _anthropic_service({"content": []}, sent)
    svc.create_plan(req)
    with pytest.raises(PermissionDeniedError):
        svc.build_artifacts(tmp_path, consent_token=None)
    with pytest.raises(PermissionDeniedError):
        svc.build_artifacts(tmp_path, consent_token=ConsentToken("stale", "anthropic", confirmed_by_user=True))
    assert sent == []


def test_anthropic_refusal_is_reported_not_parsed() -> None:
    secrets = MemorySecretStore({"anthropic_api_key": "k"})
    prov = AnthropicProvider(secrets=secrets, opener=lambda r, timeout: _Resp({"stop_reason": "refusal", "content": []}))
    with pytest.raises(AppError) as exc:
        prov.generate_structured(system_prompt="s", user_prompt="u", consent_token=ConsentToken("d", "anthropic", True))
    assert exc.value.info.code == "PROVIDER_REFUSED"


def test_plain_http_only_to_this_computer() -> None:
    token = ConsentToken("d", "x", True)
    calls: list = []
    remote = OpenAICompatibleProvider(secrets=MemorySecretStore({"openai_api_key": "k"}), endpoint="http://example.com/v1/chat",
                                      opener=lambda r, timeout: calls.append(r) or _Resp({}))
    with pytest.raises(ValidationError) as exc:
        remote.generate_structured(system_prompt="s", user_prompt="u", consent_token=token)
    assert exc.value.info.code == "INSECURE_ENDPOINT" and calls == []
    local = OllamaLocalProvider(opener=lambda r, timeout: _Resp({"message": {"content": "{}"}}))
    assert local.generate_structured(system_prompt="s", user_prompt="u", consent_token=token).provider_id == "ollama_local"


def test_malformed_json_reply_is_an_app_error() -> None:
    class _Bad(_Resp):
        def read(self) -> bytes:
            return b"<html>gateway error</html>"

    prov = OpenAICompatibleProvider(secrets=MemorySecretStore({"openai_api_key": "k"}), opener=lambda r, timeout: _Bad({}))
    with pytest.raises(AppError) as exc:
        prov.generate_structured(system_prompt="s", user_prompt="u", consent_token=ConsentToken("d", "x", True))
    assert exc.value.info.code == "PROVIDER_BAD_RESPONSE"


def test_outline_parsing_is_strict() -> None:
    assert payload_from_text("no json here") == {}
    draft, issues = parse_outline({})
    assert draft.empty and issues[0].code == "PROVIDER_OUTLINE_INVALID"


# -- secrets ---------------------------------------------------------------------------


class _FakeCredApi:
    def __init__(self) -> None:
        self.store: dict = {}

    def read(self, target):
        return self.store.get(target)

    def write(self, target, value, persist):
        self.store[target] = value

    def delete(self, target):
        self.store.pop(target, None)


def test_windows_credential_store_names_and_clears_entries() -> None:
    api = _FakeCredApi()
    s = WindowsCredentialStore(api=api)
    s.set_secret("anthropic_api_key", "sk-1")
    assert api.store == {"ReplSlide.AIStudio:anthropic_api_key": "sk-1"} and s.get_secret("anthropic_api_key") == "sk-1"
    s.set_secret("anthropic_api_key", "")
    assert api.store == {} and s.get_secret("anthropic_api_key") is None


@pytest.mark.windows_only
@pytest.mark.skipif(sys.platform != "win32", reason="Windows Credential Manager")
def test_windows_credential_manager_roundtrip() -> None:
    import uuid

    s = WindowsCredentialStore(service_name="ReplSlide.AIStudio.selftest")
    key = uuid.uuid4().hex
    try:
        assert s.get_secret(key) is None
        s.set_secret(key, "sk-ünïcode-1")
        assert s.get_secret(key) == "sk-ünïcode-1"
    finally:
        s.delete_secret(key)
    assert s.get_secret(key) is None


# -- generated code is correct ----------------------------------------------------------


def _artifact(lang: str):
    return next(a for a in build_code_artifacts("Eigenvalues") if a.language == lang)


def test_generated_python_demo_prints_the_true_dominant_eigenvalue(tmp_path: Path) -> None:
    py = _artifact("python")
    src = tmp_path / py.file_name
    src.write_text(py.source_code, encoding="utf-8")
    out = subprocess.run([sys.executable, "-I", str(src)], input="8", capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == f"{2 + 2 * math.cos(math.pi / 9):.6f}" == "3.879385"
    assert py.validation_cases == [{"input": "8", "expected_output": "3.879385"}]


@pytest.mark.requires_gcc
def test_generated_cpp_demo_matches_python(tmp_path: Path) -> None:
    gxx = shutil.which("g++")
    if gxx is None:
        pytest.skip("g++ not on PATH")
    cpp = _artifact("cpp")
    src, exe = tmp_path / cpp.file_name, tmp_path / "pi.exe"
    src.write_text(cpp.source_code, encoding="utf-8")
    subprocess.run([gxx, "-O2", "-std=c++17", str(src), "-o", str(exe)], check=True, timeout=120)
    out = subprocess.run([str(exe)], input="8", capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "3.879385"


def _live_controller(tmp_path):
    from application.workspace_controller import WorkspaceController, WorkspacePaths
    from contracts.testing import FakeClock, FakeScheduler
    from infrastructure.powerpoint.fake_backend import FakePresentationBackend

    clock = FakeClock()
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg", data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache", log_dir=tmp_path / "logs",
    )
    return WorkspaceController(
        clock=clock, scheduler=FakeScheduler(clock), paths=paths,
        backend_override=FakePresentationBackend(), safe_mode=False,
    )


def test_controller_starts_without_numpy_and_skips_stage5(tmp_path, monkeypatch) -> None:
    import sys

    for name in ("domain.math_ink_stage5", "application.math_ink_stage5_service"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    monkeypatch.setitem(sys.modules, "numpy", None)  # import numpy -> ImportError
    ctrl = _live_controller(tmp_path)
    try:
        assert ctrl.math_ink_stage5 is None
    finally:
        ctrl.shutdown()


def test_controller_enables_stage5_when_numpy_present(tmp_path) -> None:
    pytest.importorskip("numpy")
    ctrl = _live_controller(tmp_path)
    try:
        assert ctrl.math_ink_stage5 is not None
    finally:
        ctrl.shutdown()
