"""Stage 5 Hard Press (HP3-04): Hunter B Phase E — projector logic with 500+ fake screens."""
from __future__ import annotations

import os
import random
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QLabel, QPlainTextEdit, QTextEdit

from application.presenter_view import ScreenInfo, choose_presenter_screen
from application.projector_names import OutputInfo, name_outputs, output_name
from ui.display_manager import DisplayManager


class _FakeScreen:
    def __init__(self, name: str, geom: QRect, dpr: float = 1.0) -> None:
        self._name = name
        self._geom = geom
        self._dpr = dpr

    def name(self) -> str:
        return self._name

    def geometry(self) -> QRect:
        return self._geom

    def availableGeometry(self) -> QRect:
        return self._geom

    def devicePixelRatio(self) -> float:
        return self._dpr


_RES = [(800, 600), (1024, 768), (1280, 720), (1366, 768), (1600, 720), (1920, 1080), (3840, 2160), (1080, 1920)]
_DPRS = [1.0, 1.25, 1.5, 1.75, 2.0]


def _generate_layout(rng: random.Random) -> tuple[list[_FakeScreen], _FakeScreen, str]:
    n = rng.choice([1, 2, 3])
    lw, lh = rng.choice([(1280, 720), (1366, 768), (1920, 1080)])
    ldpr = rng.choice(_DPRS)
    dup_names = rng.random() < 0.25
    empty_names = rng.random() < 0.15
    primary_name = "" if empty_names else ("Generic PnP Monitor" if dup_names else r"\\.\DISPLAY1")
    screens = [_FakeScreen(primary_name, QRect(0, 0, lw, lh), ldpr)]
    cursor_x = lw
    for i in range(1, n):
        pw, ph = rng.choice(_RES)
        pdpr = rng.choice(_DPRS)
        pos = rng.choice(["right", "left", "above", "below"])
        if pos == "right":
            g = QRect(cursor_x, 0, pw, ph)
            cursor_x += pw
        elif pos == "left":
            g = QRect(-pw - (i - 1) * 100, 0, pw, ph)
        elif pos == "above":
            g = QRect(0, -ph, pw, ph)
        else:
            g = QRect(0, lh, pw, ph)
        if empty_names:
            sname = ""
        elif dup_names:
            sname = "Generic PnP Monitor"
        else:
            sname = rf"\\.\DISPLAY{i + 1}"
        screens.append(_FakeScreen(sname, g, pdpr))
    preferred = rng.choice(["auto", "primary", r"\\.\DISPLAY99", screens[0].name(), screens[-1].name()])
    return screens, screens[0], preferred


def test_500_fake_screen_layouts_stage_and_presenter_invariants(monkeypatch) -> None:
    rng = random.Random(20261222)
    dm = DisplayManager()
    try:
        for _ in range(500):
            fakes, primary, preferred = _generate_layout(rng)
            monkeypatch.setattr(QGuiApplication, "screens", staticmethod(lambda fs=fakes: fs))
            monkeypatch.setattr(QGuiApplication, "primaryScreen", staticmethod(lambda p=primary: p))

            stage = dm.select_stage_screen(preferred_name=preferred, stage_on_external=True)
            assert stage is not None
            geom = dm.select_stage_geometry(preferred_name=preferred, stage_on_external=True)
            assert stage.geometry().contains(geom)

            # With 2+ screens and auto/primary/missing preferred, Stage MUST NOT be primary
            if len(fakes) >= 2 and preferred in ("auto", "primary", r"\\.\DISPLAY99"):
                assert stage is not primary

            # Presenter screen must NEVER be the same geometry as Stage
            infos = [
                ScreenInfo(
                    name=s.name(),
                    is_primary=(s is primary),
                    geometry=(s.geometry().x(), s.geometry().y(), s.geometry().width(), s.geometry().height()),
                )
                for s in fakes
            ]
            stage_info = next(si for si, s in zip(infos, fakes) if s is stage)
            pres = choose_presenter_screen(infos, stage_info)
            if len(fakes) >= 2:
                assert pres is not None
                assert pres.geometry != stage_info.geometry
            else:
                assert pres is None
    finally:
        dm.deleteLater()


def test_projector_names_never_primary_and_handle_hostile_strings() -> None:
    outputs = [
        OutputInfo(r"\\.\DISPLAY1", 0x80000000, "Laptop"),
        OutputInfo(r"\\.\DISPLAY2", 5, ""),
        OutputInfo(r"\\.\DISPLAY3", 5, ""),
        OutputInfo("", -1, ""),
        OutputInfo(r"\\.\DISPLAY" + "X" * 5000, -1, "Spacedesk"),
    ]
    names = name_outputs(outputs)
    for dev, nm in names.items():
        assert nm, f"Empty name for {dev!r}"
        assert "primary" not in nm.lower()
    # Two HDMI displays get distinct names HDMI-1 and HDMI-2
    assert names[r"\\.\DISPLAY2"] != names[r"\\.\DISPLAY3"]
    assert "primary" not in output_name(names, "unknown", fallback="Primary Monitor").lower()


def test_unplug_replug_50x_no_errors_and_speaker_notes_never_projected(win, errors, monkeypatch) -> None:
    from ui.stage_mode import StageModeWindow

    primary = _FakeScreen(r"\\.\DISPLAY1", QRect(0, 0, 1280, 720), 1.5)
    ext = _FakeScreen(r"\\.\DISPLAY2", QRect(1280, 0, 1600, 720), 1.0)
    current = [primary, ext]
    monkeypatch.setattr(QGuiApplication, "screens", staticmethod(lambda: list(current)))
    monkeypatch.setattr(QGuiApplication, "primaryScreen", staticmethod(lambda: primary))

    dm = win.display_manager
    baseline_tops = len(QApplication.topLevelWidgets())

    for _ in range(50):
        # Unplug
        current[:] = [primary]
        dm._on_screen_topology_changed()
        QApplication.processEvents()
        # Replug
        current[:] = [primary, ext]
        dm._on_screen_topology_changed()
        QApplication.processEvents()

    deadline = time.monotonic() + 0.5
    while time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)

    assert len(QApplication.topLevelWidgets()) <= baseline_tops + 2

    # Speaker notes marker must NEVER appear anywhere inside StageModeWindow
    marker = "NOTES-MARKER-7731"
    from contracts.view_states import PresentationViewState, SlideSummary

    stage = win.stage_mode_window
    try:
        # Restore real Qt screen lookup so QWindow.setScreen receives a real QScreen
        monkeypatch.undo()
        stage.enter_on_geometry(QRect(0, 0, 1280, 720))
        st_with_notes = PresentationViewState(
            deck_name="demo.pptx",
            slide_index=1,
            slide_count=2,
            slides=(SlideSummary(1, "Intro"), SlideSummary(2, "Next")),
            current_notes=marker,
        )
        from application.projector_layout import PROJECTOR_SOURCES, resolve_layout
        from contracts.enums import FocusZone, WorkbenchMode

        for src in PROJECTOR_SOURCES:
            for wb in (WorkbenchMode.CODE, WorkbenchMode.NOTES, WorkbenchMode.BOARD, WorkbenchMode.IMAGE):
                layout = resolve_layout(src, zone=FocusZone.WORKBENCH, workbench_mode=wb, has_slides=True)
                stage.set_projector_layout(layout, src)
                stage.apply_state(st_with_notes)
                QApplication.processEvents()
                texts = [stage.windowTitle()]
                for lbl in stage.findChildren(QLabel):
                    texts.append(lbl.text())
                for te in stage.findChildren(QTextEdit):
                    texts.append(te.toPlainText())
                for pte in stage.findChildren(QPlainTextEdit):
                    texts.append(pte.toPlainText())
                assert all(marker not in t for t in texts), f"Speaker notes leaked in source={src} wb={wb}"
    finally:
        stage.hide()
        win.controller.presentation.end_show()
        QApplication.processEvents()

    assert errors == []


def test_pause_predict_hides_counts_until_reveal() -> None:
    from domain.predict import PredictRound

    rnd = PredictRound(question="Output?", options=("1", "2", "3"))
    assert rnd.revealed is False
    assert rnd.phase == "vote1"
    rnd.set_counts([7, 13, 4])
    rnd.set_hands([1, 2, 0])
    # Before reveal: revealed flag MUST remain False (Stage only displays shown_counts when revealed)
    assert rnd.revealed is False
    # After reveal: exact totals shown (phone + hands)
    rnd.reveal()
    assert rnd.revealed is True
    assert rnd.shown_counts() == (8, 15, 4)
    rec = rnd.record("2026-12-22T00:00:00Z")
    # Totals only — no per-phone/token keys
    raw_str = str(rec).lower()
    assert "token" not in raw_str and "phone" not in raw_str and "ip" not in raw_str
