from __future__ import annotations

from contracts.enums import (
    BackendMode,
    CapabilityName,
    CapabilityStatus,
    ErrorClass,
    SessionState,
    WindowMode,
)
from contracts.errors import ErrorInfo
from contracts.view_states import Capability, PresentationViewState, TimerState
from domain.capabilities import CapabilityRecord, banner_for, stage_controls, status_text


def test_capability_record_supports_and_unknown_semantics() -> None:
    record = CapabilityRecord()
    assert record.get(CapabilityName.STEP_COUNT).status is CapabilityStatus.UNKNOWN
    assert record.supports(CapabilityName.STEP_COUNT) is False

    updated = record.with_(CapabilityName.STEP_COUNT, CapabilityStatus.SUPPORTED)
    assert record.supports(CapabilityName.STEP_COUNT) is False
    assert updated.supports(CapabilityName.STEP_COUNT) is True
    assert updated.as_mapping()[CapabilityName.STEP_COUNT.value].status is CapabilityStatus.SUPPORTED


def test_capability_record_for_mode_matrix() -> None:
    com_live = CapabilityRecord.for_mode(BackendMode.COM_LIVE)
    for cap in CapabilityName:
        assert com_live.get(cap).status is CapabilityStatus.UNKNOWN
        assert com_live.supports(cap) is False

    com_stills = CapabilityRecord.for_mode(BackendMode.COM_STILLS)
    assert com_stills.get(CapabilityName.ANIMATION_STEP_FORWARD).status is CapabilityStatus.UNSUPPORTED
    assert com_stills.get(CapabilityName.ANIMATION_STEP_BACKWARD).status is CapabilityStatus.UNSUPPORTED
    assert com_stills.get(CapabilityName.NATIVE_RENDERING).status is CapabilityStatus.UNSUPPORTED

    pdf = CapabilityRecord.for_mode(BackendMode.LIBREOFFICE_PDF)
    assert pdf.supports(CapabilityName.STATIC_EXPORT) is True
    assert pdf.get(CapabilityName.ANIMATION_STEP_FORWARD).status is CapabilityStatus.UNSUPPORTED

    outline = CapabilityRecord.for_mode(BackendMode.OUTLINE_ONLY)
    assert outline.supports(CapabilityName.SLIDE_SELECTION) is True
    assert outline.supports(CapabilityName.SPEAKER_NOTES) is True
    assert outline.get(CapabilityName.BLANK_SCREEN).status is CapabilityStatus.UNSUPPORTED

    none = CapabilityRecord.for_mode(BackendMode.NONE)
    for cap in CapabilityName:
        assert none.get(cap).status is CapabilityStatus.UNSUPPORTED

    overridden = CapabilityRecord.for_mode(
        BackendMode.COM_LIVE,
        probed={CapabilityName.SLIDE_SELECTION.value: Capability(CapabilityStatus.SUPPORTED)},
    )
    assert overridden.supports(CapabilityName.SLIDE_SELECTION) is True


def test_stage_controls_variants() -> None:
    all_supported = {cap.value: Capability(CapabilityStatus.SUPPORTED) for cap in CapabilityName}
    running_all = PresentationViewState(
        session_state=SessionState.RUNNING,
        capabilities=all_supported,
    )
    ctrl = stage_controls(running_all)
    assert ctrl.start.enabled is False
    assert ctrl.next.enabled is True and ctrl.next_unit == "step"
    assert ctrl.previous.enabled is True and ctrl.previous_unit == "step"
    assert ctrl.goto.enabled is True
    assert ctrl.blank.enabled is True
    assert ctrl.end_show.enabled is True
    assert ctrl.sorter.enabled is True
    assert ctrl.retry.enabled is False

    slide_only_caps = {
        CapabilityName.ANIMATION_STEP_FORWARD.value: Capability(CapabilityStatus.UNSUPPORTED),
        CapabilityName.ANIMATION_STEP_BACKWARD.value: Capability(CapabilityStatus.UNSUPPORTED),
        CapabilityName.SLIDE_SELECTION.value: Capability(CapabilityStatus.SUPPORTED),
    }
    ctrl_slide = stage_controls(
        PresentationViewState(session_state=SessionState.RUNNING, capabilities=slide_only_caps)
    )
    assert ctrl_slide.next.enabled is True and ctrl_slide.next_unit == "slide"
    assert ctrl_slide.previous.enabled is True and ctrl_slide.previous_unit == "slide"
    assert ctrl_slide.previous.reason == "This backend can only go back a slide"

    not_running = stage_controls(
        PresentationViewState(session_state=SessionState.READY, capabilities=all_supported)
    )
    assert not_running.start.enabled is True
    assert not_running.next.enabled is False
    assert not_running.previous.enabled is False
    assert not_running.end_show.enabled is False

    no_resp = stage_controls(
        PresentationViewState(
            session_state=SessionState.RUNNING,
            capabilities=all_supported,
            no_response=True,
        )
    )
    assert no_resp.next.enabled is False
    assert no_resp.previous.enabled is False
    assert no_resp.retry.enabled is True


def test_banner_for_all_six_variants() -> None:
    aligned = PresentationViewState(
        backend_mode=BackendMode.COM_LIVE,
        session_state=SessionState.RUNNING,
        window_mode=WindowMode.ALIGNED,
    )
    assert banner_for(aligned) is None

    separate = PresentationViewState(
        backend_mode=BackendMode.COM_LIVE,
        session_state=SessionState.RUNNING,
        window_mode=WindowMode.SEPARATE,
    )
    b_sep = banner_for(separate)
    assert b_sep is not None and b_sep.kind == "info"
    assert b_sep.text == "PowerPoint is running in its own window. Use the controls here or the keyboard."

    stills = PresentationViewState(
        backend_mode=BackendMode.COM_STILLS,
        session_state=SessionState.RUNNING,
        window_mode=WindowMode.IN_PANE_STILLS,
    )
    b_stills = banner_for(stills)
    assert b_stills is not None and b_stills.kind == "info" and b_stills.action == "learn_more"
    assert b_stills.text == "Slides are shown as images. Animations are not played."

    pdf = PresentationViewState(
        backend_mode=BackendMode.LIBREOFFICE_PDF,
        session_state=SessionState.RUNNING,
    )
    b_pdf = banner_for(pdf)
    assert b_pdf is not None and b_pdf.kind == "info"
    assert b_pdf.text == "Static preview only: animations and transitions are not shown."

    outline = PresentationViewState(
        deck_name="lecture.pptx",
        backend_mode=BackendMode.OUTLINE_ONLY,
        session_state=SessionState.READY,
    )
    b_out = banner_for(outline)
    assert b_out is not None and b_out.kind == "warning"
    assert "PowerPoint isn't available" in b_out.text

    gone = PresentationViewState(
        backend_mode=BackendMode.COM_LIVE,
        session_state=SessionState.ERROR,
        slide_index=4,
        error=ErrorInfo(ErrorClass.COM_BACKEND, "COM_BACKEND_GONE", "Closed"),
    )
    b_err = banner_for(gone)
    assert b_err is not None and b_err.kind == "error" and b_err.action == "restart"
    assert b_err.text == "The PowerPoint show was closed. Restart at slide 4?"

    gone_zero = PresentationViewState(
        backend_mode=BackendMode.COM_LIVE,
        session_state=SessionState.ERROR,
        slide_index=0,
        error=ErrorInfo(ErrorClass.COM_BACKEND, "COM_BACKEND_GONE", "Closed"),
    )
    assert banner_for(gone_zero).text == "The PowerPoint show was closed. Restart at slide 1?"


def test_status_text_composition() -> None:
    view = PresentationViewState(
        backend_mode=BackendMode.COM_LIVE,
        session_state=SessionState.RUNNING,
        capabilities={CapabilityName.STEP_COUNT.value: Capability(CapabilityStatus.SUPPORTED)},
        slide_index=3,
        slide_count=12,
        step_index=1,
        step_count=3,
        timer=TimerState(elapsed_s=125.0, running=True),
    )
    assert status_text(view) == "PowerPoint · Step 2/4 · Slide 3/12 · 02:05"

    idle = PresentationViewState(backend_mode=BackendMode.NONE)
    assert status_text(idle) == "No presentation"
