from __future__ import annotations

import argparse
import logging
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from PySide6.QtCore import QCoreApplication, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QImage, QPainter
from PySide6.QtWidgets import QApplication, QMessageBox

from application.workspace_controller import (
    WorkspaceController,
    WorkspacePaths,
    default_workspace_paths,
)
from contracts.errors import ErrorInfo
from core.crash_hook import install_crash_hook
from core.logging_config import configure_logging
from theme.icons import IconProvider
from theme.palette import ThemeManager
from theme.tokens import ThemeTokens
from ui.display_manager import DisplayManager
from ui.main_window import MainWindow
from ui.qt_adapters import QtScheduler, gui_dispatcher

logger = logging.getLogger(__name__)


class SystemClock:
    """Production Clock adapter backed by time.monotonic() and UTC wall clock."""

    def monotonic(self) -> float:
        return time.monotonic()

    def utc_now(self) -> datetime:
        return datetime.now(timezone.utc)


def resolve_resource_root() -> Path:
    """Locate bundled resource root in both source checkout and PyInstaller frozen builds."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent


def make_qtpdf_page_renderer() -> Optional[Callable[[Path, int, int, int, Path], Path]]:
    """Create a QtPdf-backed PDF page -> PNG renderer if PySide6.QtPdf is installed.

    The signature matches ``static_backend.PdfPageRenderer``:
    ``(pdf_path, page_zero_based, width_px, height_px, dest_png) -> dest_png``.
    The page keeps its own aspect ratio inside the requested box; failures raise
    ``ValidationError`` so the caller can explain them instead of swallowing a TypeError.
    """
    try:
        from PySide6.QtPdf import QPdfDocument, QPdfDocumentRenderOptions  # noqa: F401
    except ImportError:
        return None

    from contracts.errors import ValidationError

    def _render_page(
        pdf_path: Path,
        page_zero_based: int,
        width_px: int,
        height_px: int,
        dest_png: Path,
    ) -> Path:
        doc = QPdfDocument(None)
        err = doc.load(str(pdf_path))
        if err != QPdfDocument.Error.None_ or page_zero_based < 0 or page_zero_based >= doc.pageCount():
            doc.close()
            raise ValidationError(
                "PDF_PAGE_UNAVAILABLE",
                f"Slide {page_zero_based + 1} could not be read from the converted PDF.",
            )
        pt_size = doc.pagePointSize(page_zero_based)
        aspect = (pt_size.height() / pt_size.width()) if pt_size.width() > 0 else (9.0 / 16.0)
        w = max(1, int(width_px))
        h = max(1, round(w * aspect))
        if height_px > 0 and h > height_px:
            h = max(1, int(height_px))
            w = max(1, round(h / aspect)) if aspect > 0 else w
        img = doc.render(page_zero_based, QSize(w, h))
        doc.close()
        if img.isNull():
            raise ValidationError("PDF_RENDER_FAILED", f"Slide {page_zero_based + 1} could not be rendered.")
        bg = QImage(img.size(), QImage.Format.Format_RGB32)
        bg.fill(QColor(255, 255, 255))
        painter = QPainter(bg)
        painter.drawImage(0, 0, img)
        painter.end()
        dest_png.parent.mkdir(parents=True, exist_ok=True)
        if not bg.save(str(dest_png), "PNG"):
            raise ValidationError("PDF_RENDER_FAILED", f"Slide {page_zero_based + 1} could not be saved.")
        return dest_png

    return _render_page


@dataclass
class BootstrappedApp:
    """Container holding live application objects for execution or UI testing."""

    app: QApplication
    window: MainWindow
    controller: WorkspaceController
    theme_manager: ThemeManager
    display_manager: DisplayManager
    scheduler: QtScheduler
    uninstall_crash_hook: Callable[[], None]
    startup_notice: Optional[str] = None


def _configure_startup_logging(paths: WorkspacePaths) -> tuple[WorkspacePaths, Optional[str]]:
    """Keep startup usable when the standard per-user log folder is unavailable."""
    try:
        log_path = configure_logging(paths.log_dir, level="info")
        return replace(paths, log_dir=log_path.parent), None
    except OSError:
        fallback_dir = Path(tempfile.gettempdir()) / "ReplSlide" / "logs"
        if fallback_dir.absolute() != paths.log_dir.absolute():
            try:
                log_path = configure_logging(fallback_dir, level="info")
            except OSError:
                pass
            else:
                logger.warning(
                    "The normal app log folder is unavailable; using temporary logs for this session."
                )
                return (
                    replace(paths, log_dir=log_path.parent),
                    "Using temporary logs for this session because the normal log folder is unavailable.",
                )

        # Logging is useful, but a filesystem problem must not prevent the UI from opening.
        root_logger = logging.getLogger()
        root_logger.setLevel(logging.INFO)
        if not root_logger.handlers:
            root_logger.addHandler(logging.NullHandler())
        logger.warning("File logging is unavailable; continuing without log files for this session.")
        return paths, "Log files are unavailable for this session."


def _apply_logging_settings(controller: "WorkspaceController", paths: WorkspacePaths) -> None:
    """Re-apply the Advanced & Privacy log settings once the settings store is loaded."""
    try:
        level = str(controller.settings.get("advanced.log_level") or "info")
        keep = int(controller.settings.get("advanced.log_retention_files") or 5)
        size_mb = int(controller.settings.get("advanced.log_max_mb") or 2)
        configure_logging(paths.log_dir, level=level, max_bytes=size_mb * 1024 * 1024, backups=keep)
    except Exception as exc:
        logger.warning("Could not apply log settings: %s", exc)


def parse_cli_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    """Parse supported CLI flags (--demo=<scenario>, --safe, [project_path])."""
    parser = argparse.ArgumentParser(
        prog="ReplSlide",
        description="Native Windows classroom IDE & live presentation workspace.",
    )
    parser.add_argument(
        "project_path",
        nargs="?",
        default=None,
        help="Optional path to a ReplSlide project directory to open at startup.",
    )
    parser.add_argument(
        "--safe",
        action="store_true",
        help="Start in Safe Mode (disables PowerPoint COM automation and extensions).",
    )
    parser.add_argument(
        "--demo",
        default=None,
        metavar="SCENARIO",
        help="Launch a deterministic sample UI scenario (e.g. all_ok, no_powerpoint, compile_error).",
    )
    return parser.parse_args(list(argv) if argv is not None else sys.argv[1:])


def crash_recovery_note(saved: Optional[bool]) -> str:
    """The sentence the crash dialog adds about unsaved work: only what is actually true."""
    if saved is True:
        return ("Your unsaved work was copied to the recovery folder; ReplSlide will offer it "
                "back when you open the project again.")
    if saved is False:
        return ("ReplSlide could not copy your unsaved work to the recovery folder. "
                "If the window still responds, save your files now with Ctrl+S.")
    return "If the window still responds, save your work now with Ctrl+S."


def _detect_system_dark() -> bool:
    try:
        hints = QGuiApplication.styleHints()
        scheme = hints.colorScheme()
        return scheme == Qt.ColorScheme.Dark
    except Exception:
        return False


def create_application(
    argv: Optional[Sequence[str]] = None,
    *,
    paths: Optional[WorkspacePaths] = None,
    run_com_probe: bool = False,
) -> BootstrappedApp:
    """Wire logging, crash hook, tokens, services, and MainWindow."""
    ns = parse_cli_args(argv)
    ws_paths = paths or default_workspace_paths()
    ws_paths, startup_notice = _configure_startup_logging(ws_paths)

    existing = QApplication.instance()
    # The live PowerPoint box is a real Windows sub-window. By default Qt then makes every widget
    # beside it one too, and paints the see-through ink layer in the wrong place (a second slide).
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_DontCreateNativeWidgetSiblings, True)
    qapp = existing if isinstance(existing, QApplication) else QApplication(sys.argv[:1])
    qapp.setApplicationName("ReplSlide")
    qapp.setOrganizationName("ReplSlide")

    crash_flush: list[Callable[[], Optional[bool]]] = []  # filled once the controller exists

    def _on_unhandled_crash(info: ErrorInfo, redacted_tb: str) -> None:
        logger.critical("Crash hook invoked: %s\n%s", info.code, redacted_tb)
        saved: Optional[bool] = None
        # Flush only on the GUI thread: the buffers live in Qt editors.
        if crash_flush and threading.current_thread() is threading.main_thread():
            try:
                saved = crash_flush[0]()
            except Exception:
                saved = False
        try:
            QMessageBox.critical(
                None,
                "ReplSlide — Unexpected Error",
                f"{info.safe_message} {crash_recovery_note(saved)}\n\nError code: {info.code}",
            )
        except Exception as exc:
            logger.debug("Could not display crash QMessageBox: %s", exc)

    uninstall_hook = install_crash_hook(_on_unhandled_crash)

    res_root = resolve_resource_root()
    app_icon = res_root / "resources" / "app.ico"
    if app_icon.is_file():
        qapp.setWindowIcon(QIcon(str(app_icon)))
    tokens = ThemeTokens.load(res_root / "design" / "design_tokens.json")
    icons = IconProvider(res_root / "resources" / "icons")
    notices_path = res_root / "THIRD_PARTY_NOTICES.md"
    notices_text = (
        notices_path.read_text(encoding="utf-8", errors="replace")
        if notices_path.is_file()
        else ""
    )

    display_mgr = DisplayManager(qapp)
    theme_mgr = ThemeManager(
        qapp,
        tokens,
        high_contrast=lambda: display_mgr.high_contrast,
        system_dark=_detect_system_dark,
    )

    clock = SystemClock()
    scheduler = QtScheduler(qapp)
    dispatch = gui_dispatcher()

    demo_obj: Optional[Any] = None
    if ns.demo:
        from application.demo_scenarios import demo_state

        demo_obj = demo_state(str(ns.demo))

    controller = WorkspaceController(
        clock=clock,
        scheduler=scheduler,
        paths=ws_paths,
        safe_mode=bool(ns.safe or ns.demo),
        gui_dispatch=dispatch,
        pdf_renderer=make_qtpdf_page_renderer(),
    )
    crash_flush.append(controller.flush_recovery_snapshots)

    if demo_obj is None:
        controller.probe_environment(run_com_probe=run_com_probe)
        # P3-31: show the cached maths tools at once, then re-check them in the background.
        if not ns.safe and controller.settings.get("general.detect_math_tools"):
            controller.refresh_math_tools()
    _apply_logging_settings(controller, ws_paths)

    window = MainWindow(
        controller=controller,
        theme_manager=theme_mgr,
        tokens=tokens,
        display_manager=display_mgr,
        icons=icons,
        clock=clock,
        scheduler=scheduler,
        demo_scenario=ns.demo,
        demo_state=demo_obj,
        third_party_notices=notices_text,
    )

    if demo_obj is None:
        window.restore_window_placement()
    if demo_obj is None and ns.project_path:
        proj_candidate = Path(ns.project_path).expanduser().resolve()
        if proj_candidate.is_dir():
            window._open_project_folder(proj_candidate)
    elif demo_obj is None and bool(controller.settings.get("general.open_last_project")):
        for entry in controller.recent_projects():
            last = Path(entry.path)
            if not entry.missing and last.is_dir():
                try:
                    window._open_project_folder(last)
                except Exception as exc:  # the start screen is a fine fallback
                    logger.warning("Could not reopen the last project: %s", exc)
                break

    return BootstrappedApp(
        app=qapp,
        window=window,
        controller=controller,
        theme_manager=theme_mgr,
        display_manager=display_mgr,
        scheduler=scheduler,
        uninstall_crash_hook=uninstall_hook,
        startup_notice=startup_notice,
    )
