"""Token-driven Qt stylesheet for the ReplSlide desktop shell.

Every colour comes from the design-token mapping; all UI chrome typography uses
the bundled Google Sans family at 11-24 px while leaving code editors and
consoles untouched in their monospace stack.
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Mapping, Optional

_ICON_SOURCES: dict[str, str] = {
    # Small chrome glyphs used from QSS (tab close, combo arrow, checkbox tick, spin arrows).
    "close": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="2.2" stroke-linecap="round"><path d="M7 7l10 10M17 7L7 17"/></svg>',
    "chevron-down": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg>',
    "chevron-up": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 15l6-6 6 6"/></svg>',
    "check": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>',
    "dot": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="5" fill="{c}"/></svg>',
}


def chrome_icon_dir(colors: Mapping[str, str], mode: str, base: Optional[Path] = None) -> Path:
    """Write tinted chrome SVGs for this mode and return their folder (forward-slash safe)."""
    root = Path(base) if base is not None else Path(tempfile.gettempdir()) / "replslide_qss"
    folder = root / mode
    try:
        folder.mkdir(parents=True, exist_ok=True)
        tints = {
            "muted": colors.get("text-muted", ""),
            "text": colors.get("text", ""),
            "accent": colors.get("accent", ""),
            "on-accent": colors.get("on-accent", ""),
            "disabled": colors.get("text-disabled", ""),
            "warning": colors.get("warning", ""),
        }
        for name, template in _ICON_SOURCES.items():
            for tint, value in tints.items():
                if not value:
                    continue
                target = folder / f"{name}-{tint}.svg"
                payload = template.replace("{c}", value)
                try:
                    if not target.is_file() or target.read_text(encoding="utf-8") != payload:
                        target.write_text(payload, encoding="utf-8")
                except OSError:
                    continue
    except OSError:
        pass
    return folder


def _url(folder: Optional[Path], name: str) -> str:
    if folder is None:
        return "none"
    return 'url("' + (folder / f"{name}.svg").as_posix() + '")'


def build_qss(
    colors: Mapping[str, str],
    sizes: Mapping[str, int],
    *,
    touch: bool,
    icon_dir: Optional[Path],
    font_family: str = "Google Sans",
    body_px: int = 13,
) -> str:
    """Return the full colour stylesheet. ``sizes`` holds control/radius metrics in px."""
    def c(key: str, fallback: str = "text") -> str:
        return colors.get(key) or colors.get(fallback) or colors.get("text", "")

    h = sizes["control"]
    r_sm = sizes.get("radius_sm", 6)
    r = sizes.get("radius_md", sizes["radius"])
    rl = sizes["radius_large"]
    r_xl = sizes.get("radius_xl", 16)
    tab_h = sizes["tab"]
    pad_x = 14 if touch else 11
    u = lambda name: _url(icon_dir, name)  # noqa: E731
    body = max(12, min(16, int(body_px)))
    caption = max(11, body - 2)
    sub = max(12, body - 1)
    section = min(16, body + 2)
    dialog_title = min(18, body + 3)
    heading = min(22, body + 7)
    greeting = min(26, body + 11)
    font_decl = f'font-family: "{font_family}", "Inter", sans-serif;'
    chrome_bg = c("chrome-bg", "surface-sunken")
    hover_bg = c("surface-hover", "surface-elevated")
    active_bg = c("surface-active", "accent-subtle")

    return f"""
/* ---------- Base typography & layered surfaces ---------- */
QMainWindow, QDialog, QLabel, QPushButton, QToolButton, QMenuBar, QMenu,
QTabBar, QComboBox, QSpinBox, QDoubleSpinBox, QCheckBox, QRadioButton,
QGroupBox, QStatusBar, QToolTip, QListWidget, QListView, QTreeView,
QTableView, QHeaderView, QLineEdit {{
    {font_decl}
    font-size: {body}px;
}}
QLineEdit#programInput {{
    font-family: "Cascadia Mono", "Cascadia Code", "JetBrains Mono", "Consolas", monospace;
}}
QMainWindow {{ background: {chrome_bg}; color: {c('text')}; }}
QDialog {{ background: {c('bg')}; color: {c('text')}; }}
QWidget#homeView {{ background: {chrome_bg}; }}
QWidget#workspacePage {{ background: {c('bg')}; }}
QWidget#workbenchPane {{ background: {c('ed-bg')}; }}
QWidget#stagePane {{ background: {c('surface')}; }}
QWidget#bottomPanel {{ background: {c('surface')}; }}
QFrame#chromeBar, QFrame#commandRow {{ background: {chrome_bg}; border: none; }}
QFrame#activityRail {{ background: {chrome_bg}; border: none; }}
QFrame#studioSidebar {{ background: {c('surface-sunken')}; border: none; border-right: 1px solid {c('border')}; }}
QFrame#explorerSidebar {{ background: {c('surface-sunken')}; border: none; border-right: 1px solid {c('border')}; }}
QFrame#onboardingFormPane {{ background: {c('bg')}; border: none; border-left: 1px solid {c('border')}; }}
QFrame#ribbonCard {{
    background: {c('surface-elevated')};
    border: 1px solid {c('border')};
    border-radius: {rl}px;
}}
QFrame#studioPopover {{
    background: {c('surface-elevated')};
    border: 1px solid {c('border')};
    border-radius: {rl}px;
}}
QLabel {{ background: transparent; color: {c('text')}; }}
QLabel:disabled {{ color: {c('text-disabled')}; }}

/* ---------- Menus & Shared Popovers ---------- */
QMenuBar {{ background: {chrome_bg}; color: {c('text')}; border: none; border-bottom: 1px solid {c('border')}; padding: 2px 8px; font-size: {sub}px; }}
QMenuBar::item {{ background: transparent; padding: 4px 10px; border-radius: {r_sm}px; }}
QMenuBar::item:selected, QMenuBar::item:pressed {{ background: {hover_bg}; color: {c('text')}; }}
QMenu {{
    background: {c('surface-elevated')};
    color: {c('text')};
    border: 1px solid {c('border')};
    border-radius: {rl}px;
    padding: 6px;
    font-size: {sub}px;
}}
QMenu::item {{
    padding: 6px 28px 6px 32px;
    min-height: 22px;
    border-radius: {r_sm}px;
    background: transparent;
}}
QMenu::item:selected {{ background: {hover_bg}; color: {c('text')}; }}
QMenu::item:disabled {{ color: {c('text-disabled')}; }}
QMenu::icon {{ left: 8px; }}
QMenu::separator {{ height: 1px; background: {c('border')}; margin: 5px 8px; }}
QMenu::indicator {{ width: 14px; height: 14px; left: 8px; }}
QMenu::indicator:checked {{ image: {u('check-accent')}; }}
QMenu::right-arrow {{ width: 10px; height: 10px; right: 8px; }}

/* ---------- Buttons ---------- */
QPushButton {{
    min-height: {h}px; padding: 0 {pad_x + 2}px; border-radius: {r}px;
    color: {c('text')}; background: {c('surface-elevated')}; border: 1px solid {c('border')};
    font-weight: 500;
}}
QPushButton:hover {{ background: {hover_bg}; border-color: {c('border-strong')}; }}
QPushButton:pressed {{ background: {active_bg}; border-color: {c('accent')}; }}
QPushButton:checked {{ color: {c('accent')}; background: {c('accent-subtle')}; border: 1px solid {c('accent')}; }}
QPushButton:disabled {{ color: {c('text-disabled')}; background: {c('surface')}; border-color: {c('border')}; }}
QDialog QPushButton:default {{ color: {c('on-accent')}; background: {c('accent')}; border: 1px solid {c('accent')}; }}
QDialog QPushButton:default:hover {{ background: {c('accent-hover')}; border-color: {c('accent-hover')}; }}
QDialog QPushButton:default:disabled {{ color: {c('text-disabled')}; background: {c('surface-sunken')}; border-color: {c('border')}; }}
QPushButton::menu-indicator {{ image: {u('chevron-down-muted')}; subcontrol-position: right center; width: 10px; right: 8px; }}
QPushButton#primaryButton {{ color: {c('on-accent')}; background: {c('accent')}; border: 1px solid {c('accent')}; font-weight: 600; border-radius: {r}px; }}
QPushButton#primaryButton:hover {{ background: {c('accent-hover')}; border-color: {c('accent-hover')}; }}
QPushButton#primaryButton:disabled {{ color: {c('text-disabled')}; background: {c('surface-sunken')}; border-color: {c('border')}; }}
QPushButton#dangerButton {{ color: {c('error')}; background: {c('error-bg')}; border: 1px solid {c('error')}; font-weight: 600; }}
QPushButton#dangerButton:hover {{ background: {hover_bg}; }}
QPushButton#dangerOutlineButton {{ color: {c('error')}; background: transparent; border: 1px solid {c('error')}; font-weight: 600; border-radius: {r}px; }}
QPushButton#dangerOutlineButton:hover {{ background: {c('error-bg')}; }}
QPushButton#runButton {{ color: {c('success')}; background: {c('success-bg')}; border: 1px solid {c('success')}; font-weight: 600; }}
QPushButton#runButton:hover {{ background: {hover_bg}; border-color: {c('success')}; }}
QPushButton#runButton:disabled {{ color: {c('text-disabled')}; background: {c('surface')}; border-color: {c('border')}; }}
QPushButton#ghostButton {{ background: transparent; border: 1px solid transparent; color: {c('text-muted')}; padding: 0 10px; border-radius: {r_sm}px; }}
QPushButton#ghostButton:hover {{ background: {hover_bg}; border-color: {c('border')}; color: {c('text')}; }}
QPushButton#ghostButton:disabled {{ background: transparent; border-color: transparent; color: {c('text-disabled')}; }}
QPushButton#sidebarNavButton {{
    background: transparent; border: 1px solid transparent; color: {c('text-muted')};
    text-align: left; padding: 0 12px; min-height: {h + 2}px; border-radius: {r_sm}px; font-size: {sub}px; font-weight: 500;
}}
QPushButton#sidebarNavButton:hover {{ background: {hover_bg}; color: {c('text')}; }}
QPushButton#sidebarNavButton:checked {{ background: {c('accent-subtle')}; color: {c('text')}; border-color: {c('accent')}; }}
QPushButton#linkButton {{ background: transparent; border: none; color: {c('accent')}; padding: 0 4px; min-height: 0; }}
QPushButton#linkButton:hover {{ text-decoration: underline; }}

/* ---------- Uniform r-sm (6 px) tool buttons & ribbon controls ---------- */
QToolButton {{
    min-height: {h - 4}px; padding: 0 {pad_x - 3}px; border-radius: {r_sm}px;
    color: {c('text')}; background: transparent; border: 1px solid transparent; font-size: {sub}px;
}}
QToolButton:hover {{ background: {hover_bg}; border-color: transparent; }}
QToolButton:pressed {{ background: {active_bg}; }}
QToolButton:checked {{ color: {c('accent')}; background: {c('accent-subtle')}; border: 1px solid {c('accent')}; }}
QToolButton:disabled {{ color: {c('text-disabled')}; }}
QToolButton[popupMode="2"] {{ padding-right: 18px; }}
QToolButton::menu-indicator {{ image: {u('chevron-down-muted')}; subcontrol-origin: padding; subcontrol-position: right center; width: 10px; height: 10px; right: 5px; }}
QToolButton::menu-indicator:pressed, QToolButton::menu-indicator:open {{ top: 0px; left: 0px; }}
QToolButton#iconButton {{ padding: 0; min-width: {h - 2}px; max-width: {h - 2}px; min-height: {h - 2}px; max-height: {h - 2}px; border-radius: {r_sm}px; }}
QToolButton#iconButton[popupMode="2"] {{ padding: 0; }}
QToolButton#iconButton::menu-indicator {{ image: none; width: 0px; }}
QToolButton#outlineButton {{ border: 1px solid {c('border')}; background: {c('surface')}; border-radius: {r_sm}px; }}
QToolButton#outlineButton:hover {{ border-color: {c('border-strong')}; background: {hover_bg}; }}
QToolButton#outlineButton:checked {{ border-color: {c('accent')}; background: {c('accent-subtle')}; }}

QToolButton#commandRowTab {{
    min-height: 28px; max-height: 30px; padding: 0 12px;
    border: none; border-bottom: 2px solid transparent; border-radius: {r_sm}px;
    color: {c('text-muted')}; background: transparent; font-size: {body}px; font-weight: 500;
}}
QToolButton#commandRowTab:hover {{ color: {c('text')}; background: {hover_bg}; }}
QToolButton#commandRowTab:checked {{ color: {c('text')}; border-bottom: 2px solid {c('accent')}; }}
QToolButton#commandRowTab[contextual="true"] {{ color: {c('accent')}; font-weight: 600; }}

QToolButton#ribbonLargeButton {{
    min-width: 54px; min-height: 60px; max-height: 64px; padding: 4px 6px;
    border-radius: {r_sm}px; border: 1px solid transparent;
    color: {c('text')}; background: transparent; font-size: {caption}px;
}}
QToolButton#ribbonLargeButton:hover {{ background: {hover_bg}; }}
QToolButton#ribbonLargeButton:pressed {{ background: {active_bg}; }}
QToolButton#ribbonLargeButton:checked {{ color: {c('accent')}; background: {c('accent-subtle')}; border: 1px solid {c('accent')}; }}
QToolButton#ribbonLargeButton:disabled {{ color: {c('text-disabled')}; }}

QToolButton#ribbonSmallButton {{
    min-height: 24px; max-height: 26px; padding: 0 7px;
    border-radius: {r_sm}px; border: 1px solid transparent;
    color: {c('text')}; background: transparent; font-size: {sub}px;
}}
QToolButton#ribbonSmallButton:hover {{ background: {hover_bg}; }}
QToolButton#ribbonSmallButton:pressed {{ background: {active_bg}; }}
QToolButton#ribbonSmallButton:checked {{ color: {c('accent')}; background: {c('accent-subtle')}; border: 1px solid {c('accent')}; }}
QToolButton#ribbonSmallButton:disabled {{ color: {c('text-disabled')}; }}

QToolButton#popoverRow {{
    min-height: 34px; padding: 0 10px; border-radius: {r_sm}px; border: 1px solid transparent;
    text-align: left; color: {c('text')}; background: transparent; font-size: {body}px;
}}
QToolButton#popoverRow:hover {{ background: {hover_bg}; }}
QToolButton#popoverRow:pressed {{ background: {active_bg}; }}
QToolButton#popoverRow:disabled {{ color: {c('text-disabled')}; }}

QToolButton#filterChip, QPushButton#filterChip {{
    border: 1px solid {c('border')}; border-radius: {r_sm}px; padding: 0 11px;
    min-height: 26px; max-height: 28px; color: {c('text-muted')}; background: transparent;
    font-size: {sub}px; font-weight: 500;
}}
QToolButton#filterChip:hover, QPushButton#filterChip:hover {{ background: {hover_bg}; border-color: {c('border-strong')}; color: {c('text')}; }}
QToolButton#filterChip:checked, QPushButton#filterChip:checked {{ color: {c('text')}; background: {c('surface-elevated')}; border: 1px solid {c('accent')}; }}

QPlainTextEdit#notesEditor {{ padding: 12px 16px; }}
QTextBrowser#notesPreview {{ padding: 12px 20px; background: {c('surface')}; border-left: 1px solid {c('border')}; }}

/* ---------- Home start tiles & Onboarding cards ---------- */
QPushButton#actionTile, QPushButton#actionTilePrimary {{
    background: {c('surface')}; border: 1px solid {c('border')}; border-radius: {rl}px;
    text-align: left; padding: 0; min-height: 84px;
}}
QPushButton#actionTile:hover {{ background: {hover_bg}; border-color: {c('border-strong')}; }}
QPushButton#actionTilePrimary {{ border: 1px solid {c('accent')}; background: {c('surface-elevated')}; }}
QPushButton#actionTilePrimary:hover {{ background: {c('accent-subtle')}; border-color: {c('accent-hover')}; }}
QToolButton#tileIcon {{ background: {c('accent-subtle')}; border: 1px solid {c('border')}; border-radius: {r}px; min-width: 40px; max-width: 40px; min-height: 40px; max-height: 40px; padding: 0; }}
QLabel#tileTitle {{ color: {c('text')}; font-size: {section}px; font-weight: 600; }}
QLabel#tileDesc {{ color: {c('text-muted')}; font-size: {sub}px; }}

QPushButton#langCard, QPushButton#langCardSelected {{
    background: {c('surface')}; border: 1px solid {c('border')}; border-radius: {rl}px;
    text-align: left; padding: 0; min-height: 74px;
}}
QPushButton#langCard:hover {{ background: {hover_bg}; border-color: {c('border-strong')}; }}
QPushButton#langCardSelected {{ background: {c('accent-subtle')}; border: 1px solid {c('accent')}; }}
QLabel#langBadge {{
    color: {c('accent')}; background: {c('surface-elevated')}; border: 1px solid {c('border')};
    border-radius: {r_sm}px; font-size: {caption}px; font-weight: 700; min-width: 28px; max-width: 28px; min-height: 28px; max-height: 28px;
}}
QPushButton#langCardSelected QLabel#langBadge {{
    color: {c('on-accent')}; background: {c('accent')}; border: 1px solid {c('accent')};
}}

QFrame#storageOption {{
    background: {c('surface-sunken')}; border: 1px solid {c('border')}; border-radius: {r}px;
}}
QLabel#kbd {{
    color: {c('text')}; background: {c('surface-elevated')}; border: 1px solid {c('border')};
    border-bottom: 2px solid {c('border-strong')}; border-radius: {r_sm}px; padding: 2px 7px; font-size: {caption}px; font-weight: 600;
}}
QListWidget#recentsList {{ background: transparent; }}
QListWidget#recentsList::item {{ padding: 8px 10px; margin: 2px 0; border-radius: {r_sm}px; border: 1px solid transparent; }}
QListWidget#recentsList::item:hover {{ background: {hover_bg}; }}
QListWidget#recentsList::item:selected {{ background: {c('accent-subtle')}; border-color: {c('accent')}; color: {c('text')}; }}

/* ---------- Settings: grouped sidebar and folding blocks (v2.4.2) ---------- */
QListWidget#settingsNav {{ background: transparent; border: none; outline: none; }}
QListWidget#settingsNav::item {{ padding: 4px 8px; margin: 0; border-radius: {r_sm}px; border: 1px solid transparent; }}
QListWidget#settingsNav::item:hover {{ background: {hover_bg}; }}
QListWidget#settingsNav::item:selected {{ background: {c('accent-subtle')}; border-color: {c('accent')}; color: {c('text')}; }}
QListWidget#settingsNav::item:disabled {{ color: {c('text-muted')}; padding-top: 10px; background: transparent; }}
QFrame#settingsFold {{ background: transparent; border: 1px solid {c('border')}; border-radius: {r_sm}px; }}
QToolButton#foldHeader {{ text-align: left; padding: 4px 10px; border: none; border-radius: {r_sm}px;
    background: transparent; color: {c('text')}; font-weight: 600; }}
QToolButton#foldHeader:hover {{ background: {hover_bg}; }}
QToolButton#foldHeader:focus {{ border: 1px solid {c('accent')}; }}
QWidget#foldBody {{ background: transparent; }}

/* ---------- Segmented controls ---------- */
QFrame#segmented {{ background: {c('surface-sunken')}; border: 1px solid {c('border')}; border-radius: {r}px; }}
QFrame#segmented QToolButton {{ border: 1px solid transparent; border-radius: {r_sm}px; color: {c('text-muted')}; background: transparent; padding: 0 {pad_x - 2}px; min-height: {h - 8}px; font-size: {sub}px; font-weight: 600; }}
QWidget#notesRibbonGroup QFrame#segmented QToolButton {{ padding: 0 7px; min-height: 24px; max-height: 24px; }}
QFrame#segmented QToolButton:hover {{ color: {c('text')}; background: {hover_bg}; }}
QFrame#segmented QToolButton:checked {{ color: {c('text')}; background: {c('surface-elevated')}; border: 1px solid {c('border')}; font-weight: 600; }}
QToolButton#modeTabButton {{ border: 1px solid transparent; border-radius: {r_sm}px; padding: 0 {pad_x}px; background: transparent; color: {c('text-muted')}; font-size: {sub}px; font-weight: 600; }}
QToolButton#modeTabButton:hover {{ background: {hover_bg}; color: {c('text')}; }}
QToolButton#modeTabButton:checked {{ background: {c('surface-elevated')}; color: {c('text')}; border: 1px solid {c('border')}; font-weight: 600; }}

/* ---------- Command bar, typography labels & pane chrome ---------- */
QFrame#commandBar {{ background: {c('surface')}; border: none; border-bottom: 1px solid {c('border')}; }}
QFrame#commandDivider {{ background: {c('border')}; border: none; min-width: 1px; max-width: 1px; margin: 6px 4px; }}
QFrame#paneHeader {{ background: {c('surface-sunken')}; border: none; border-bottom: 1px solid {c('border')}; }}
QLabel#crumbSection {{ color: {c('text-muted')}; font-size: {caption}px; font-weight: 600; letter-spacing: 0.8px; }}
QLabel#crumbSep {{ color: {c('text-disabled')}; }}
QLabel#crumbTitle {{ color: {c('text')}; font-size: {body}px; font-weight: 600; }}
QLabel#ribbonGroupCaption {{ color: {c('text-muted')}; font-size: {caption}px; font-weight: 500; }}
QLabel#ribbonGroupCaptionContextual {{ color: {c('accent')}; font-size: {caption}px; font-weight: 600; }}
QLabel#eyebrowPill {{ color: {c('accent')}; background: {c('accent-subtle')}; border: 1px solid {c('border')}; border-radius: {r_sm}px; padding: 2px 10px; font-size: {caption}px; font-weight: 600; letter-spacing: 0.6px; }}
QLabel#chip, QToolButton#chip {{ color: {c('text-muted')}; background: {c('surface-elevated')}; border: 1px solid {c('border')}; border-radius: {r_sm}px; padding: 1px 8px; font-size: {caption}px; font-weight: 600; }}
QLabel#chipAccent {{ color: {c('accent')}; background: {c('accent-subtle')}; border: 1px solid {c('accent')}; border-radius: {r_sm}px; padding: 1px 8px; font-size: {caption}px; font-weight: 600; }}
QLabel#chipSuccess, QToolButton#chipSuccess {{ color: {c('success')}; background: {c('success-bg')}; border: 1px solid {c('success')}; border-radius: {r_sm}px; padding: 1px 8px; font-size: {caption}px; font-weight: 600; }}
QLabel#chipWarning, QToolButton#chipWarning {{ color: {c('warning')}; background: {c('warning-bg')}; border: 1px solid {c('warning')}; border-radius: {r_sm}px; padding: 1px 8px; font-size: {caption}px; font-weight: 600; }}
QLabel#chipError {{ color: {c('error')}; background: {c('error-bg')}; border: 1px solid {c('error')}; border-radius: {r_sm}px; padding: 1px 8px; font-size: {caption}px; font-weight: 600; }}
QLabel#chipLive {{ color: {c('live')}; background: {c('live-bg')}; border: 1px solid {c('live')}; border-radius: {r_sm}px; padding: 1px 8px; font-size: {caption}px; font-weight: 600; }}
QToolButton#chip:hover, QToolButton#chipSuccess:hover, QToolButton#chipWarning:hover {{ background: {hover_bg}; }}
QToolButton#chip, QToolButton#chipSuccess, QToolButton#chipWarning {{ min-height: 20px; max-height: 20px; }}
QFrame#workspacePicker QToolButton {{ min-height: 22px; max-height: 22px; }}
QLabel#mutedLabel, QLabel#captionLabel {{ color: {c('text-muted')}; }}
QLabel#captionLabel {{ font-size: {caption}px; }}
QLabel#fieldLabel {{ color: {c('text')}; font-size: {sub}px; font-weight: 600; }}
QLabel#positionLabel {{ color: {c('text')}; font-size: {sub}px; font-weight: 600; }}
QLabel#sectionTitle {{ color: {c('text')}; font-size: {section}px; font-weight: 600; }}
QLabel#dialogTitle {{ color: {c('text')}; font-size: {dialog_title}px; font-weight: 600; }}
QLabel#headingTitle {{ color: {c('text')}; font-size: {heading}px; font-weight: 600; }}
QLabel#greetingTitle, QLabel#heroTitle {{ color: {c('text')}; font-size: {greeting}px; font-weight: 600; }}
QLabel#heroSubtitle {{ color: {c('text-muted')}; font-size: {body}px; }}

QFrame#toolbarStrip {{ background: {c('surface')}; border: none; border-bottom: 1px solid {c('border')}; }}
QFrame#tabStrip {{ background: {c('surface-sunken')}; border: none; border-bottom: 1px solid {c('border')}; }}
QFrame#subStrip {{ background: {c('ed-bg')}; border: none; border-bottom: 1px solid {c('border')}; }}
QFrame#stageControlBar {{ background: {c('surface')}; border: none; border-top: 1px solid {c('border')}; }}
QFrame#annotationPalette {{ background: {c('surface-elevated')}; border: 1px solid {c('border')}; border-radius: {rl}px; }}
QLabel#metricChip {{ color: {c('text')}; background: {c('surface-sunken')}; border: 1px solid {c('border')}; border-radius: {r_sm}px; padding: 2px 9px; font-size: {caption}px; font-weight: 600; }}
QFrame#paletteSeparator {{ background: {c('border')}; border: none; }}
QToolButton#brushDot {{ border: 1px solid transparent; border-radius: 15px; padding: 0; background: transparent; min-height: 0; }}
QToolButton#brushDot:hover {{ background: {hover_bg}; }}
QToolButton#brushDot:checked {{ background: {c('accent-subtle')}; border: 1px solid {c('accent')}; }}
QFrame#cardSurface {{ background: {c('surface')}; border: 1px solid {c('border')}; border-radius: {rl}px; }}
QFrame#cardElevated {{ background: {c('surface-elevated')}; border: 1px solid {c('border')}; border-radius: {rl}px; }}
QFrame#composerFrame {{ background: {c('surface-elevated')}; border: 1px solid {c('border')}; border-radius: {r_xl}px; }}
QFrame#composerFrame:focus-within {{ border: 1px solid {c('accent')}; }}
QFrame#hairline {{ background: {c('border')}; border: none; min-height: 1px; max-height: 1px; }}

/* Banners & Toasts */
QFrame#bannerSuccess {{ color: {c('success')}; background: {c('success-bg')}; border: none; border-bottom: 1px solid {c('success')}; }}
QFrame#bannerWarning {{ color: {c('warning')}; background: {c('warning-bg')}; border: none; border-bottom: 1px solid {c('warning')}; }}
QFrame#bannerError {{ color: {c('error')}; background: {c('error-bg')}; border: none; border-bottom: 1px solid {c('error')}; }}
QFrame#bannerInfo {{ color: {c('text')}; background: {c('accent-subtle')}; border: none; border-bottom: 1px solid {c('border')}; }}
QDialog QFrame#bannerSuccess, QDialog QFrame#bannerWarning, QDialog QFrame#bannerError, QDialog QFrame#bannerInfo {{ border-radius: {r}px; border: 1px solid {c('border')}; }}
QDialog QFrame#bannerWarning {{ border-color: {c('warning')}; }}
QDialog QFrame#bannerError {{ border-color: {c('error')}; }}
QDialog QFrame#bannerSuccess {{ border-color: {c('success')}; }}
QFrame#bannerSuccess QLabel {{ color: {c('success')}; font-size: {sub}px; }}
QFrame#bannerWarning QLabel {{ color: {c('warning')}; font-size: {sub}px; }}
QFrame#bannerError QLabel {{ color: {c('error')}; font-size: {sub}px; }}
QFrame#bannerInfo QLabel {{ color: {c('text')}; font-size: {sub}px; }}
QFrame#toast {{ background: {c('surface-elevated')}; border: 1px solid {c('border-strong')}; border-radius: {rl}px; }}

/* ---------- Tabs (uniform r-sm rounded hover, no notched highlight) ---------- */
QTabWidget::pane {{ border: none; background: {c('surface')}; }}
QTabWidget::tab-bar {{ left: 0px; }}
QTabBar {{ background: transparent; qproperty-drawBase: 0; }}
QTabBar::tab {{
    min-height: {tab_h - 8}px; padding: 0 {pad_x + 2}px; margin: 2px 2px 2px 0;
    color: {c('text-muted')}; background: transparent; font-size: {sub}px;
    border: none; border-radius: {r_sm}px;
}}
QTabBar::tab:hover {{ color: {c('text')}; background: {hover_bg}; border-radius: {r_sm}px; }}
QTabBar::tab:selected {{
    color: {c('text')}; background: {c('ed-bg')};
    border-bottom: 2px solid {c('accent')}; border-radius: {r_sm}px;
}}
QTabBar::tab:disabled {{ color: {c('text-disabled')}; }}
QTabBar::close-button {{ image: {u('close-muted')}; subcontrol-position: right; width: 14px; height: 14px; margin: 2px; border-radius: {r_sm}px; }}
QTabBar::close-button:hover {{ image: {u('close-text')}; background: {hover_bg}; }}
QTabBar::scroller {{ width: 22px; }}
QTabBar QToolButton {{ background: {c('surface-sunken')}; border: none; min-height: 0; padding: 0; border-radius: {r_sm}px; }}
QTabBar#panelTabs::tab {{ min-height: {tab_h - 10}px; padding: 0 {pad_x}px; background: transparent; border-radius: {r_sm}px; }}
QTabBar#panelTabs::tab:hover {{ background: {hover_bg}; }}
QTabBar#panelTabs::tab:selected {{ background: {hover_bg}; border-bottom: 2px solid {c('accent')}; }}

/* ---------- Inputs ---------- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    min-height: {h}px; padding: 0 11px; border-radius: {r}px;
    color: {c('text')}; background: {c('surface')}; border: 1px solid {c('border')};
    selection-background-color: {c('ed-selection')}; selection-color: {c('text')};
    font-size: {body}px;
}}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {{ border-color: {c('border-strong')}; background: {c('surface-elevated')}; }}
QLineEdit:focus, QLineEdit:focus:hover, QSpinBox:focus, QSpinBox:focus:hover, QDoubleSpinBox:focus, QDoubleSpinBox:focus:hover, QComboBox:focus, QComboBox:focus:hover {{ border: 2px solid {c('accent')}; padding: 0 10px; background: {c('surface-elevated')}; }}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ color: {c('text-disabled')}; background: {c('surface-sunken')}; }}
QLineEdit:disabled {{ placeholder-text-color: {c('text-muted')}; }}
QLineEdit[readOnly="true"] {{ background: {c('surface-sunken')}; }}
QLineEdit#commandSearchBox {{
    min-height: 28px; max-height: 28px; border-radius: {r}px;
    background: {c('surface')}; border: 1px solid {c('border')}; padding: 0 10px; font-size: {sub}px;
}}
QLineEdit#commandSearchBox:hover {{ border-color: {c('border-strong')}; background: {c('surface-elevated')}; }}
QLineEdit#commandSearchBox:focus, QLineEdit#commandSearchBox:focus:hover {{ border: 2px solid {c('accent')}; background: {c('surface-elevated')}; }}
QComboBox {{ padding-right: 26px; }}
QComboBox:focus {{ padding-right: 25px; }}
QComboBox::drop-down {{ border: none; width: 22px; subcontrol-origin: padding; subcontrol-position: center right; }}
QComboBox::down-arrow {{ image: {u('chevron-down-muted')}; width: 11px; height: 11px; }}
QComboBox QAbstractItemView {{ background: {c('surface-elevated')}; color: {c('text')}; border: 1px solid {c('border')}; border-radius: {rl}px; padding: 5px; outline: 0; selection-background-color: {hover_bg}; selection-color: {c('text')}; }}
QComboBox#headerCombo {{ min-height: 24px; max-height: 26px; padding: 0 22px 0 8px; font-size: {sub}px; }}
QComboBox#headerCombo:focus {{ padding: 0 21px 0 7px; }}
QSpinBox, QDoubleSpinBox {{ padding-right: 18px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-origin: border; subcontrol-position: top right; width: 16px; border: none; background: transparent; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-origin: border; subcontrol-position: bottom right; width: 16px; border: none; background: transparent; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: {u('chevron-up-muted')}; width: 9px; height: 9px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: {u('chevron-down-muted')}; width: 9px; height: 9px; }}

QPlainTextEdit, QTextEdit, QTextBrowser {{
    color: {c('text')}; background: {c('ed-bg')}; border: none;
    selection-background-color: {c('ed-selection')}; selection-color: {c('text')};
}}
QDialog QPlainTextEdit, QDialog QTextEdit, QDialog QTextBrowser {{ border: 1px solid {c('border')}; border-radius: {r}px; }}

QCheckBox, QRadioButton {{ color: {c('text')}; spacing: 8px; background: transparent; font-size: {sub}px; }}
QCheckBox:disabled, QRadioButton:disabled {{ color: {c('text-disabled')}; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {c('border-strong')}; border-radius: 5px; background: {c('surface')}; }}
QCheckBox::indicator:hover {{ border-color: {c('accent')}; }}
QCheckBox::indicator:checked {{ background: {c('accent')}; border-color: {c('accent')}; image: {u('check-on-accent')}; }}
QListView::indicator, QTreeView::indicator, QTableView::indicator {{ width: 14px; height: 14px; border: 1px solid {c('border-strong')}; border-radius: 4px; background: {c('surface')}; }}
QListView::indicator:checked, QTreeView::indicator:checked, QTableView::indicator:checked {{ background: {c('accent')}; border-color: {c('accent')}; image: {u('check-on-accent')}; }}
QRadioButton::indicator {{ width: 15px; height: 15px; border: 1px solid {c('border-strong')}; border-radius: 8px; background: {c('surface')}; }}
QRadioButton::indicator:checked {{ border: 1px solid {c('accent')}; background: {c('surface-elevated')}; image: {u('dot-accent')}; }}

QSlider::groove:horizontal {{ height: 4px; background: {c('border')}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {c('accent')}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -6px 0; border-radius: 7px; background: {c('surface-elevated')}; border: 2px solid {c('accent')}; }}

QProgressBar {{ min-height: 8px; max-height: 8px; border: none; border-radius: 4px; background: {c('surface-sunken')}; color: transparent; }}
QProgressBar::chunk {{ background: {c('accent')}; border-radius: 4px; }}
QProgressBar[pacing="amber"]::chunk {{ background: {c('warning')}; }}
QProgressBar[pacing="red"]::chunk {{ background: {c('error')}; }}

QGroupBox {{ color: {c('text')}; border: 1px solid {c('border')}; border-radius: {rl}px; margin-top: 14px; padding: 12px 10px 8px 10px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 6px; color: {c('text-muted')}; font-size: {sub}px; }}

/* ---------- Item views ---------- */
QTreeView, QTableView, QListView, QListWidget, QTreeWidget, QTableWidget {{
    color: {c('text')}; background: {c('surface')}; border: none; outline: 0;
    alternate-background-color: {c('surface-sunken')};
    selection-background-color: {c('accent-subtle')}; selection-color: {c('text')};
    gridline-color: {c('border')};
    font-size: {sub}px;
}}
QDialog QTreeView, QDialog QTableView, QDialog QListView, QDialog QListWidget, QDialog QTreeWidget {{ border: 1px solid {c('border')}; border-radius: {r}px; padding: 4px; }}
QTreeView::item, QListView::item, QListWidget::item {{ padding: 6px 8px; border-radius: {r_sm}px; }}
QTreeView::item:hover, QListView::item:hover, QListWidget::item:hover, QTableView::item:hover {{ background: {hover_bg}; }}
QTreeView::item:selected, QListView::item:selected, QListWidget::item:selected, QTableView::item:selected {{ background: {c('accent-subtle')}; color: {c('text')}; }}
QTreeView {{ show-decoration-selected: 1; }}
QTreeView::item {{ border-radius: 0; }}
QHeaderView {{ background: {c('surface-sunken')}; border: none; }}
QHeaderView::section {{ color: {c('text-muted')}; background: {c('surface-sunken')}; border: none; border-bottom: 1px solid {c('border')}; border-right: 1px solid {c('border')}; padding: 5px 10px; font-size: {caption}px; font-weight: 600; }}
QTableCornerButton::section {{ background: {c('surface-sunken')}; border: none; }}

/* ---------- Scrollbars & splitters ---------- */
QScrollBar:vertical {{ width: 9px; background: transparent; margin: 2px 0; border: none; }}
QScrollBar:horizontal {{ height: 9px; background: transparent; margin: 0 2px; border: none; }}
QScrollBar::handle:vertical {{ min-height: 28px; background: {c('border')}; border-radius: 4px; margin: 2px; }}
QScrollBar::handle:horizontal {{ min-width: 28px; background: {c('border')}; border-radius: 4px; margin: 2px; }}
QScrollBar::handle:hover {{ background: {c('border-strong')}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QSplitter {{ background: {c('bg')}; }}
QSplitter::handle {{ background: {c('border')}; }}
QSplitter::handle:hover {{ background: {c('accent')}; }}
QSplitter::handle:horizontal {{ width: 3px; }}
QSplitter::handle:vertical {{ height: 3px; }}

/* ---------- Status bar & tooltips ---------- */
QStatusBar {{ color: {c('text-muted')}; background: {chrome_bg}; border-top: 1px solid {c('border')}; padding: 0 4px; font-size: {caption}px; max-height: 24px; }}
QStatusBar[presenting="true"] {{ color: {c('on-accent')}; background: {c('accent')}; border-top: 1px solid {c('accent-hover')}; }}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {c('text-muted')}; padding: 0 6px; font-size: {caption}px; }}
QStatusBar[presenting="true"] QLabel {{ color: {c('on-accent')}; }}
QStatusBar QToolButton {{ color: {c('text-muted')}; min-height: 20px; max-height: 22px; padding: 0 7px; font-size: {caption}px; border-radius: {r_sm}px; }}
QStatusBar QToolButton:hover {{ color: {c('text')}; background: {hover_bg}; }}
QStatusBar[presenting="true"] QToolButton {{ color: {c('on-accent')}; }}
QStatusBar[presenting="true"] QToolButton:hover {{ background: {c('accent-hover')}; color: {c('on-accent')}; }}
QStatusBar QLabel#statusSaved {{ color: {c('success')}; font-weight: 600; }}
QStatusBar QLabel#statusDirty {{ color: {c('warning')}; font-weight: 600; }}
QStatusBar[presenting="true"] QLabel#statusSaved, QStatusBar[presenting="true"] QLabel#statusDirty {{ color: {c('on-accent')}; }}
QStatusBar QLabel#statusSample {{ color: {c('warning')}; background: {c('warning-bg')}; border: 1px solid {c('warning')}; border-radius: {r_sm}px; padding: 0 8px; font-size: {caption}px; font-weight: 600; }}
QSizeGrip {{ width: 10px; height: 10px; }}
QToolTip {{ color: {c('text')}; background: {c('surface-elevated')}; border: 1px solid {c('border-strong')}; border-radius: {r}px; padding: 5px 10px; font-size: {caption}px; }}

/* ---------- Keyboard focus ring (2 px accent) ---------- */
QPushButton:focus, QToolButton:focus {{ outline: none; }}
QPushButton:focus:!hover, QToolButton:focus:!hover {{ border: 2px solid {c('accent')}; }}
QTabBar:focus, QTableView:focus, QTreeView:focus {{ outline: none; }}

/* ---------- v2.0 welcome screen (spec 2.1 / 2.2) ---------- */
QWidget#welcomeZoneHolder {{ background: {chrome_bg}; }}
QScrollArea#welcomeScroll, QWidget#welcomeBody, QScrollArea#newRowScroll, QWidget#newRow, QWidget#newRowViewport,
QWidget#welcomeViewport, QWidget#templateGrid, QWidget#readinessDetails {{ background: transparent; border: none; }}
QLabel#welcomeGreeting {{ color: {c('text')}; font-size: {greeting}px; font-weight: 600; }}
QFrame#railDivider {{ background: {c('border')}; border: none; }}
QToolButton#sectionToggle {{ color: {c('text')}; background: transparent; border: none; border-radius: {r_sm}px; padding: 2px 8px 2px 2px; font-size: {section}px; font-weight: 600; }}
QToolButton#sectionToggle:hover {{ background: {hover_bg}; }}
QListWidget#projectsList {{ background: transparent; border: none; outline: none; }}
QListWidget#projectsList::item {{ border-radius: {r_sm}px; margin: 0 2px; }}
QListWidget#projectsList::item:hover {{ background: {hover_bg}; }}
QListWidget#projectsList::item:selected {{ background: {c('accent-subtle')}; }}
QLineEdit#projectSearch {{ border-radius: {r}px; padding: 4px 10px; }}
QLabel#resolvedPath {{ color: {c('text')}; font-size: {sub}px; }}
QLabel#resolvedPath[state="error"] {{ color: {c('error')}; }}

/* ---------- v2.0 workspace chrome: command row + ribbon card (spec 2.4) ---------- */
QWidget#workspaceChrome, QWidget#ribbonCardHolder {{ background: {chrome_bg}; }}
QFrame#commandRow {{ background: {chrome_bg}; border: none; border-bottom: 1px solid {c('border')}; }}
QFrame#utilityRow {{ background: {chrome_bg}; border: none; }}
QFrame#commandRow QToolButton {{ min-height: 38px; max-height: 38px; color: {c('text')}; background: transparent; border: 1px solid transparent; border-radius: {r_sm}px; padding: 0 8px; font-size: {body}px; }}
QFrame#commandRow QToolButton:hover {{ background: {hover_bg}; }}
QFrame#commandRow QToolButton#commandRowHelp {{ padding: 0; }}
QFrame#commandRow QToolButton#outlineButton {{ border: 1px solid {c('border')}; background: {c('surface')}; color: {c('text-muted')}; padding: 0 10px; }}
QFrame#commandRow QToolButton#outlineButton:hover {{ border-color: {c('border-strong')}; background: {hover_bg}; color: {c('text')}; }}
QFrame#commandRow QToolButton#ribbonTab {{ min-height: 37px; max-height: 37px; border: 1px solid transparent; border-bottom: 2px solid transparent; border-radius: {r_sm}px; padding: 0 8px; }}
QFrame#commandRow QToolButton#ribbonTab:checked {{ color: {c('accent')}; border-bottom: 2px solid {c('accent')}; }}
QFrame#commandRow QToolButton#ribbonTab:hover {{ background: {hover_bg}; border-radius: {r_sm}px; }}
QFrame#commandRow QPushButton#primaryButton {{ min-height: 38px; max-height: 38px; padding: 0 10px; }}
QFrame#runSplit {{ background: transparent; border: 1px solid {c('border')}; border-radius: {r_sm}px; }}
QFrame#runSplit QToolButton#runSplitMain {{ min-height: 38px; max-height: 38px; border: none; border-top-right-radius: 0; border-bottom-right-radius: 0; padding: 0 8px; }}
QFrame#runSplit QToolButton#runSplitChevron {{ min-height: 38px; max-height: 38px; border: none; border-left: 1px solid {c('border')}; border-top-left-radius: 0; border-bottom-left-radius: 0; padding: 0 5px; }}
QFrame#runSplit QToolButton#runSplitChevron::menu-indicator {{ image: none; width: 0px; }}
QFrame#ribbonCard QComboBox {{ min-height: 24px; max-height: 26px; padding: 0 20px 0 6px; font-size: {sub}px; }}
QFrame#ribbonCard QComboBox:focus {{ padding: 0 19px 0 5px; }}
QLabel#commandRowProject {{ color: {c('text-muted')}; font-size: {sub}px; }}
QStackedWidget, QWidget#ribbonTabPage {{ background: transparent; }}
QFrame#ribbonGroup {{ background: transparent; border: none; }}
QLabel#ribbonGroupCaption {{ color: {c('text-muted')}; font-size: {caption}px; padding-bottom: 1px; }}
QLabel#ribbonGroupCaption[contextual="true"] {{ color: {c('accent')}; font-weight: 600; }}
QFrame#ribbonGroup[contextual="true"] {{ background: {c('accent-subtle')}; border-radius: {r}px; }}
QFrame#ribbonDivider {{ background: {c('border')}; border: none; margin: 6px 0 6px 0; }}
QToolButton#ribbonButton, QToolButton#ribbonButtonLarge, QToolButton#ribbonMoreButton {{ color: {c('text')}; background: transparent; border: 1px solid transparent; border-radius: {r_sm}px; padding: 1px 5px; font-size: {sub}px; }}
QToolButton#ribbonButtonLarge, QToolButton#ribbonMoreButton {{ padding: 3px 6px; min-width: 44px; min-height: 44px; }}
QToolButton#ribbonButton, QToolButton#ribbonButtonLarge[display="small"], QToolButton#ribbonButtonLarge[display="icon"] {{ min-height: 22px; max-height: 22px; min-width: 22px; padding: 0 5px; }}
QToolButton#ribbonButton:hover, QToolButton#ribbonButtonLarge:hover, QToolButton#ribbonMoreButton:hover {{ background: {hover_bg}; }}
QToolButton#ribbonButton:checked, QToolButton#ribbonButtonLarge:checked {{ background: {c('accent-subtle')}; border: 1px solid {c('accent')}; color: {c('accent')}; }}
QToolButton#ribbonButton:disabled, QToolButton#ribbonButtonLarge:disabled {{ color: {c('text-disabled')}; }}
QToolButton#ribbonButton::menu-indicator, QToolButton#ribbonButtonLarge::menu-indicator, QToolButton#ribbonMoreButton::menu-indicator {{ image: none; width: 0; }}
QFrame#ribbonGroupPopup {{
    background: {c('surface-elevated')}; border: 1px solid {c('border')}; border-radius: {r}px;
}}
QToolButton#ribbonDisplayChevron {{ background: transparent; border: none; border-radius: {r_sm}px; }}
QToolButton#ribbonDisplayChevron:hover {{ background: {hover_bg}; }}
QLabel#runToolchainStatus {{ color: {c('text-muted')}; font-size: {caption}px; }}

/* ---------- v2.0 AI Studio centered hero & mode pill ---------- */
QLabel#aiHeroHeading {{
    font-size: 28px; font-weight: 700; color: {c('text')};
}}
QFrame#aiHeroComposer {{
    background: {c('surface-elevated')}; border: 1px solid {c('border-strong')}; border-radius: 22px;
}}
QFrame#aiHeroComposer QPlainTextEdit {{
    background: transparent; border: none; padding: 6px 4px; color: {c('text')}; font-size: {body}px;
}}
QFrame#aiHeroComposer QPlainTextEdit:focus {{ border: none; }}
QFrame#aiModePill {{
    background: {c('surface-sunken')}; border: 1px solid {c('border')}; border-radius: 16px;
}}
QFrame#aiModePill QPushButton {{
    background: transparent; border: none; border-radius: 13px; padding: 4px 14px; color: {c('text-muted')};
}}
QFrame#aiModePill QPushButton:hover {{ color: {c('text')}; background: {hover_bg}; }}
QFrame#aiModePill QPushButton:checked {{
    background: {c('surface-elevated')}; color: {c('text')};
}}
QPushButton#aiPromptRow {{
    background: transparent; border: none; border-radius: {r_sm}px; padding: 8px 12px;
    text-align: left; color: {c('text')}; font-size: {body}px;
}}
QPushButton#aiPromptRow:hover {{ background: {hover_bg}; }}

/* ---------- Keyboard focus rings (override widget-specific border rules) ---------- */
QPushButton:focus, QPushButton:focus:hover,
QToolButton:focus, QToolButton:focus:hover,
QComboBox:focus, QComboBox:focus:hover {{
    border: 2px solid {c('accent')};
}}
QDialog QPlainTextEdit:focus, QDialog QPlainTextEdit:focus:hover,
QDialog QTextEdit:focus, QDialog QTextEdit:focus:hover {{
    border: 2px solid {c('accent')};
}}
QPushButton#primaryButton:focus, QPushButton#primaryButton:focus:hover, QDialog QPushButton:default:focus, QDialog QPushButton:default:focus:hover {{
    border: 2px solid {c('text')};
}}
QFrame#commandRow QToolButton:focus,
QFrame#commandRow QToolButton:focus:hover,
QFrame#commandRow QToolButton#ribbonTab:focus,
QFrame#commandRow QToolButton#ribbonTab:focus:hover,
QFrame#commandRow QToolButton#outlineButton:focus,
QFrame#commandRow QToolButton#outlineButton:focus:hover,
QFrame#commandRow QToolButton#commandRowFile:focus,
QFrame#commandRow QToolButton#commandRowFile:focus:hover,
QFrame#commandRow QToolButton#commandRowHelp:focus,
QFrame#commandRow QToolButton#commandRowHelp:focus:hover,
QFrame#runSplit QToolButton#runSplitMain:focus,
QFrame#runSplit QToolButton#runSplitMain:focus:hover,
QFrame#runSplit QToolButton#runSplitChevron:focus,
QFrame#runSplit QToolButton#runSplitChevron:focus:hover,
QFrame#segmented QToolButton:focus,
QFrame#segmented QToolButton:focus:hover,
QToolButton#sectionToggle:focus,
QToolButton#sectionToggle:focus:hover,
QToolButton#ribbonButton:focus,
QToolButton#ribbonButton:focus:hover,
QToolButton#ribbonButtonLarge:focus,
QToolButton#ribbonButtonLarge:focus:hover,
QToolButton#ribbonMoreButton:focus,
QToolButton#ribbonMoreButton:focus:hover,
QToolButton#ribbonDisplayChevron:focus,
QToolButton#ribbonDisplayChevron:focus:hover,
QToolButton#outlineButton:focus,
QToolButton#outlineButton:focus:hover,
QToolButton#chip:focus,
QToolButton#chip:focus:hover,
QToolButton#chipSuccess:focus,
QToolButton#chipSuccess:focus:hover,
QToolButton#chipWarning:focus,
QToolButton#chipWarning:focus:hover {{
    border: 2px solid {c('accent')};
}}
QTabBar:focus,
QTabBar#panelTabs:focus,
QTabBar#labTabs:focus {{
    border: 2px solid {c('accent')};
    border-radius: {r_sm}px;
}}
QScrollArea#stageFilmstrip {{
    border: 2px solid transparent;
    border-radius: {r_sm}px;
}}
QScrollArea#stageFilmstrip:focus,
QListWidget:focus,
QListWidget:focus:hover,
QListView:focus,
QTreeView:focus,
QTableView:focus {{
    border: 2px solid {c('accent')};
    border-radius: {r_sm}px;
}}
"""
