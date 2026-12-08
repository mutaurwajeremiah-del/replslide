from __future__ import annotations

import logging
import platform
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from contracts.enums import CapabilityName
from contracts.ports import Clock
from infrastructure.powerpoint.aligned_window import (
    find_slideshow_hwnd,
    place_aligned_window,
    snapshot_visible_hwnds,
)
from infrastructure.powerpoint.com_worker import ComWorker
from infrastructure.powerpoint.probe_report import ProbeEntry, ProbeReport

logger = logging.getLogger(__name__)

_DISP_E_EXCEPTION = 0x80020009
_PPT_OBJ_GONE = 0x80048240


def _wrap_dispatch(val: Any, win32_client: Any) -> Any:
    if hasattr(val, "Invoke") and not hasattr(val, "_oleobj_"):
        return win32_client.Dispatch(val)
    return val


def _com_get(obj: Any, attr: str, pythoncom_mod: Any, win32_client: Any) -> Any:
    ole = getattr(obj, "_oleobj_", None)
    if ole is not None:
        dispid = ole.GetIDsOfNames(0, attr)
        return _wrap_dispatch(
            ole.Invoke(dispid, 0, pythoncom_mod.DISPATCH_PROPERTYGET, 1),
            win32_client,
        )
    if hasattr(obj, "Invoke"):
        dispid = obj.GetIDsOfNames(0, attr)
        return _wrap_dispatch(
            obj.Invoke(dispid, 0, pythoncom_mod.DISPATCH_PROPERTYGET, 1),
            win32_client,
        )
    val = getattr(obj, attr)
    return _wrap_dispatch(val() if callable(val) else val, win32_client)


def _com_call(obj: Any, attr: str, pythoncom_mod: Any, win32_client: Any, *args: Any) -> Any:
    ole = getattr(obj, "_oleobj_", None)
    flags = pythoncom_mod.DISPATCH_METHOD | pythoncom_mod.DISPATCH_PROPERTYGET
    if ole is not None:
        dispid = ole.GetIDsOfNames(0, attr)
        return _wrap_dispatch(ole.Invoke(dispid, 0, flags, 1, *args), win32_client)
    if hasattr(obj, "Invoke"):
        dispid = obj.GetIDsOfNames(0, attr)
        return _wrap_dispatch(obj.Invoke(dispid, 0, flags, 1, *args), win32_client)
    return _wrap_dispatch(getattr(obj, attr)(*args), win32_client)


def _safe_close_presentation(pres: Any) -> None:
    """Close a COM Presentation, ignoring 'Object does not exist' when windowless show exits."""
    if pres is None:
        return
    try:
        pres.Close()
    except Exception as exc:
        # On 64-bit PowerPoint 16.0, exiting a SlideShow opened WithWindow=False
        # automatically disposes the Presentation object (-2147188720).
        logger.debug("Presentation.Close benignly ignored after show exit: %s", exc)


def run_capability_probe(
    *,
    work_dir: Path,
    clock: Clock,
    timeout_s: float = 25.0,
) -> ProbeReport:
    """Run live PowerPoint COM capability verification on a dedicated STA ComWorker thread."""
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    machine = f"{platform.system()} {platform.release()} ({platform.machine()})"

    if sys.platform != "win32":
        return ProbeReport(
            machine=machine,
            powerpoint_version="unavailable",
            timestamp_utc=ts,
            entries=(
                ProbeEntry(
                    name="Platform check",
                    basis="doc",
                    status="failed",
                    exception="COM automation requires Windows (win32).",
                    capability=CapabilityName.NATIVE_RENDERING.value,
                ),
            ),
            cleanup_result="skipped_non_windows",
        )

    try:
        import pythoncom
        import win32com.client
    except ImportError as exc:
        return ProbeReport(
            machine=machine,
            powerpoint_version="unavailable",
            timestamp_utc=ts,
            entries=(
                ProbeEntry(
                    name="pywin32 import",
                    basis="doc",
                    status="failed",
                    exception=repr(exc),
                    capability=CapabilityName.NATIVE_RENDERING.value,
                ),
            ),
            cleanup_result="skipped_missing_pywin32",
        )

    work_dir.mkdir(parents=True, exist_ok=True)
    deck_path = work_dir / "pw_capability_probe.pptx"
    thumb_path = work_dir / "pw_capability_slide1.png"
    waiter = threading.Event()

    worker = ComWorker(
        init=pythoncom.CoInitialize,
        uninit=pythoncom.CoUninitialize,
        pump=pythoncom.PumpWaitingMessages,
        clock=clock,
        name="pw-com-probe",
    )
    worker.start()

    def _probe_on_sta() -> ProbeReport:
        entries: list[ProbeEntry] = []
        app: Any = None
        preexisting = False
        created_pres: Any = None
        opened_pres: Any = None
        ssw: Any = None
        version = "unknown"
        cleanup_status = "none"

        def add_entry(
            name: str,
            status: str,
            *,
            observed: str = "",
            exc: str = "",
            cap: str = "",
        ) -> None:
            entries.append(
                ProbeEntry(
                    name=name,
                    basis="doc",
                    status=status,
                    exception=exc,
                    observed=observed,
                    capability=cap,
                )
            )

        try:
            try:
                app = win32com.client.GetActiveObject("PowerPoint.Application")
                preexisting = True
            except Exception:
                preexisting = False
                app = win32com.client.DispatchEx("PowerPoint.Application")

            version = str(getattr(app, "Version", "unknown"))
            add_entry(
                "PowerPoint.Application attach/launch",
                "verified",
                observed=f"version={version}, preexisting={preexisting}",
                cap=CapabilityName.NATIVE_RENDERING.value,
            )

            if not preexisting:
                try:
                    app.DisplayAlerts = 1  # ppAlertsNone
                    app.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
                    add_entry(
                        "DisplayAlerts & AutomationSecurity",
                        "verified",
                        observed="ppAlertsNone=1, ForceDisable=3",
                    )
                except Exception as exc:
                    add_entry("DisplayAlerts & AutomationSecurity", "failed", exc=repr(exc))

            # Build temporary 2-slide animated deck if not already cached
            if not deck_path.is_file():
                created_pres = app.Presentations.Add(False)
                s1 = created_pres.Slides.Add(1, 12)
                shp1 = s1.Shapes.AddTextbox(1, 50, 50, 300, 50)
                shp1.TextFrame.TextRange.Text = "Probe Build 1"
                shp2 = s1.Shapes.AddTextbox(1, 50, 120, 300, 50)
                shp2.TextFrame.TextRange.Text = "Probe Build 2"
                s1.TimeLine.MainSequence.AddEffect(shp1, 1, 0, 1)
                s1.TimeLine.MainSequence.AddEffect(shp2, 1, 0, 1)
                try:
                    s1.NotesPage.Shapes.Placeholders(2).TextFrame.TextRange.Text = "Probe note"
                except Exception as exc:
                    logger.debug("Probe notes authoring skipped: %s", exc)
                s2 = created_pres.Slides.Add(2, 12)
                shp3 = s2.Shapes.AddTextbox(1, 50, 50, 300, 50)
                shp3.TextFrame.TextRange.Text = "Probe Slide 2"
                created_pres.SaveAs(str(deck_path))
                _safe_close_presentation(created_pres)
                created_pres = None

            opened_pres = app.Presentations.Open(str(deck_path), True, False, False)
            add_entry(
                "Presentations.Open(ReadOnly=True, WithWindow=False)",
                "verified",
                observed=f"slides={opened_pres.Slides.Count}",
            )

            # Thumbnail export + static export capability
            try:
                if thumb_path.exists():
                    thumb_path.unlink()
                opened_pres.Slides(1).Export(str(thumb_path), "PNG", 320, 180)
                ok_png = thumb_path.is_file() and thumb_path.stat().st_size > 0
                add_entry(
                    "Slide.Export PNG",
                    "verified" if ok_png else "failed",
                    observed=f"bytes={thumb_path.stat().st_size if ok_png else 0}",
                    cap=CapabilityName.SLIDE_THUMBNAILS.value,
                )
                add_entry(
                    "Static slide export",
                    "verified" if ok_png else "failed",
                    observed="PNG export available",
                    cap=CapabilityName.STATIC_EXPORT.value,
                )
            except Exception as exc:
                add_entry("Slide.Export PNG", "failed", exc=repr(exc), cap=CapabilityName.SLIDE_THUMBNAILS.value)
                add_entry("Static slide export", "failed", exc=repr(exc), cap=CapabilityName.STATIC_EXPORT.value)

            # Speaker notes
            try:
                note_txt = str(
                    opened_pres.Slides(1).NotesPage.Shapes.Placeholders(2).TextFrame.TextRange.Text
                )
                add_entry(
                    "Slide.NotesPage speaker notes",
                    "verified",
                    observed=f"len={len(note_txt)}",
                    cap=CapabilityName.SPEAKER_NOTES.value,
                )
            except Exception as exc:
                add_entry(
                    "Slide.NotesPage speaker notes",
                    "failed",
                    exc=repr(exc),
                    cap=CapabilityName.SPEAKER_NOTES.value,
                )

            sss = opened_pres.SlideShowSettings
            sss.ShowType = 2  # ppShowTypeWindow
            sss.LoopUntilStopped = False
            sss.AdvanceMode = 1  # ppSlideShowManualAdvance
            try:
                sss.ShowPresenterView = False
            except Exception as exc:
                logger.debug("ShowPresenterView unsupported: %s", exc)

            before_hwnds = snapshot_visible_hwnds()
            ssw = sss.Run()
            waiter.wait(0.25)
            pythoncom.PumpWaitingMessages()

            hwnd: Optional[int] = None
            try:
                hwnd = int(_com_get(ssw, "HWND", pythoncom, win32com.client))
            except Exception:
                hwnd = find_slideshow_hwnd(before_hwnds, deck_name=deck_path.name)

            if hwnd:
                add_entry(
                    "Windowed SlideShow + HWND discovery",
                    "verified",
                    observed=f"HWND={hwnd}",
                    cap=CapabilityName.EXTERNAL_WINDOW.value,
                )
                moved = place_aligned_window(hwnd, 100, 100, 640, 360)
                add_entry(
                    "Win32 SetWindowPos alignment",
                    "verified" if moved else "failed",
                    observed=f"moved={moved}",
                    cap=CapabilityName.MULTI_MONITOR.value,
                )
            else:
                add_entry(
                    "Windowed SlideShow + HWND discovery",
                    "failed",
                    exc="Could not discover slideshow HWND",
                    cap=CapabilityName.EXTERNAL_WINDOW.value,
                )

            view = _com_get(ssw, "View", pythoncom, win32com.client)
            cc = int(_com_call(view, "GetClickCount", pythoncom, win32com.client))
            ci = int(_com_call(view, "GetClickIndex", pythoncom, win32com.client))
            add_entry(
                "GetClickCount / GetClickIndex",
                "verified",
                observed=f"click={ci}/{cc}",
                cap=CapabilityName.STEP_COUNT.value,
            )

            view.Next()
            waiter.wait(0.10)
            ci_after = int(_com_call(view, "GetClickIndex", pythoncom, win32com.client))
            add_entry(
                "SlideShowView.Next build advance",
                "verified" if ci_after == 1 else "failed",
                observed=f"click_after_next={ci_after}",
                cap=CapabilityName.ANIMATION_STEP_FORWARD.value,
            )

            view.Previous()
            waiter.wait(0.10)
            ci_prev = int(_com_call(view, "GetClickIndex", pythoncom, win32com.client))
            add_entry(
                "SlideShowView.Previous build reverse",
                "verified" if ci_prev == 0 else "failed",
                observed=f"click_after_prev={ci_prev}",
                cap=CapabilityName.ANIMATION_STEP_BACKWARD.value,
            )

            view.GotoSlide(2)
            waiter.wait(0.10)
            pos2 = int(_com_get(view, "CurrentShowPosition", pythoncom, win32com.client))
            add_entry(
                "SlideShowView.GotoSlide",
                "verified" if pos2 == 2 else "failed",
                observed=f"slide={pos2}",
                cap=CapabilityName.SLIDE_SELECTION.value,
            )

            try:
                view.State = 3  # ppSlideShowBlackScreen
                st_b = int(_com_get(view, "State", pythoncom, win32com.client))
                view.State = 1  # ppSlideShowRunning
                add_entry(
                    "SlideShowView.State blank screen",
                    "verified" if st_b == 3 else "failed",
                    observed=f"state={st_b}",
                    cap=CapabilityName.BLANK_SCREEN.value,
                )
            except Exception as exc:
                add_entry(
                    "SlideShowView.State blank screen",
                    "failed",
                    exc=repr(exc),
                    cap=CapabilityName.BLANK_SCREEN.value,
                )

            view.Exit()
            ssw = None
            waiter.wait(0.10)
            _safe_close_presentation(opened_pres)
            opened_pres = None

            if not preexisting and app.Presentations.Count == 0:
                app.Quit()
                cleanup_status = "closed_probe_deck_and_quit_owned_instance"
            else:
                cleanup_status = "closed_probe_deck_preserved_user_instance"

        except Exception as exc:
            add_entry(
                "Probe execution",
                "failed",
                exc=repr(exc),
                cap=CapabilityName.NATIVE_RENDERING.value,
            )
            cleanup_status = f"error_cleanup:{type(exc).__name__}"
        finally:
            if ssw is not None:
                try:
                    _com_get(ssw, "View", pythoncom, win32com.client).Exit()
                except Exception as exc:
                    logger.debug("Cleanup Exit failed: %s", exc)
            _safe_close_presentation(created_pres)
            _safe_close_presentation(opened_pres)
            if app is not None and not preexisting:
                try:
                    if app.Presentations.Count == 0:
                        app.Quit()
                except Exception as exc:
                    logger.debug("Cleanup Quit failed: %s", exc)

        return ProbeReport(
            machine=machine,
            powerpoint_version=version,
            timestamp_utc=ts,
            entries=tuple(entries),
            fixtures_run=(deck_path.name,),
            cleanup_result=cleanup_status,
        )

    try:
        return worker.call(_probe_on_sta, timeout_s=timeout_s, op="capability_probe")
    finally:
        worker.stop(join_timeout_s=3.0)
