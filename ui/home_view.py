from __future__ import annotations

from typing import Optional, Sequence

from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QFont, QKeyEvent, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from contracts.view_states import EnvironmentViewState, MathToolsViewState
from core.recents import RecentEntry
from theme.icons import IconProvider
from theme.tokens import ThemeTokens
from ui import chrome
from ui.studio_art import BrandEmblemWidget, fallback_colors, is_dark_colors, paint_studio_backdrop


def _middle_truncate(text: str, max_chars: int = 44) -> str:
    if len(text) <= max_chars:
        return text
    half = (max_chars - 3) // 2
    return f"{text[:half]}...{text[-half:]}"


class _ActionTile(QPushButton):
    """Studio start tile: tinted icon squircle, title, subtle arrow, and calm description."""

    def __init__(self, icon: str, title: str, desc: str, parent: QWidget, *, primary: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("actionTilePrimary" if primary else "actionTile")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(82)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(14)

        self.icon_btn = QToolButton(self)
        self.icon_btn.setObjectName("tileIcon")
        self.icon_btn.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.icon_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        chrome.bind_icon(self.icon_btn, icon, role="accent", size=20)
        lay.addWidget(self.icon_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(6)
        self.lbl_title = QLabel(title, self)
        self.lbl_title.setObjectName("tileTitle")
        self.lbl_arrow = QLabel("↗", self)
        self.lbl_arrow.setObjectName("mutedLabel")
        title_row.addWidget(self.lbl_title, 1)
        title_row.addWidget(self.lbl_arrow, 0, Qt.AlignmentFlag.AlignRight)

        self.lbl_desc = QLabel(desc, self)
        self.lbl_desc.setObjectName("tileDesc")
        self.lbl_desc.setWordWrap(True)
        for lbl in (self.lbl_title, self.lbl_arrow, self.lbl_desc):
            lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        text_col.addLayout(title_row)
        text_col.addWidget(self.lbl_desc)
        lay.addLayout(text_col, 1)

    def text(self) -> str:  # noqa: D401 - keep QPushButton-like text() for accessibility/tests
        return self.lbl_title.text()


class _ReadinessRow(QWidget):
    """Compact status icon + tool name + muted detail line."""

    def __init__(self, title: str, parent: QWidget) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(10)
        self.lbl_icon = QLabel(self)
        self.lbl_icon.setFixedSize(18, 18)
        lay.addWidget(self.lbl_icon, 0, Qt.AlignmentFlag.AlignTop)

        col = QVBoxLayout()
        col.setSpacing(1)
        col.setContentsMargins(0, 0, 0, 0)
        self.lbl_title = QLabel(title, self)
        self.lbl_title.setObjectName("fieldLabel")
        self.lbl_detail = QLabel("Checking…", self)
        self.lbl_detail.setObjectName("captionLabel")
        self.lbl_detail.setWordWrap(True)
        col.addWidget(self.lbl_title)
        col.addWidget(self.lbl_detail)
        lay.addLayout(col, 1)
        self._status = "pending"

    def set_status(self, status: str, text: str, icons: Optional[IconProvider], colors: dict[str, str]) -> None:
        self._status = status
        self.lbl_detail.setText(text)
        self.refresh_icon(icons, colors)

    def refresh_icon(self, icons: Optional[IconProvider], colors: dict[str, str]) -> None:
        if icons is None or not colors:
            return
        name, key = {
            "ok": ("check", "success"),
            "missing": ("x-circle", "error"),
            "optional": ("circle", "text-muted"),
        }.get(self._status, ("clock", "text-muted"))
        self.lbl_icon.setPixmap(icons.pixmap(name, colors.get(key, colors.get("text", "")), 18, self.devicePixelRatioF()))


class _HomeHeroCanvas(QWidget):
    """Atmospheric studio canvas hosting the centered hero, tiles, readiness, and shortcuts."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._colors = fallback_colors()
        self._is_dark = True

    def set_colors(self, colors: dict[str, str]) -> None:
        merged = fallback_colors()
        merged.update(colors)
        self._colors = merged
        self._is_dark = is_dark_colors(merged)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        paint_studio_backdrop(
            painter,
            QRectF(self.rect()),
            self._colors,
            is_dark=self._is_dark,
            variant="home",
        )
        painter.end()


class HomeView(QWidget):
    """Studio sidebar + atmospheric centered hero canvas for Home onboarding."""

    new_project_requested = Signal()
    open_project_requested = Signal()
    import_archive_requested = Signal()
    sample_project_requested = Signal()
    recent_opened = Signal(str)
    recent_removed = Signal(str)
    reprobe_requested = Signal()
    env_details_requested = Signal()
    preflight_requested = Signal()  # P1-4
    settings_requested = Signal()
    extensions_requested = Signal()
    help_requested = Signal()
    about_requested = Signal()

    def __init__(
        self,
        tokens: ThemeTokens,
        icons: Optional[IconProvider] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("homeView")
        self.setAccessibleName("Home screen")
        self._tokens = tokens
        self._icons = icons
        self._colors: dict[str, str] = {}

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- Left Studio Sidebar: Brand + Quick CTA + Recents + Utility Nav
        sidebar = QFrame(self)
        sidebar.setObjectName("studioSidebar")
        sidebar.setFixedWidth(256)
        sb = QVBoxLayout(sidebar)
        sb.setContentsMargins(16, 18, 16, 14)
        sb.setSpacing(12)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        self._sidebar_emblem = BrandEmblemWidget(26, sidebar)
        brand_txt = QLabel("ReplSlide", sidebar)
        brand_txt.setObjectName("fieldLabel")
        brand_row.addWidget(self._sidebar_emblem, 0, Qt.AlignmentFlag.AlignVCenter)
        brand_row.addWidget(brand_txt, 1, Qt.AlignmentFlag.AlignVCenter)
        sb.addLayout(brand_row)

        self._btn_sidebar_new = QPushButton("New Project…", sidebar)
        self._btn_sidebar_new.setObjectName("primaryButton")
        self._btn_sidebar_new.setMinimumHeight(36)
        self._btn_sidebar_new.setCursor(Qt.CursorShape.PointingHandCursor)
        chrome.decorate(self._btn_sidebar_new, "file-plus", role="on-accent")
        self._btn_sidebar_new.clicked.connect(self.new_project_requested.emit)
        sb.addWidget(self._btn_sidebar_new)

        recents_hdr_row = QHBoxLayout()
        recents_hdr_row.setContentsMargins(2, 4, 0, 0)
        recents_hdr = QLabel("RECENT PROJECTS", sidebar)
        recents_hdr.setObjectName("crumbSection")
        self.btn_remove_recent = QPushButton("", sidebar)
        self.btn_remove_recent.setObjectName("ghostButton")
        self.btn_remove_recent.setToolTip("Remove the selected project from this list (Delete)")
        self.btn_remove_recent.setAccessibleName("Remove selected recent project")
        self.btn_remove_recent.setMinimumWidth(28)
        self.btn_remove_recent.clicked.connect(self._remove_selected_recent)
        chrome.decorate(self.btn_remove_recent, "x", size=14)
        recents_hdr_row.addWidget(recents_hdr, 1)
        recents_hdr_row.addWidget(self.btn_remove_recent)
        sb.addLayout(recents_hdr_row)

        self.recents_list = QListWidget(sidebar)
        self.recents_list.setAccessibleName("Recent projects list")
        self.recents_list.setObjectName("recentsList")
        # itemActivated already covers double-click and Enter; also connecting
        # itemDoubleClicked opened the project twice and crashed on the second call.
        self.recents_list.itemActivated.connect(self._open_recent_item)
        self.recents_list.installEventFilter(self)
        self.recents_list.setSpacing(2)
        sb.addWidget(self.recents_list, 1)

        self.empty_recents_lbl = QLabel(
            "No recent projects yet.\nStart a new lecture or try the sample lesson.",
            sidebar,
        )
        self.empty_recents_lbl.setObjectName("captionLabel")
        self.empty_recents_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_recents_lbl.setWordWrap(True)
        self.empty_recents_lbl.setMinimumHeight(90)
        sb.addWidget(self.empty_recents_lbl, 1)

        sep = QFrame(sidebar)
        sep.setObjectName("hairline")
        sb.addWidget(sep)

        nav_col = QVBoxLayout()
        nav_col.setSpacing(3)
        self.btn_settings = QPushButton("Settings", sidebar)
        self.btn_settings.setToolTip("Settings (Ctrl+,)")
        self.btn_settings.clicked.connect(self.settings_requested.emit)
        self.btn_extensions = QPushButton("Classroom extensions", sidebar)
        self.btn_extensions.clicked.connect(self.extensions_requested.emit)
        self.btn_help = QPushButton("Shortcuts && help", sidebar)
        self.btn_help.setToolTip("Shortcuts & Help (F1)")
        self.btn_help.clicked.connect(self.help_requested.emit)
        self.btn_about = QPushButton("About && licences", sidebar)
        self.btn_about.clicked.connect(self.about_requested.emit)
        for btn, icon in (
            (self.btn_settings, "settings"),
            (self.btn_extensions, "puzzle"),
            (self.btn_help, "keyboard"),
            (self.btn_about, "info"),
        ):
            btn.setObjectName("sidebarNavButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            chrome.decorate(btn, icon)
            nav_col.addWidget(btn)
        sb.addLayout(nav_col)
        root.addWidget(sidebar)

        # ---- Right Atmospheric Hero Canvas
        self.hero_canvas = _HomeHeroCanvas(self)
        canvas_lay = QHBoxLayout(self.hero_canvas)
        canvas_lay.setContentsMargins(28, 16, 28, 14)

        center_wrap = QWidget(self.hero_canvas)
        center_wrap.setMaximumWidth(780)
        center_wrap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        outer = QVBoxLayout(center_wrap)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(16)
        outer.addStretch(1)

        # Hero emblem + eyebrow + title + subtitle
        header_box = QVBoxLayout()
        header_box.setSpacing(6)
        header_box.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._hero_emblem = BrandEmblemWidget(48, center_wrap)
        header_box.addWidget(self._hero_emblem, 0, Qt.AlignmentFlag.AlignHCenter)

        self.eyebrow_lbl = QLabel("OFFLINE CLASSROOM STUDIO", center_wrap)
        self.eyebrow_lbl.setObjectName("eyebrowPill")
        self.eyebrow_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header_box.addWidget(self.eyebrow_lbl, 0, Qt.AlignmentFlag.AlignHCenter)

        self.title_lbl = QLabel("ReplSlide", center_wrap)
        self.title_lbl.setObjectName("heroTitle")
        self.title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_font = QFont(self.font())
        title_font.setPixelSize(tokens.font_px("home_title"))
        title_font.setWeight(QFont.Weight.DemiBold)
        self.title_lbl.setFont(title_font)

        self.subtitle_lbl = QLabel(
            "Teach live code and slides side by side — offline, fast, and dependable.",
            center_wrap,
        )
        self.subtitle_lbl.setObjectName("heroSubtitle")
        self.subtitle_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.subtitle_lbl.setWordWrap(True)
        header_box.addWidget(self.title_lbl)
        header_box.addWidget(self.subtitle_lbl)
        outer.addLayout(header_box)

        # 2x2 Action Tiles
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        self.btn_new = _ActionTile(
            "file-plus",
            "New Project…",
            "Start a lecture folder with code, slides and notes.",
            center_wrap,
            primary=True,
        )
        self.btn_new.setAccessibleName("New Project")
        self.btn_new.clicked.connect(self.new_project_requested.emit)
        self.btn_open = _ActionTile(
            "folder-open",
            "Open Project…",
            "Continue a lecture you prepared earlier.",
            center_wrap,
        )
        self.btn_open.setAccessibleName("Open Project")
        self.btn_open.clicked.connect(self.open_project_requested.emit)
        self.btn_sample = _ActionTile(
            "sparkles",
            "Try Sample Project",
            "Explore a ready-made sorting lecture.",
            center_wrap,
        )
        self.btn_sample.setAccessibleName("Try Sample Project")
        self.btn_sample.clicked.connect(self.sample_project_requested.emit)
        self.btn_import = _ActionTile(
            "download",
            "Import Project ZIP…",
            "Open a project a colleague shared.",
            center_wrap,
        )
        self.btn_import.setAccessibleName("Import Project Archive")
        self.btn_import.clicked.connect(self.import_archive_requested.emit)

        grid.addWidget(self.btn_new, 0, 0)
        grid.addWidget(self.btn_sample, 0, 1)
        grid.addWidget(self.btn_open, 1, 0)
        grid.addWidget(self.btn_import, 1, 1)
        outer.addLayout(grid)

        # Machine Readiness Card (2x2 compact rows)
        env_card = QFrame(center_wrap)
        env_card.setObjectName("cardSurface")
        env_layout = QVBoxLayout(env_card)
        env_layout.setContentsMargins(16, 12, 14, 12)
        env_layout.setSpacing(8)

        env_hdr_row = QHBoxLayout()
        env_hdr = QLabel("Machine readiness", env_card)
        env_hdr.setObjectName("sectionTitle")
        self.btn_env_details = QPushButton("Details", env_card)
        self.btn_env_details.setObjectName("ghostButton")
        self.btn_env_details.setAccessibleName("Environment details")
        self.btn_env_details.clicked.connect(self.env_details_requested.emit)
        chrome.decorate(self.btn_env_details, "info")
        self.btn_reprobe = QPushButton("Re-check", env_card)
        self.btn_reprobe.setObjectName("ghostButton")
        self.btn_reprobe.setToolTip("Look again for PowerPoint, Python, compilers, LibreOffice, R, LaTeX and maths libraries")
        self.btn_reprobe.setAccessibleName("Re-probe installed tools")
        self.btn_reprobe.clicked.connect(self.reprobe_requested.emit)
        chrome.decorate(self.btn_reprobe, "refresh")
        # P1-4: Rehearsal & Preflight from Home.
        self.btn_preflight = QPushButton("Preflight", env_card)
        self.btn_preflight.setObjectName("ghostButton")
        self.btn_preflight.setToolTip("Two-minute check before class: deck, displays, timer, toolchain")
        self.btn_preflight.setAccessibleName("Run rehearsal and preflight check")
        self.btn_preflight.clicked.connect(self.preflight_requested.emit)
        chrome.decorate(self.btn_preflight, "check")
        env_hdr_row.addWidget(env_hdr, 1)
        env_hdr_row.addWidget(self.btn_preflight)
        env_hdr_row.addWidget(self.btn_env_details)
        env_hdr_row.addWidget(self.btn_reprobe)
        env_layout.addLayout(env_hdr_row)

        env_grid = QGridLayout()
        env_grid.setHorizontalSpacing(16)
        env_grid.setVerticalSpacing(6)
        self._env_rows: dict[str, _ReadinessRow] = {}
        items = (
            ("ppt", "Microsoft PowerPoint", 0, 0),
            ("py", "Python interpreter", 0, 1),
            ("cc", "C / C++ compiler", 1, 0),
            ("lo", "LibreOffice PDF fallback", 1, 1),
            ("r", "R statistics", 2, 0),  # P3-31 maths tools
            ("tex", "LaTeX", 2, 1),
            ("mathpy", "Python maths libraries", 3, 0),
        )
        for key, title, r_idx, c_idx in items:
            row = _ReadinessRow(title, env_card)
            self._env_rows[key] = row
            env_grid.addWidget(row, r_idx, c_idx, 1, 2 if key == "mathpy" else 1)
        env_grid.setColumnStretch(0, 1)
        env_grid.setColumnStretch(1, 1)
        env_layout.addLayout(env_grid)

        self.lbl_ppt = self._env_rows["ppt"].lbl_detail
        self.lbl_py = self._env_rows["py"].lbl_detail
        self.lbl_cc = self._env_rows["cc"].lbl_detail
        self.lbl_lo = self._env_rows["lo"].lbl_detail
        outer.addWidget(env_card)

        # Compact Live Lecture Shortcuts Strip
        tips_row = QHBoxLayout()
        tips_row.setSpacing(10)
        tips_row.addStretch(1)
        for keys, what in (
            ("F5", "Slide show"),
            ("Alt+←/→", "Step slides"),
            ("Ctrl+F5", "Run code"),
            ("Ctrl+Shift+L", "Spotlight"),
            ("Ctrl+Shift+M", "Annotate"),
            ("F11", "Stage"),
        ):
            pair = QHBoxLayout()
            pair.setSpacing(5)
            k = QLabel(keys, center_wrap)
            k.setObjectName("kbd")
            d = QLabel(what, center_wrap)
            d.setObjectName("captionLabel")
            pair.addWidget(k)
            pair.addWidget(d)
            tips_row.addLayout(pair)
        tips_row.addStretch(1)
        outer.addLayout(tips_row)
        outer.addStretch(1)

        canvas_lay.addStretch(1)
        canvas_lay.addWidget(center_wrap, 1)
        canvas_lay.addStretch(1)
        root.addWidget(self.hero_canvas, 1)

    def set_colors(self, colors: dict[str, str]) -> None:
        self._colors = dict(colors)
        self.hero_canvas.set_colors(self._colors)
        self._sidebar_emblem.set_colors(self._colors)
        self._hero_emblem.set_colors(self._colors)
        for row in self._env_rows.values():
            row.refresh_icon(self._icons, self._colors)

    def set_recents(self, entries: Sequence[RecentEntry]) -> None:
        self.recents_list.clear()
        for entry in entries:
            status_tag = " [Missing]" if entry.missing else ""
            date_short = entry.last_opened_utc[:10] if entry.last_opened_utc else ""
            label = f"{entry.name}{status_tag}\n{_middle_truncate(entry.path, 34)}  ·  {date_short}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, entry.path)
            item.setToolTip(entry.path)
            self.recents_list.addItem(item)
        has_items = len(entries) > 0
        self.recents_list.setVisible(has_items)
        self.btn_remove_recent.setEnabled(has_items)
        self.empty_recents_lbl.setVisible(not has_items)

    def set_environment(self, env: EnvironmentViewState) -> None:
        ppt = (
            ("ok", f"Ready · v{env.powerpoint.version or 'detected'}")
            if env.powerpoint.found
            else ("optional", "Not installed — Outline mode ready")
        )
        py = (
            ("ok", f"{env.python.version} · {_middle_truncate(env.python.path, 30)}")
            if env.python.found
            else ("missing", "Not found — set in Settings → Run & Build")
        )
        cc = (
            ("ok", f"{env.c_compiler.name.upper()} · {env.c_compiler.version[:34]}")
            if env.c_compiler.found
            else ("optional", "Not found — add GCC/Clang/MSVC in Settings")
        )
        lo = (
            ("ok", f"Available ({env.libreoffice.version or 'soffice'})")
            if env.libreoffice.found
            else ("optional", "Optional · not installed")
        )
        for key, (status, text) in (("ppt", ppt), ("py", py), ("cc", cc), ("lo", lo)):
            self._env_rows[key].set_status(status, text, self._icons, self._colors)

    def set_math_tools(self, state: MathToolsViewState) -> None:
        """P3-31: R, LaTeX and the Python maths stack (probed in the background)."""
        hints = {
            "r": ("r", "Optional · not found (needed only for .R scripts)"),
            "latex": ("tex", "Optional · not found (MiKTeX or TeX Live)"),
            "pystack": ("mathpy", "Optional · NumPy/SciPy/matplotlib/pandas/SymPy not found"),
        }
        for key, (row_key, missing) in hints.items():
            row = self._env_rows[row_key]
            item = state.get(key)
            if item is None:
                row.set_status("pending", "Checking…" if state.probing else "Not checked yet", self._icons, self._colors)
            elif item.found:
                if key == "pystack":
                    text = f"{item.label} {item.version} · " + ", ".join(d.split()[0] for d in item.details)
                else:
                    text = f"{item.label} {item.version}".strip() + f" · {_middle_truncate(item.path, 30)}"
                row.set_status("ok", text, self._icons, self._colors)
            else:
                row.set_status("optional", missing, self._icons, self._colors)

    def _open_recent_item(self, item: Optional[QListWidgetItem]) -> None:
        # The list is rebuilt once a project opens, so a late signal can carry no item.
        if item is None:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(path, str) and path:
            self.recent_opened.emit(path)

    def _remove_selected_recent(self) -> None:
        item = self.recents_list.currentItem()
        if item is None:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(path, str) and path:
            self.recent_removed.emit(path)

    def eventFilter(self, watched, event) -> bool:
        if watched is self.recents_list and event.type() == QEvent.Type.KeyPress:
            if isinstance(event, QKeyEvent) and event.key() == Qt.Key.Key_Delete:
                self._remove_selected_recent()
                return True
        return super().eventFilter(watched, event)
