from __future__ import annotations

from application.backend_selector import plan_mode_switch, select_backend
from contracts.enums import BackendMode
from contracts.view_states import EnvItem, EnvironmentViewState, PresentationViewState


def _full_env() -> EnvironmentViewState:
    return EnvironmentViewState(
        powerpoint=EnvItem(found=True, version="16.0"),
        libreoffice=EnvItem(found=True, version="7.6"),
        qtpdf_available=True,
    )


def test_select_backend_each_ladder_rung() -> None:
    choice_a = select_backend(_full_env())
    assert choice_a.mode is BackendMode.COM_LIVE
    assert choice_a.alternatives == (
        BackendMode.COM_STILLS,
        BackendMode.LIBREOFFICE_PDF,
        BackendMode.OUTLINE_ONLY,
    )

    choice_b = select_backend(_full_env(), exclusions=[BackendMode.COM_LIVE])
    assert choice_b.mode is BackendMode.COM_STILLS
    assert choice_b.alternatives == (BackendMode.LIBREOFFICE_PDF, BackendMode.OUTLINE_ONLY)

    env_no_ppt = EnvironmentViewState(
        powerpoint=EnvItem(found=False),
        libreoffice=EnvItem(found=True),
        qtpdf_available=True,
    )
    choice_c = select_backend(env_no_ppt)
    assert choice_c.mode is BackendMode.LIBREOFFICE_PDF
    assert choice_c.alternatives == (BackendMode.OUTLINE_ONLY,)

    env_none = EnvironmentViewState()
    choice_d = select_backend(env_none, outline_available=True)
    assert choice_d.mode is BackendMode.OUTLINE_ONLY
    assert choice_d.alternatives == ()

    choice_e = select_backend(env_none, outline_available=False)
    assert choice_e.mode is BackendMode.NONE
    assert choice_e.alternatives == ()


def test_com_probe_false_skips_both_com_modes() -> None:
    choice = select_backend(_full_env(), com_probe_ok=False)
    assert choice.mode is BackendMode.LIBREOFFICE_PDF
    assert BackendMode.COM_STILLS not in choice.alternatives


def test_explicit_preference_honoured_and_fallback_reason() -> None:
    honoured = select_backend(_full_env(), preference="libreoffice_pdf")
    assert honoured.mode is BackendMode.LIBREOFFICE_PDF

    env_no_lo = EnvironmentViewState(powerpoint=EnvItem(found=True), libreoffice=EnvItem(found=False))
    fallback = select_backend(env_no_lo, preference="libreoffice_pdf")
    assert fallback.mode is BackendMode.COM_LIVE
    assert "libreoffice_pdf" in fallback.reason
    assert "LibreOffice" in fallback.reason


def test_exclusions_respected() -> None:
    choice = select_backend(
        _full_env(),
        exclusions=[BackendMode.COM_LIVE, BackendMode.COM_STILLS, BackendMode.LIBREOFFICE_PDF],
    )
    assert choice.mode is BackendMode.OUTLINE_ONLY


def test_plan_mode_switch_preserves_slide_and_handles_steps() -> None:
    current = PresentationViewState(
        backend_mode=BackendMode.COM_LIVE,
        slide_index=7,
        step_index=2,
    )
    to_stills = plan_mode_switch(current, BackendMode.COM_STILLS)
    assert to_stills.new_mode is BackendMode.COM_STILLS
    assert to_stills.slide_index == 7
    assert to_stills.step_index is None
    assert to_stills.note == "Animation steps aren't available in this mode."

    to_live = plan_mode_switch(current, BackendMode.COM_LIVE)
    assert to_live.slide_index == 7
    assert to_live.step_index == 2
    assert to_live.note == ""
