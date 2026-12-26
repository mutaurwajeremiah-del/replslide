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

    # ``control`` is the finished height. Qt adds the 1 px border on each side to min-height, and
    # draws square corners when a radius is more than half the box, so both follow from it.
    h = sizes["control"] - 2
    r_sm = sizes.get("radius_sm", 10)
    r = sizes.get("radius_md", sizes["radius"])
    rl = sizes["radius_large"]
    r_xl = sizes.get("radius_xl", 22)
    r_pop = sizes.get("radius_popover", rl)
    row = 40 if touch else 28  # list, tree and menu rows
    r_row = row // 2
    big, tab_pill, round_btn = (40, 38, 38) if touch else (34, 28, 30)  # the command row, without borders
    tab_h = sizes["tab"]
    pad_x = 16 if touch else 13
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
    selected_bg = c("accent-subtle", "surface-active")  # grey: a selected row never carries the accent
    control_bg = c("control", "surface-elevated")
    tint = c("accent-tint", "accent-subtle")  # chosen cards only

    return f"""
/* ---------- Base typography & layered surfaces ---------- */
QMainWindow, QDialog, QLabel, QPushButton, QToolButton, QMenuBar, QMenu,
QTabBar, QComboBox, QSpinBox, QDoubleSpinBox, QCheckBox, QRadioButton,
QGroupBox, QStatusBar, QToolTip, QListWidget, QListView, QTreeView,
QTableView, QHeaderView, QLineEdit, QFrame#activityRail QAbstractButton {{
    {font_decl}
    font-size: {body}px;
}}
QLineEdit#programInput {{
    font-family: "Cascadia Mono", "Cascadia Code", "JetBrains Mono", "Consolas", monospace;
    min-height: 28px; border-radius: 15px; padding: 0 14px;
}}
QPlainTextEdit#programOutput {{ background: transparent; color: {c('text')}; border: 1px solid transparent; padding: 5px 10px; }}
QPlainTextEdit#programOutput:focus {{ border: 1px solid {c('accent')}; }}
QLabel#consoleWaitingHint {{ color: {c('text-muted')}; }}
QMainWindow {{ background: {chrome_bg}; color: {c('text')}; }}
QDialog {{ background: {c('bg')}; color: {c('text')}; }}
QWidget#homeView, QWidget#workspacePage {{ background: transparent; }}  /* the window paints the backdrop */
QWidget#workbenchPane, QWidget#stagePane, QWidget#bottomPanel {{ background: transparent; }}
QFrame#chromeBar, QFrame#commandRow {{ background: transparent; border: none; }}
QFrame#activityRail {{ background: transparent; border: none; }}
QFrame#studioSidebar {{ background: {c('bg')}; border: none; }}
QFrame#explorerSidebar {{ background: transparent; border: none; }}
QFrame#ribbonCard {{
    background: {c('bg')};
    border: none;
    border-radius: {rl}px;
}}
QFrame#studioPopover {{
    background: {c('surface')};
    border: 1px solid {c('border')};
    border-radius: {r_pop}px;
}}
QLabel {{ background: transparent; color: {c('text')}; }}
QLabel:disabled {{ color: {c('text-disabled')}; }}

/* ---------- Menus & Shared Popovers ---------- */
QMenuBar {{ background: {chrome_bg}; color: {c('text')}; border: none; padding: 2px 8px; font-size: {sub}px; }}
QMenuBar::item {{ background: transparent; padding: 4px 10px; border-radius: {r_sm}px; }}
QMenuBar::item:selected, QMenuBar::item:pressed {{ background: {hover_bg}; color: {c('text')}; }}
QMenu {{
    background: {c('surface')};
    color: {c('text')};
    border: 1px solid {c('border')};
    border-radius: {r_pop}px;
    padding: 8px;
    font-size: {body}px;
}}
QMenu::item {{
    padding: 0 28px 0 34px;
    min-height: {row}px;
    border-radius: {r_row}px;
    background: transparent;
}}
QMenu::item:selected {{ background: {selected_bg}; color: {c('text')}; }}
QMenu::item:disabled {{ color: {c('text-disabled')}; }}
QMenu::icon {{ left: 10px; }}
QMenu::separator {{ height: 1px; background: {c('border')}; margin: 5px 8px; }}
QMenu::indicator {{ width: 14px; height: 14px; left: 10px; }}
QMenu::indicator:checked {{ image: {u('check-accent')}; }}
QMenu::right-arrow {{ width: 10px; height: 10px; right: 8px; }}

/* ---------- Buttons: main, plain, quiet, danger ---------- */
QPushButton {{
    min-height: {h}px; padding: 0 {pad_x + 2}px; border-radius: {r}px;
    color: {c('text')}; background: {c('surface-elevated')}; border: 1px solid transparent;
    font-weight: 500;
}}
QPushButton:hover {{ background: {active_bg}; }}
QPushButton:pressed {{ background: {hover_bg}; }}
QPushButton:checked {{ color: {c('text')}; background: {active_bg}; }}
QPushButton:disabled {{ color: {c('text-disabled')}; background: {control_bg}; }}
QDialog QPushButton:default {{ color: {c('on-accent')}; background: {c('accent')}; border: 1px solid {c('accent')}; }}
QDialog QPushButton:default:hover {{ background: {c('accent-hover')}; border-color: {c('accent-hover')}; }}
QDialog QPushButton:default:disabled {{ color: {c('text-disabled')}; background: {control_bg}; border-color: transparent; }}
QPushButton::menu-indicator {{ image: {u('chevron-down-muted')}; subcontrol-position: right center; width: 10px; right: 10px; }}
QPushButton#primaryButton {{ color: {c('on-accent')}; background: {c('accent')}; border: 1px solid {c('accent')}; font-weight: 500; }}
QPushButton#primaryButton:hover {{ background: {c('accent-hover')}; border-color: {c('accent-hover')}; }}
QPushButton#primaryButton:disabled {{ color: {c('text-disabled')}; background: {control_bg}; border-color: transparent; }}
QPushButton#dangerButton, QPushButton#dangerOutlineButton {{ color: {c('error')}; background: {c('error-bg')}; border: 1px solid transparent; font-weight: 500; }}
QPushButton#dangerButton:hover, QPushButton#dangerOutlineButton:hover {{ border-color: {c('error')}; }}
QPushButton#dangerButton:disabled, QPushButton#dangerOutlineButton:disabled {{ color: {c('text-disabled')}; background: {control_bg}; }}
QPushButton#runButton {{ color: {c('text')}; background: {c('success-bg')}; border: 1px solid transparent; font-weight: 500; }}
QPushButton#runButton:hover {{ border-color: {c('success')}; }}
QPushButton#runButton:disabled {{ color: {c('text-disabled')}; background: {control_bg}; }}
QPushButton#ghostButton {{ background: transparent; color: {c('text-muted')}; padding: 0 12px; }}
QPushButton#ghostButton:hover {{ background: {hover_bg}; color: {c('text')}; }}
QPushButton#ghostButton:checked {{ background: {selected_bg}; color: {c('text')}; }}
QPushButton#ghostButton:disabled {{ background: transparent; color: {c('text-disabled')}; }}
QPushButton#sidebarNavButton {{
    background: transparent; border: 1px solid transparent; color: {c('text-muted')};
    text-align: left; padding: 0 12px; min-height: {h}px; border-radius: {r}px; font-size: {body}px; font-weight: 500;
}}
QPushButton#sidebarNavButton:hover {{ background: {hover_bg}; color: {c('text')}; }}
QPushButton#sidebarNavButton:checked {{ background: {selected_bg}; color: {c('text')}; }}
QPushButton#linkButton {{ background: transparent; border: none; color: {c('accent')}; padding: 0 4px; min-height: 0; }}
QPushButton#linkButton:hover {{ text-decoration: underline; }}

/* ---------- Tool buttons & ribbon controls ---------- */
QToolButton {{
    min-height: {h}px; padding: 0 {pad_x - 4}px; border-radius: {r}px;
    color: {c('text')}; background: transparent; border: 1px solid transparent; font-size: {sub}px;
}}
QToolButton:hover {{ background: {hover_bg}; border-color: transparent; }}
QToolButton:pressed {{ background: {active_bg}; }}
QToolButton:checked {{ color: {c('text')}; background: {selected_bg}; }}
QToolButton:disabled {{ color: {c('text-disabled')}; }}
QToolButton[popupMode="2"] {{ padding-right: 18px; }}
QToolButton::menu-indicator {{ image: {u('chevron-down-muted')}; subcontrol-origin: padding; subcontrol-position: right center; width: 10px; height: 10px; right: 5px; }}
QToolButton::menu-indicator:pressed, QToolButton::menu-indicator:open {{ top: 0px; left: 0px; }}
QToolButton#iconButton {{ padding: 0; min-width: {h}px; max-width: {h}px; min-height: {h}px; max-height: {h}px; border-radius: {r}px; }}
QToolButton#iconButton[popupMode="2"] {{ padding: 0; }}
QToolButton#iconButton::menu-indicator {{ image: none; width: 0px; }}
QToolButton#outlineButton {{ background: {control_bg}; }}
QToolButton#outlineButton:hover {{ background: {hover_bg}; }}
QToolButton#outlineButton:checked {{ background: {active_bg}; }}

QToolButton#commandRowTab {{
    min-height: 28px; max-height: 30px; padding: 0 12px;
    border: 1px solid transparent; border-radius: 14px;
    color: {c('text-muted')}; background: transparent; font-size: {body}px; font-weight: 500;
}}
QToolButton#commandRowTab:hover {{ color: {c('text')}; background: {hover_bg}; }}
QToolButton#commandRowTab:checked {{ color: {c('text')}; background: {selected_bg}; }}

QToolButton#ribbonLargeButton {{
    min-width: 54px; min-height: 60px; max-height: 64px; padding: 4px 6px;
    border-radius: {r_sm}px; border: 1px solid transparent;
    color: {c('text')}; background: transparent; font-size: {caption}px;
}}
QToolButton#ribbonLargeButton:hover {{ background: {hover_bg}; }}
QToolButton#ribbonLargeButton:pressed {{ background: {active_bg}; }}
QToolButton#ribbonLargeButton:checked {{ color: {c('text')}; background: {selected_bg}; }}
QToolButton#ribbonLargeButton:disabled {{ color: {c('text-disabled')}; }}

QToolButton#ribbonSmallButton {{
    min-height: 24px; max-height: 26px; padding: 0 7px;
    border-radius: {r_sm}px; border: 1px solid transparent;
    color: {c('text')}; background: transparent; font-size: {sub}px;
}}
QToolButton#ribbonSmallButton:hover {{ background: {hover_bg}; }}
QToolButton#ribbonSmallButton:pressed {{ background: {active_bg}; }}
QToolButton#ribbonSmallButton:checked {{ color: {c('text')}; background: {selected_bg}; }}
QToolButton#ribbonSmallButton:disabled {{ color: {c('text-disabled')}; }}

QToolButton#popoverRow {{
    min-height: 32px; padding: 0 12px; border-radius: 16px; border: 1px solid transparent;
    text-align: left; color: {c('text')}; background: transparent; font-size: {body}px;
}}
QToolButton#popoverRow:hover {{ background: {hover_bg}; }}
QToolButton#popoverRow:pressed {{ background: {active_bg}; }}
QToolButton#popoverRow:disabled {{ color: {c('text-disabled')}; }}

QToolButton#filterChip, QPushButton#filterChip {{
    border: 1px solid transparent; border-radius: 14px; padding: 0 12px;
    min-height: 28px; max-height: 28px; color: {c('text-muted')}; background: transparent;
    font-size: {sub}px; font-weight: 500;
}}
QToolButton#filterChip:hover, QPushButton#filterChip:hover {{ background: {hover_bg}; color: {c('text')}; }}
QToolButton#filterChip:checked, QPushButton#filterChip:checked {{ color: {c('text')}; background: {selected_bg}; }}

QGraphicsView#whiteboardView {{ background: transparent; border: none; }}
QPlainTextEdit#notesEditor, QTextBrowser#notesPreview {{ {font_decl} font-size: {body + 2}px; }}
QPlainTextEdit#notesEditor {{ padding: 12px 16px; background: transparent; border: none; border-radius: 0; }}
QTextBrowser#notesPreview {{ padding: 12px 12px; background: transparent; border: none; border-radius: 0; }}

/* ---------- Home start tiles & Onboarding cards ---------- */
QPushButton#actionTile, QPushButton#actionTilePrimary {{
    background: {c('surface')}; border: 1px solid transparent; border-radius: {rl}px;
    text-align: left; padding: 0; min-height: 84px;
}}
QPushButton#actionTile:hover {{ background: {hover_bg}; }}
QPushButton#actionTilePrimary {{ border: 1px solid {c('accent')}; background: {tint}; }}
QPushButton#actionTilePrimary:hover {{ border-color: {c('accent-hover')}; }}
QToolButton#tileIcon {{ background: {c('surface-elevated')}; border: 1px solid transparent; border-radius: {r}px; min-width: 40px; max-width: 40px; min-height: 40px; max-height: 40px; padding: 0; }}
QLabel#tileTitle {{ color: {c('text')}; font-size: {section}px; font-weight: 600; }}
QLabel#tileDesc {{ color: {c('text-muted')}; font-size: {sub}px; }}

QPushButton#choiceCard {{ background: {c('surface')}; border: 1px solid transparent; border-radius: 18px; padding: 0; min-height: 84px; max-height: 84px; }}
QPushButton#choiceCard:hover {{ background: {hover_bg}; }}
QPushButton#choiceCard:checked {{ background: {tint}; border-color: {c('accent')}; }}
QPushButton#choiceCard:focus {{ border-color: {c('accent')}; }}
QToolButton#cardPicture {{ background: transparent; border: none; padding: 0; min-width: 18px; max-width: 18px; min-height: 18px; max-height: 18px; }}
QToolButton#rowTile {{ background: {c('surface-elevated')}; border: none; border-radius: 10px; padding: 0; min-width: 28px; max-width: 28px; min-height: 28px; max-height: 28px; }}
QToolButton#rowTile[tone="success"] {{ background: {c('success-bg')}; }}
QToolButton#rowTile[tone="warning"] {{ background: {c('warning-bg')}; }}
QToolButton#rowTile[tone="error"] {{ background: {c('error-bg')}; }}
QListWidget#cardList {{ background: {c('surface')}; border: none; border-radius: 18px; padding: 5px; outline: none; font-size: {body}px; }}
QListWidget#cardList::item {{ color: {c('text-muted')}; padding: 0 9px; margin: 0; border-radius: 14px; border: 1px solid transparent; }}
QListWidget#cardList::item:hover {{ background: {hover_bg}; }}
QListWidget#cardList::item:selected {{ background: {selected_bg}; color: {c('text')}; }}
QListWidget#cardList:focus::item:selected {{ border-color: {c('accent')}; }}
QLabel#rowTitle {{ color: {c('text')}; font-size: {body}px; font-weight: 500; min-height: 20px; }}
QLabel#rowLine {{ color: {c('text-muted')}; font-size: 11px; min-height: 16px; }}
QLabel#formLabel {{ color: {c('text-muted')}; font-size: {sub}px; font-weight: 500; }}
QFrame#noteCard {{ background: {selected_bg}; border: none; border-radius: 14px; }}
QScrollArea#bareScroll, QScrollArea#bareScroll > QWidget > QWidget#bareBody {{ background: transparent; border: none; }}
QLabel#kbd {{
    color: {c('text')}; background: {c('surface-elevated')}; border: none;
    border-radius: 8px; padding: 3px 9px; font-size: {sub}px; font-weight: 500;
}}
QListWidget#recentsList {{ background: transparent; }}
QListWidget#recentsList::item {{ padding: 8px 12px; margin: 2px 0; border-radius: {r_sm}px; border: 1px solid transparent; }}
QListWidget#recentsList::item:hover {{ background: {hover_bg}; }}
QListWidget#recentsList::item:selected {{ background: {selected_bg}; color: {c('text')}; }}

/* ---------- Settings: grouped sidebar and folding blocks (v2.4.2) ---------- */
QListWidget#settingsNav, QDialog QListWidget#settingsNav {{ background: transparent; border: none; border-radius: 0; padding: 0; outline: none; }}
QListWidget#settingsNav::item {{ padding: 0 10px; min-height: {row}px; margin: 0; border-radius: {r_row}px; border: 1px solid transparent; }}
QListWidget#settingsNav::item:hover {{ background: {hover_bg}; }}
QListWidget#settingsNav::item:selected {{ background: {selected_bg}; color: {c('text')}; }}
QListWidget#settingsNav::item:disabled {{ color: {c('text-muted')}; background: transparent; }}
QFrame#settingsFold {{ background: {c('surface')}; border: none; border-radius: {rl}px; }}
QToolButton#foldHeader {{ text-align: left; padding: 4px 14px; border: 1px solid transparent; border-radius: {r}px;
    background: transparent; color: {c('text')}; font-weight: 600; }}
QToolButton#foldHeader:hover {{ background: {hover_bg}; }}
QToolButton#foldHeader:focus {{ border: 1px solid {c('accent')}; }}
QWidget#foldBody {{ background: transparent; }}

/* ---------- Segmented switches: a sunken pill holding pills ---------- */
QFrame#segmented {{ background: {c('surface-sunken')}; border: none; border-radius: {h // 2 + 3}px; }}
QFrame#segmented QToolButton {{ border: 1px solid transparent; border-radius: {h // 2}px; color: {c('text-muted')}; background: transparent; padding: 0 {pad_x - 5}px; min-height: {h - 2}px; max-height: {h - 2}px; font-size: {body}px; font-weight: 500; }}
QWidget#notesRibbonGroup QFrame#segmented {{ border-radius: 14px; }}
QWidget#notesRibbonGroup QFrame#segmented QToolButton {{ padding: 0 8px; min-height: 22px; max-height: 22px; border-radius: 12px; }}
QFrame#segmented QToolButton:hover {{ color: {c('text')}; }}
QFrame#segmented QToolButton:checked {{ color: {c('text')}; background: {selected_bg}; }}
/* ---------- A running show ---------- */
QFrame#showBar, QFrame#showStrip, QFrame#showTools {{ background: transparent; border: none; }}
QFrame#showBar QLabel#showTime {{ color: {c('text')}; font-size: {body}px; font-weight: 500; padding-right: 6px; }}
QFrame#showBar QPushButton, QFrame#showBar QToolButton#showMenuButton {{ min-height: 34px; max-height: 34px; border: 1px solid transparent; border-radius: 18px; background: {control_bg}; color: {c('text')}; padding: 0 15px; font-weight: 500; }}
QFrame#showBar QPushButton:hover, QFrame#showBar QToolButton#showMenuButton:hover {{ background: {hover_bg}; }}
QFrame#showBar QPushButton#primaryButton {{ color: {c('on-accent')}; background: {c('accent')}; }}
QFrame#showBar QPushButton#dangerButton {{ color: {c('error')}; background: {c('error-bg')}; }}
QFrame#showBar QToolButton[opensMenu="true"] {{ padding-right: 28px; }}
QFrame#showBar QToolButton[opensMenu="true"]::menu-indicator {{ right: 12px; }}
QLabel#showLive {{ color: {c('error')}; background: {c('error-bg')}; border: none; border-radius: 12px; min-height: 24px; max-height: 24px; padding: 0 10px; font-size: {sub}px; font-weight: 500; }}
QLabel#bigTime {{ color: {c('text')}; font-size: 60px; font-weight: 600; }}
QLabel#bigTime[short="true"] {{ font-size: 36px; }}
QPushButton#timeTarget {{ min-height: 24px; max-height: 24px; padding: 0; border: none; background: transparent; color: {c('text-muted')}; font-size: 15px; font-weight: 400; text-align: left; }}
QPushButton#timeTarget:hover {{ color: {c('text')}; }}
QLabel#timeLine {{ color: {c('text-muted')}; font-size: {sub}px; }}
QLabel#timeLine[pacing="amber"] {{ color: {c('warning')}; }}
QLabel#timeLine[pacing="red"] {{ color: {c('error')}; }}
QPushButton#roundButton {{ min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px; padding: 0; border-radius: 16px; background: transparent; color: {c('text-muted')}; }}
QPushButton#roundButton:hover {{ background: {hover_bg}; color: {c('text')}; }}
QTextBrowser#presenterNotes {{ background: transparent; border: none; padding: 0; }}
QPushButton#nextCard {{ min-height: 0; border: 1px solid transparent; border-radius: 28px; background: {control_bg}; }}
QPushButton#nextCard:hover {{ background: {hover_bg}; }}
QLabel#nextLine {{ color: {c('text-muted')}; font-size: {body}px; }}
QLabel#nextWhat {{ color: {c('text')}; font-size: 22px; font-weight: 600; }}
QFrame#showTools QPushButton {{ min-height: 34px; max-height: 34px; border: 1px solid transparent; border-radius: 18px; padding: 0 12px; background: transparent; color: {c('text')}; font-size: {body}px; font-weight: 500; }}
QFrame#showTools QPushButton:hover {{ background: {hover_bg}; }}
QFrame#showTools QPushButton:checked {{ background: {selected_bg}; }}
QFrame#showTools QPushButton#showBack {{ background: {control_bg}; }}
QFrame#showTools QPushButton#showBack:hover {{ background: {hover_bg}; }}
QFrame#showTools QPushButton#primaryButton {{ color: {c('on-accent')}; background: {c('accent')}; }}
QFrame#showTools QPushButton#primaryButton:hover {{ background: {c('accent-hover')}; }}
QFrame#showBar QPushButton:focus, QFrame#showTools QPushButton:focus, QPushButton#roundButton:focus, QFrame#showBar QToolButton#showMenuButton:focus {{ border: 2px solid {c('accent')}; }}
QSplitter#presenterSplit::handle {{ background: transparent; }}
QToolButton#modeTabButton {{ border: 1px solid transparent; border-radius: 14px; min-height: 28px; max-height: 28px; padding: 0 {pad_x - 1}px; background: transparent; color: {c('text-muted')}; font-size: {body}px; font-weight: 500; }}
QToolButton#modeTabButton:hover {{ background: {hover_bg}; color: {c('text')}; }}
QToolButton#modeTabButton:checked {{ background: {selected_bg}; color: {c('text')}; }}

/* ---------- Command bar, typography labels & pane chrome ---------- */
QFrame#commandBar {{ background: transparent; border: none; }}
QFrame#commandDivider {{ background: {c('border')}; border: none; min-width: 1px; max-width: 1px; margin: 6px 4px; }}
QFrame#paneHeader {{ background: transparent; border: none; }}
QLabel#crumbTitle, QLabel#openName {{ color: {c('text')}; font-size: {body}px; font-weight: 500; }}
QLabel#openName {{ padding-left: 8px; }}
QPushButton#panelTab, QToolButton#panelTab {{ min-height: 28px; max-height: 28px; border: 1px solid transparent; border-radius: 15px; padding: 0 12px; background: transparent; color: {c('text-muted')}; font-size: {body}px; font-weight: 500; }}
QToolButton#panelTab {{ padding: 0 8px; }}
QPushButton#panelTab:hover, QToolButton#panelTab:hover {{ color: {c('text')}; background: {hover_bg}; }}
QPushButton#panelTab:checked, QToolButton#panelTab:checked {{ color: {c('text')}; background: {selected_bg}; }}
QPushButton#panelTab:focus, QToolButton#panelTab:focus {{ border: 1px solid {c('accent')}; }}
QTreeWidget#fileTree, QTreeWidget#fileTree::item, QTreeWidget#fileTree::item:hover, QTreeWidget#fileTree::item:selected {{ background: transparent; }}
QTreeWidget#fileTree::item {{ padding: 0; min-height: 30px; }}
QLabel#ribbonGroupCaption {{ color: {c('text-muted')}; font-size: {caption}px; font-weight: 500; }}
QLabel#ribbonGroupCaptionContextual {{ color: {c('text')}; font-size: {caption}px; font-weight: 600; }}
QLabel#eyebrowPill {{ color: {c('text')}; background: {selected_bg}; border: none; border-radius: {r_sm}px; padding: 2px 10px; font-size: {caption}px; font-weight: 600; letter-spacing: 0.6px; }}
QLabel#chip, QToolButton#chip {{ color: {c('text-muted')}; background: {control_bg}; border: 1px solid transparent; border-radius: {r_sm}px; padding: 1px 9px; font-size: {caption}px; font-weight: 500; }}
QLabel#chipAccent {{ color: {c('accent')}; background: {tint}; border: 1px solid transparent; border-radius: {r_sm}px; padding: 1px 9px; font-size: {caption}px; font-weight: 500; }}
QLabel#chipSuccess, QToolButton#chipSuccess {{ color: {c('success')}; background: {c('success-bg')}; border: 1px solid transparent; border-radius: {r_sm}px; padding: 1px 9px; font-size: {caption}px; font-weight: 500; }}
QLabel#chipWarning, QToolButton#chipWarning {{ color: {c('warning')}; background: {c('warning-bg')}; border: 1px solid transparent; border-radius: {r_sm}px; padding: 1px 9px; font-size: {caption}px; font-weight: 500; }}
QLabel#chipError {{ color: {c('error')}; background: {c('error-bg')}; border: 1px solid transparent; border-radius: {r_sm}px; padding: 1px 9px; font-size: {caption}px; font-weight: 500; }}
QLabel#chipLive {{ color: {c('live')}; background: {c('live-bg')}; border: 1px solid transparent; border-radius: {r_sm}px; padding: 1px 9px; font-size: {caption}px; font-weight: 500; }}
QToolButton#chip:hover, QToolButton#chipSuccess:hover, QToolButton#chipWarning:hover {{ background: {hover_bg}; }}
QLabel#chip, QLabel#chipAccent, QLabel#chipSuccess, QLabel#chipWarning, QLabel#chipError, QLabel#chipLive,
QToolButton#chip, QToolButton#chipSuccess, QToolButton#chipWarning {{ min-height: 20px; max-height: 20px; border-radius: 12px; }}
QFrame#workspacePicker QToolButton {{ min-height: 22px; max-height: 22px; border-radius: 12px; }}
QLabel#mutedLabel, QLabel#captionLabel {{ color: {c('text-muted')}; }}
QLabel#captionLabel {{ font-size: {caption}px; }}
QLabel#fieldLabel {{ color: {c('text')}; font-size: {sub}px; font-weight: 600; }}
QLabel#positionLabel {{ color: {c('text')}; font-size: {sub}px; font-weight: 600; }}
QLabel#sectionTitle {{ color: {c('text')}; font-size: {section}px; font-weight: 600; }}
QDialog[roundWindow="true"] {{ background: transparent; }}
QDialog[roundWindow="true"] QPushButton {{ font-size: {sub}px; padding: 0 12px; }}
QLabel#shellTitle {{ color: {c('text')}; font-size: 20px; font-weight: 600; }}
QToolButton#paletteGlass {{ background: transparent; border: none; padding: 0; min-width: 0; min-height: 0; }}
QLabel#kbdSmall {{ color: {c('text')}; background: {c('surface-elevated')}; border-radius: 8px; padding: 3px 8px; font-size: 11px; }}
QDialog QPlainTextEdit#codeSide {{ padding: 8px 0; border-radius: 18px; }}
QPlainTextEdit#reportText {{ padding: 8px 4px; border-radius: 18px; font-family: "Cascadia Mono", "Cascadia Code", "JetBrains Mono", "Consolas", monospace; font-size: {sub}px; }}
QFrame#formulaView, QWidget#inkBox {{ background: {c('surface-sunken')}; border: 1px solid {c('accent')}; border-radius: {rl}px; }}
QWidget#inkBox {{ border-color: {c('border')}; }}
QLabel#formulaText {{ font-size: {heading}px; font-weight: 600; background: transparent; }}
QToolButton#symbolKey {{ background: {control_bg}; border: none; border-radius: 10px; min-width: 32px; max-width: 32px; min-height: 30px; max-height: 30px; padding: 0; }}
QToolButton#symbolKey:hover {{ background: {active_bg}; }}
QListWidget#matchList {{ background: transparent; border: none; padding: 0; }}
QListWidget#matchList::item {{ background: {control_bg}; border-radius: 13px; padding: 0 10px; margin: 0; }}
QListWidget#matchList::item:selected {{ background: {tint}; color: {c('accent')}; }}
QLabel#clipStage {{ background: {c('surface-sunken')}; border-radius: {rl}px; }}
QToolButton#playButton {{ background: {c('surface-elevated')}; border: 1px solid transparent; border-radius: 15px; min-width: 28px; max-width: 28px; min-height: 28px; max-height: 28px; padding: 0; }}
QToolButton#playButton:hover {{ background: {active_bg}; }}
QToolButton#playButton:focus {{ border-color: {c('accent')}; }}
QFrame#shellLine {{ background: {c('border')}; border: none; }}
QLabel#shellPurpose {{ color: {c('text-muted')}; }}
QToolButton#shellClose {{ min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px; padding: 0; border-radius: 15px; }}
QTreeWidget#findResults::item, QTreeWidget#findResults::item:hover, QTreeWidget#findResults::item:selected {{ background: transparent; padding: 0; min-height: 0; }}
QLineEdit#paletteQuery, QLineEdit#paletteQuery:focus {{ background: transparent; border: none; padding: 0; font-size: 15px; font-weight: 600; }}
QDialog QListWidget#paletteResults {{ background: transparent; border: none; border-radius: 0; padding: 0; }}
QListWidget#paletteResults::item, QListWidget#paletteResults::item:hover, QListWidget#paletteResults::item:selected {{ background: transparent; padding: 0; min-height: 0; }}
QLabel#dialogTitle {{ color: {c('text')}; font-size: {dialog_title}px; font-weight: 600; }}
QLabel#headingTitle {{ color: {c('text')}; font-size: {heading}px; font-weight: 600; }}
QLabel#greetingTitle, QLabel#heroTitle {{ color: {c('text')}; font-size: {greeting}px; font-weight: 600; }}
QLabel#heroSubtitle {{ color: {c('text-muted')}; font-size: {body}px; }}

QFrame#toolbarStrip, QFrame#tabStrip, QFrame#subStrip {{ background: transparent; border: none; }}
QFrame#stageControlBar {{ background: {control_bg}; border: none; border-radius: {r_xl}px; }}
QFrame#floatingBar {{ background: {c('surface-elevated')}; border: none; border-radius: 22px; }}
QFrame#stagePill {{ background: {c('surface-elevated')}; border: none; border-radius: 23px; }}
QToolButton#floatingBarButton {{ min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px; padding: 0; background: transparent; border: 1px solid transparent; border-radius: 16px; }}
QToolButton#floatingBarButton:hover {{ background: {hover_bg}; }}
QToolButton#floatingBarButton:checked {{ background: {active_bg}; }}
QToolButton#floatingBarButton:focus {{ border-color: {c('accent')}; }}
QToolButton[noArrow="true"]::menu-indicator {{ image: none; width: 0px; }}
QFrame#annotationPalette {{ background: {c('surface-elevated')}; border: none; border-radius: {r_pop}px; }}
QLabel#metricChip {{ color: {c('text')}; background: {control_bg}; border: none; border-radius: {r_sm}px; padding: 2px 9px; font-size: {caption}px; font-weight: 600; }}
QFrame#paletteSeparator {{ background: {c('border')}; border: none; }}
QToolButton#brushDot {{ border: 1px solid transparent; border-radius: 15px; padding: 0; background: transparent; min-height: 0; }}
QToolButton#brushDot:hover {{ background: {hover_bg}; }}
QToolButton#brushDot:checked {{ background: {active_bg}; border: 1px solid {c('text')}; }}
QFrame#cardSurface {{ background: {c('surface')}; border: none; border-radius: {rl}px; }}
QFrame#cardElevated {{ background: {c('surface-elevated')}; border: none; border-radius: {rl}px; }}
QFrame#composerFrame {{ background: {c('surface')}; border: 1px solid {c('border')}; border-radius: {r_xl}px; }}
QFrame#composerFrame:focus-within {{ border: 1px solid {c('accent')}; }}
QFrame#hairline {{ background: {c('border')}; border: none; min-height: 1px; max-height: 1px; }}

/* Banners & Toasts */
QFrame#bannerSuccess {{ color: {c('success')}; background: {c('success-bg')}; border: none; }}
QFrame#bannerWarning {{ color: {c('warning')}; background: {c('warning-bg')}; border: none; }}
QFrame#bannerError {{ color: {c('error')}; background: {c('error-bg')}; border: none; }}
QFrame#bannerInfo {{ color: {c('text')}; background: {tint}; border: none; }}
QWidget#stagePane QFrame#bannerInfo {{ background: {control_bg}; }}
QWidget#stagePane QFrame#bannerInfo, QWidget#stagePane QFrame#bannerWarning, QWidget#stagePane QFrame#bannerError {{ border-radius: {r_sm}px; }}
QDialog QFrame#bannerSuccess, QDialog QFrame#bannerWarning, QDialog QFrame#bannerError, QDialog QFrame#bannerInfo {{ border-radius: {r}px; }}
QFrame#bannerSuccess QLabel {{ color: {c('success')}; font-size: {sub}px; }}
QFrame#bannerWarning QLabel {{ color: {c('warning')}; font-size: {sub}px; }}
QFrame#bannerError QLabel {{ color: {c('error')}; font-size: {sub}px; }}
QFrame#bannerInfo QLabel {{ color: {c('text')}; font-size: {sub}px; }}
QFrame#toast {{ background: {c('surface-elevated')}; border: 1px solid {c('border')}; border-radius: {rl}px; }}

/* ---------- Tabs: pills, grey when selected ---------- */
QTabWidget::pane {{ border: none; background: transparent; }}
QTabWidget::tab-bar {{ left: 0px; }}
QTabBar {{ background: transparent; qproperty-drawBase: 0; }}
QTabBar::tab {{
    min-height: {tab_h - 8}px; padding: 0 {pad_x}px; margin: 3px 2px 3px 0;
    color: {c('text-muted')}; background: transparent; font-size: {body}px; font-weight: 500;
    border: 1px solid transparent; border-radius: {(tab_h - 6) // 2}px;
}}
QTabBar::tab:hover {{ color: {c('text')}; background: {hover_bg}; }}
QTabBar::tab:selected {{ color: {c('text')}; background: {selected_bg}; }}
QTabBar::tab:disabled {{ color: {c('text-disabled')}; }}
QTabBar::close-button {{ image: {u('close-muted')}; subcontrol-position: right; width: 14px; height: 14px; margin: 2px; border-radius: 7px; }}
QTabBar::close-button:hover {{ image: {u('close-text')}; background: {hover_bg}; }}
QTabBar::scroller {{ width: 22px; }}
QTabBar#labTabs::scroller {{ width: 0px; }}  /* the wheel and "All open tabs" reach the others */
QTabBar QToolButton {{ background: {control_bg}; border: none; min-height: 0; padding: 0; border-radius: {r_sm}px; }}

/* ---------- Inputs ---------- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    min-height: {h}px; padding: 0 13px; border-radius: {r}px;
    color: {c('text')}; background: {c('surface-sunken')}; border: 1px solid transparent;
    selection-background-color: {c('ed-selection')}; selection-color: {c('text')};
    font-size: {body}px;
}}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {{ border-color: {c('border')}; }}
QLineEdit:focus, QLineEdit:focus:hover, QSpinBox:focus, QSpinBox:focus:hover, QDoubleSpinBox:focus, QDoubleSpinBox:focus:hover, QComboBox:focus, QComboBox:focus:hover {{ border: 2px solid {c('accent')}; padding: 0 12px; }}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ color: {c('text-disabled')}; }}
QLineEdit:disabled {{ placeholder-text-color: {c('text-muted')}; }}
QLineEdit#commandSearchBox {{
    min-height: 26px; max-height: 26px; border-radius: 14px;
    background: {control_bg}; padding: 0 12px; font-size: {body}px;
}}
QLineEdit#commandSearchBox:hover {{ background: {hover_bg}; }}
QLineEdit#commandSearchBox:focus, QLineEdit#commandSearchBox:focus:hover {{ border: 2px solid {c('accent')}; }}
QComboBox {{ padding-right: 28px; }}
QComboBox:focus {{ padding-right: 27px; }}
QComboBox::drop-down {{ border: none; width: 26px; subcontrol-origin: padding; subcontrol-position: center right; }}
QComboBox#ribbonCombo {{ padding-left: 11px; padding-right: 6px; }}
QComboBox#ribbonCombo:focus {{ padding-left: 10px; padding-right: 5px; }}
QComboBox#ribbonCombo::drop-down {{ width: 24px; }}
QComboBox::down-arrow {{ image: {u('chevron-down-muted')}; width: 11px; height: 11px; }}
QComboBox QAbstractItemView {{ background: {c('surface')}; color: {c('text')}; border: 1px solid {c('border')}; border-radius: {r_sm}px; padding: 6px; outline: 0; selection-background-color: {selected_bg}; selection-color: {c('text')}; }}
QComboBox#headerCombo {{ min-height: 26px; max-height: 26px; border-radius: 14px; padding: 0 22px 0 8px; font-size: {sub}px; }}
QComboBox#backendPill {{ min-height: 22px; max-height: 22px; border-radius: 12px; padding: 0 20px 0 10px; font-size: {sub}px; color: {c('success')}; background: {c('success-bg')}; }}
QComboBox#backendPill:focus {{ padding: 0 19px 0 9px; }}
QComboBox#backendPill::drop-down {{ width: 18px; }}
QComboBox#headerCombo:focus {{ padding: 0 21px 0 7px; }}
QSpinBox, QDoubleSpinBox {{ padding-right: 22px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-origin: border; subcontrol-position: top right; width: 22px; border: none; background: transparent; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-origin: border; subcontrol-position: bottom right; width: 22px; border: none; background: transparent; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: {u('chevron-up-muted')}; width: 9px; height: 9px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: {u('chevron-down-muted')}; width: 9px; height: 9px; }}

QPlainTextEdit, QTextEdit, QTextBrowser {{
    color: {c('text')}; background: transparent; border: none;
    selection-background-color: {c('ed-selection')}; selection-color: {c('text')};
}}
QDialog QPlainTextEdit, QDialog QTextEdit, QDialog QTextBrowser {{ background: {c('surface-sunken')}; border: 1px solid transparent; border-radius: {r}px; padding: 6px; }}

QCheckBox, QRadioButton {{ color: {c('text')}; spacing: 10px; background: transparent; font-size: {body}px; }}
QCheckBox:disabled, QRadioButton:disabled {{ color: {c('text-disabled')}; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {c('border-strong')}; border-radius: 6px; background: transparent; }}
QCheckBox::indicator:hover {{ border-color: {c('accent')}; }}
QCheckBox::indicator:checked {{ background: {c('accent')}; border-color: {c('accent')}; image: {u('check-on-accent')}; }}
QListView::indicator, QTreeView::indicator, QTableView::indicator {{ width: 14px; height: 14px; border: 1px solid {c('border-strong')}; border-radius: 5px; background: transparent; }}
QListView::indicator:checked, QTreeView::indicator:checked, QTableView::indicator:checked {{ background: {c('accent')}; border-color: {c('accent')}; image: {u('check-on-accent')}; }}
QRadioButton::indicator {{ width: 16px; height: 16px; border: 1px solid {c('border-strong')}; border-radius: 9px; background: transparent; }}
QRadioButton::indicator:checked {{ border: 1px solid {c('accent')}; background: {c('surface-elevated')}; image: {u('dot-accent')}; }}

QSlider::groove:horizontal {{ height: 4px; background: {c('border')}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {c('accent')}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -6px 0; border-radius: 7px; background: {c('surface-elevated')}; border: 2px solid {c('accent')}; }}

QProgressBar {{ min-height: 8px; max-height: 8px; border: none; border-radius: 4px; background: {c('surface-sunken')}; color: transparent; }}
QProgressBar::chunk {{ background: {c('accent')}; border-radius: 4px; }}
QProgressBar[pacing="amber"]::chunk {{ background: {c('warning')}; }}
QProgressBar[pacing="red"]::chunk {{ background: {c('error')}; }}

QGroupBox {{ color: {c('text')}; background: {c('surface')}; border: none; border-radius: {rl}px; margin-top: 14px; padding: 12px 10px 8px 10px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 6px; color: {c('text-muted')}; font-size: {sub}px; }}

/* ---------- Item views ---------- */
QTreeView, QTableView, QListView, QListWidget, QTreeWidget, QTableWidget {{
    color: {c('text')}; background: transparent; border: none; outline: 0;
    alternate-background-color: transparent;
    selection-background-color: {selected_bg}; selection-color: {c('text')};
    gridline-color: {c('border')};
    font-size: {sub}px;
}}
QDialog QTreeView, QDialog QTableView, QDialog QListView, QDialog QListWidget, QDialog QTreeWidget {{ background: {c('surface')}; border: 1px solid transparent; border-radius: {rl}px; padding: 6px; }}
QTreeView::item, QListView::item, QListWidget::item {{ padding: 0 10px; min-height: {row}px; border-radius: {r_row}px; }}
QTreeView#problemRows {{ padding: 0 8px; }}
QTreeView#problemRows::item, QTreeView#problemRows::item:hover, QTreeView#problemRows::item:selected {{ background: transparent; }}
QTreeView::item:hover, QListView::item:hover, QListWidget::item:hover, QTableView::item:hover {{ background: {hover_bg}; }}
QTreeView::item:selected, QListView::item:selected, QListWidget::item:selected, QTableView::item:selected {{ background: {selected_bg}; color: {c('text')}; }}
QTreeView {{ show-decoration-selected: 0; }}
QTreeView::branch:selected, QTreeView::branch:hover {{ background: transparent; }}
QHeaderView {{ background: transparent; border: none; }}
QHeaderView::section {{ color: {c('text-muted')}; background: transparent; border: none; border-bottom: 1px solid {c('border')}; padding: 5px 10px; font-size: {caption}px; font-weight: 600; }}
QTableView#bareTable QHeaderView::section {{ border-bottom: none; padding: 5px 8px; }}
QTableView#bareTable::item {{ padding: 0 8px; }}
QTableCornerButton::section {{ background: transparent; border: none; }}

/* ---------- Scrollbars & splitters ---------- */
QScrollBar:vertical {{ width: 9px; background: transparent; margin: 2px 0; border: none; }}
QScrollBar:horizontal {{ height: 9px; background: transparent; margin: 0 2px; border: none; }}
QScrollBar::handle:vertical {{ min-height: 28px; background: {c('border')}; border-radius: 4px; margin: 2px; }}
QScrollBar::handle:horizontal {{ min-width: 28px; background: {c('border')}; border-radius: 4px; margin: 2px; }}
QScrollBar::handle:hover {{ background: {c('border-strong')}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QAbstractScrollArea::corner {{ background: transparent; border: none; }}
QSplitter {{ background: transparent; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:hover, QSplitter::handle:pressed {{ background: {c('border-strong')}; }}
QSplitter::handle:horizontal {{ width: 2px; margin: 0 4px; border-radius: 1px; }}
QSplitter::handle:vertical {{ height: 2px; margin: 4px 0; border-radius: 1px; }}

/* ---------- Status bar & tooltips ---------- */
QStatusBar {{ color: {c('text-muted')}; background: transparent; border: none; padding: 0 8px; font-size: {sub}px; max-height: 28px; }}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {c('text-muted')}; padding: 0 8px; font-size: {sub}px; }}
QStatusBar QToolButton {{ color: {c('text-muted')}; min-height: 20px; max-height: 20px; padding: 0 8px; font-size: {sub}px; border-radius: {r_sm}px; }}
QStatusBar QToolButton:hover {{ color: {c('text')}; background: {hover_bg}; }}
QStatusBar QToolButton#statusIcon {{ padding: 0 4px; }}
QStatusBar QLabel[warning="true"], QStatusBar QToolButton[warning="true"] {{ color: {c('warning')}; }}
QStatusBar QLabel[good="true"] {{ color: {c('success')}; }}
QStatusBar QLabel#statusSaved {{ color: {c('text-muted')}; }}
QStatusBar QLabel#statusDirty {{ color: {c('warning')}; }}
QStatusBar QLabel#statusSample {{ color: {c('warning')}; background: {c('warning-bg')}; border: none; border-radius: {r_sm}px; padding: 0 8px; font-size: {caption}px; font-weight: 600; }}
QSizeGrip {{ width: 10px; height: 10px; }}
QToolTip {{ color: {c('text')}; background: {c('surface-elevated')}; border: 1px solid {c('border')}; border-radius: {r_sm}px; padding: 5px 10px; font-size: {caption}px; }}

/* ---------- Keyboard focus ring (2 px accent) ---------- */
QPushButton:focus, QToolButton:focus {{ outline: none; }}
QPushButton:focus:!hover, QToolButton:focus:!hover {{ border: 2px solid {c('accent')}; }}
QTabBar:focus, QTableView:focus, QTreeView:focus {{ outline: none; }}

/* ---------- v2.0 welcome screen (spec 2.1 / 2.2) ---------- */
QScrollArea#welcomeScroll, QWidget#welcomeBody, QWidget#welcomeViewport, QWidget#homeColumn, QWidget#homePages,
QWidget#templateGrid, QWidget#readinessDetails {{ background: transparent; border: none; }}
QLineEdit#homeSearch {{ background: {c('surface')}; }}
QLabel#homeLine {{ color: {c('text-muted')}; font-size: {section}px; }}
QListWidget#projectsList {{ background: transparent; border: none; outline: none; padding: 0; font-size: {body}px; }}
QListWidget#projectsList::item {{ margin: 0; padding: 0; min-height: 0; }}
QPushButton[tall="true"] {{ min-height: {h + 2}px; border-radius: {h // 2 + 2}px; }}
QFrame#templateCard {{ background: {c('surface')}; border: none; border-radius: 18px; }}
QPushButton#templateRow {{ background: transparent; color: {c('text-muted')}; text-align: left; padding: 0 12px; }}
QPushButton#templateRow:hover {{ background: {hover_bg}; color: {c('text')}; }}
QPushButton#cardTitleButton, QPushButton#cardLineButton {{ background: transparent; border: none; border-radius: 4px; padding: 0; min-height: 0; text-align: left; }}
QPushButton#cardTitleButton {{ color: {c('text')}; font-size: 14px; font-weight: 500; }}
QPushButton#cardLineButton {{ color: {c('text-muted')}; font-size: 12px; font-weight: 400; }}
QPushButton#cardTitleButton:hover, QPushButton#cardLineButton:hover {{ text-decoration: underline; color: {c('text')}; }}
QLabel#resolvedPath {{ color: {c('text-muted')}; font-size: 11px; }}
QLabel#resolvedPath[state="error"] {{ color: {c('error')}; }}

/* ---------- v2.0 workspace chrome: command row + ribbon card (spec 2.4) ---------- */
QWidget#workspaceChrome, QWidget#ribbonCardHolder {{ background: transparent; }}
QFrame#commandRow {{ background: transparent; border: none; }}
QFrame#commandRow QToolButton {{ min-height: {round_btn}px; max-height: {round_btn}px; color: {c('text')}; background: transparent; border: 1px solid transparent; border-radius: {round_btn // 2 + 1}px; padding: 0 8px; font-size: {body}px; }}
QFrame#commandRow QToolButton:hover {{ background: {hover_bg}; }}
QFrame#commandRow QToolButton#commandRowHelp {{ padding: 0; }}
QFrame#commandRow QToolButton#commandRowHelp:checked {{ background: {selected_bg}; }}
QFrame#commandRow QToolButton#commandRowHelp::menu-indicator {{ image: none; width: 0px; }}
QFrame#commandRow QToolButton#searchButton {{ min-height: {big}px; max-height: {big}px; border-radius: {big // 2 + 1}px; background: {control_bg}; color: {c('text-muted')}; padding: 0 12px; text-align: left; }}
QFrame#commandRow QToolButton#searchButton:hover {{ background: {hover_bg}; color: {c('text')}; }}
QLabel#searchKey {{ color: {c('text-muted')}; font-size: {sub}px; background: transparent; }}
QFrame#commandRow QToolButton#outlineButton {{ min-height: {big}px; max-height: {big}px; border-radius: {big // 2 + 1}px; background: {control_bg}; color: {c('text-muted')}; padding: 0 13px; }}
QFrame#commandRow QToolButton#outlineButton:hover {{ background: {hover_bg}; color: {c('text')}; }}
QFrame#commandRow QToolButton#ribbonTab, QFrame#commandRow QToolButton#commandRowFile {{ min-height: {tab_pill}px; max-height: {tab_pill}px; border-radius: {tab_pill // 2 + 1}px; padding: 0 8px; color: {c('text-muted')}; font-weight: 500; }}
QFrame#commandRow QToolButton#ribbonTab:checked {{ color: {c('text')}; background: {selected_bg}; }}
QFrame#commandRow QToolButton#ribbonTab:hover, QFrame#commandRow QToolButton#commandRowFile:hover {{ color: {c('text')}; background: {hover_bg}; }}
QFrame#commandRow QPushButton#primaryButton {{ min-height: {big}px; max-height: {big}px; border-radius: {big // 2 + 1}px; padding: 0 13px; font-weight: 500; }}
QFrame#runSplit {{ background: {control_bg}; border: none; border-radius: {big // 2 + 1}px; }}
QFrame#runSplit QToolButton#runSplitMain {{ min-height: {big}px; max-height: {big}px; border: 1px solid transparent; border-radius: {big // 2 + 1}px; border-top-right-radius: 0; border-bottom-right-radius: 0; padding: 0 9px 0 13px; font-weight: 500; }}
QFrame#runSplit QToolButton#runSplitChevron {{ min-height: {big}px; max-height: {big}px; border: 1px solid transparent; border-radius: {big // 2 + 1}px; border-top-left-radius: 0; border-bottom-left-radius: 0; padding: 0 9px 0 6px; }}
QFrame#runSplit QToolButton#runSplitChevron::menu-indicator {{ image: none; width: 0px; }}
QFrame#ribbonCard QComboBox {{ min-height: 24px; max-height: 24px; border-radius: 13px; padding: 0 22px 0 10px; font-size: {sub}px; }}
QFrame#ribbonCard QComboBox:focus {{ padding: 0 21px 0 9px; }}
QLabel#commandRowProject {{ color: {c('text-muted')}; font-size: {sub}px; }}
QStackedWidget, QWidget#ribbonTabPage {{ background: transparent; }}
QFrame#ribbonGroup {{ background: transparent; border: none; }}
QLabel#ribbonGroupCaption {{ color: {c('text-muted')}; font-size: {caption}px; padding-bottom: 1px; }}
QLabel#ribbonGroupCaption[contextual="true"] {{ color: {c('text')}; font-weight: 600; }}
QFrame#ribbonGroup[contextual="true"] {{ background: {control_bg}; border-radius: {r}px; }}
QFrame#ribbonDivider {{ background: {c('border')}; border: none; margin: 6px 0 6px 0; }}
QToolButton#ribbonButton, QToolButton#ribbonButtonLarge, QToolButton#ribbonMoreButton {{ color: {c('text')}; background: transparent; border: 1px solid transparent; border-radius: {r_sm}px; padding: 1px 5px; font-size: {sub}px; }}
QToolButton#ribbonButtonLarge, QToolButton#ribbonMoreButton {{ padding: 3px 6px; min-width: 44px; min-height: 44px; }}
QToolButton#ribbonButton, QToolButton#ribbonButtonLarge[display="small"], QToolButton#ribbonButtonLarge[display="icon"] {{ min-height: 22px; max-height: 22px; min-width: 22px; padding: 0 5px; }}
QToolButton#ribbonButton:hover, QToolButton#ribbonButtonLarge:hover, QToolButton#ribbonMoreButton:hover {{ background: {hover_bg}; }}
QToolButton#ribbonButton:checked, QToolButton#ribbonButtonLarge:checked {{ background: {active_bg}; color: {c('text')}; }}
QToolButton#ribbonButton:disabled, QToolButton#ribbonButtonLarge:disabled {{ color: {c('text-disabled')}; }}
QToolButton#ribbonButton::menu-indicator, QToolButton#ribbonButtonLarge::menu-indicator, QToolButton#ribbonMoreButton::menu-indicator {{ image: none; width: 0; }}
QFrame#ribbonGroupPopup {{
    background: {c('surface')}; border: 1px solid {c('border')}; border-radius: {r_pop}px;
}}
QToolButton#ribbonDisplayChevron {{ background: transparent; border: none; border-radius: {r_sm}px; }}
QToolButton#ribbonDisplayChevron:hover {{ background: {hover_bg}; }}
QLabel#runToolchainStatus {{ color: {c('text-muted')}; font-size: {caption}px; }}

/* ---------- v2.0 AI Studio centered hero & mode pill ---------- */
QLabel#aiHeroHeading {{ font-size: 34px; font-weight: 600; color: {c('text')}; }}
QFrame#aiHeroComposer {{ background: {c('surface')}; border: 1px solid {c('border')}; border-radius: 24px; }}
QFrame#aiHeroComposer QPlainTextEdit {{
    background: transparent; border: none; padding: 2px 4px; color: {c('text')}; font-size: 14px;
}}
QFrame#aiHeroComposer QPlainTextEdit:focus {{ border: none; }}
QFrame#aiModePill {{ background: {c('surface-sunken')}; border: none; border-radius: 18px; }}
QFrame#aiModePill QPushButton {{
    background: transparent; border: 1px solid transparent; border-radius: 15px; min-height: 28px; max-height: 28px;
    padding: 0 14px; color: {c('text-muted')};
}}
QFrame#aiModePill QPushButton:hover {{ color: {c('text')}; background: {hover_bg}; }}
QFrame#aiModePill QPushButton:checked {{ background: {selected_bg}; color: {c('text')}; }}
QPushButton#aiPromptRow {{
    background: {c('surface')}; border: 1px solid transparent; border-radius: 18px; min-height: 44px; padding: 0 16px;
    text-align: left; color: {c('text')}; font-size: {body}px; font-weight: 500;
}}
QPushButton#aiPromptRow:hover {{ background: {hover_bg}; }}
QDialog QPushButton#plainButton:default {{ color: {c('text')}; background: {c('surface-elevated')}; border: 1px solid transparent; }}
QFrame#studioPopover QPushButton#plainButton, QFrame#studioPopover QToolButton#quickPick {{ background: {c('surface')}; }}
QFrame#studioPopover QPushButton#plainButton:hover, QFrame#studioPopover QToolButton#quickPick:hover {{ background: {hover_bg}; }}
QPushButton#roundPlus, QPushButton#roundSend {{
    min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px; padding: 0; border-radius: 16px;
}}
QFrame#aiHeroComposer QPushButton#roundPlus {{ background: {c('surface-elevated')}; }}
QFrame#aiHeroComposer QPushButton#roundPlus:hover {{ background: {active_bg}; }}
QPushButton#roundSend {{ min-width: 32px; max-width: 32px; min-height: 32px; max-height: 32px; border-radius: 17px; background: {c('accent')}; }}
QPushButton#roundSend:hover {{ background: {c('accent-hover')}; }}
QPushButton#roundSend:disabled {{ background: {c('surface-elevated')}; }}
QPushButton#wherePill {{ background: transparent; color: {c('attention')}; padding: 0 10px; font-size: {sub}px; }}
QPushButton#wherePill[safe="true"] {{ color: {c('success')}; }}
QPushButton#wherePill:hover {{ background: {hover_bg}; }}
QFrame#studioPane, QWidget#studioPane {{ background: {c('bg')}; border: none; border-radius: 20px; }}
QFrame#studioCard {{ background: {c('surface')}; border: none; border-radius: 20px; }}
QLabel#cardTitle {{ color: {c('text')}; font-size: 14px; font-weight: 600; }}
QLabel#bodyText {{ color: {c('text')}; font-size: {body}px; }}
QLabel#lessonBubble {{ color: {c('text')}; background: {c('accent-subtle')}; border-radius: 18px; padding: 10px 16px; font-size: {body}px; }}
QLabel#softText {{ color: {c('text-muted')}; font-size: {body}px; }}
QToolButton#stateTile {{ background: {c('accent-subtle')}; border: none; border-radius: 18px; padding: 0; min-width: 36px; max-width: 36px; min-height: 36px; max-height: 36px; }}
QToolButton#stateTile[tone="quiet"] {{ background: {c('surface-elevated')}; }}
QToolButton#stateTile[tone="success"] {{ background: {c('success-bg')}; }}
QToolButton#stateTile[tone="warning"] {{ background: {c('warning-bg')}; }}
QLabel#groupHeading {{ color: {c('text-muted')}; font-size: {sub}px; font-weight: 500; }}
QFrame#pinBox {{ background: {c('surface-sunken')}; border: none; border-radius: 16px; }}
QLabel#pinDigits {{ color: {c('accent')}; font-size: 24px; font-weight: 700; background: transparent; }}
QLabel#bigCode {{ color: {c('text')}; font-size: 24px; font-weight: 700; }}
QLabel#pageTitle {{ color: {c('text')}; font-size: 16px; font-weight: 600; }}
QWidget#plainPage {{ background: transparent; }}
QListWidget#shortcutList, QListWidget#shortcutList:focus {{ background: {c('surface')}; border: none; border-radius: 18px; padding: 6px; outline: none; }}
QListWidget#shortcutList::item, QListWidget#shortcutList::item:hover, QListWidget#shortcutList::item:selected {{ background: transparent; padding: 0; min-height: 0; }}
QFrame#keyBox {{ background: {c('surface-sunken')}; border: 1px solid {c('accent')}; border-radius: 16px; }}
QFrame#infoLine {{ background: {control_bg}; border: none; border-radius: 16px; }}
QFrame#infoLine[tone="success"] {{ background: {c('success-bg')}; }}
QFrame#infoLine[tone="warning"] {{ background: {c('warning-bg')}; }}
QFrame#infoLine[tone="error"] {{ background: {c('error-bg')}; }}
QLabel#infoText {{ color: {c('text')}; font-size: {sub}px; background: transparent; min-height: 18px; }}
QToolButton#infoIcon {{ background: transparent; border: none; padding: 0; min-width: 18px; max-width: 18px; min-height: 18px; max-height: 18px; }}
QScrollArea#cardScroll {{ background: {c('surface')}; border: none; border-radius: {rl}px; }}
QScrollArea#cardScroll > QWidget, QScrollArea#cardScroll > QWidget > QWidget {{ background: transparent; }}
QLabel#skillChip {{ color: {c('text')}; background: {c('surface-elevated')}; border-radius: 11px; padding: 0 11px; min-height: 24px; max-height: 24px; font-size: {body}px; font-weight: 500; }}
QLabel#attentionLine {{ color: {c('attention')}; font-size: {body}px; }}
QLabel#stepNumber {{ color: {c('text')}; background: {c('surface-elevated')}; border-radius: 13px; font-size: 12px; font-weight: 600; }}
QPlainTextEdit#studioText {{
    color: {c('text')}; background: {c('surface-sunken')}; border: 1px solid transparent; border-radius: 14px; padding: 8px 10px;
}}
QPlainTextEdit#studioText:focus {{ border-color: {c('accent')}; }}
QListWidget#studioList {{ background: transparent; border: none; outline: 0; padding: 0; }}
QComboBox#choicePill {{
    min-height: 28px; max-height: 28px; border-radius: 15px; padding: 0 2px 0 12px; background: transparent; font-weight: 500;
}}
QComboBox#choicePill::drop-down {{ width: 24px; }}
QComboBox#choicePill:hover, QComboBox#choicePill[open="true"] {{ background: {hover_bg}; border-color: transparent; }}
QComboBox#choicePill:focus {{ padding: 0 1px 0 11px; }}
QFrame#choiceCustom {{ background: {c('surface-elevated')}; border: none; border-radius: 16px; }}
QToolButton#quickPick {{
    min-height: 26px; max-height: 26px; padding: 0 9px; border: 1px solid transparent; border-radius: 14px;
    background: {c('surface-elevated')}; color: {c('text')}; font-size: 12px;
}}
QToolButton#quickPick:hover {{ background: {hover_bg}; }}
QFrame#studioPopover QToolButton#quickPick:checked {{ background: {active_bg}; }}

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
QDialog QPushButton[quiet="true"]:focus, QDialog QPushButton[quiet="true"]:focus:hover,
QDialog QPushButton#primaryButton[quiet="true"]:focus, QDialog QPushButton#primaryButton[quiet="true"]:focus:hover,
QDialog QPushButton[quiet="true"]:default:focus, QDialog QPushButton[quiet="true"]:default:focus:hover {{ border: 1px solid transparent; }}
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
QTabBar::tab:selected:focus {{
    border: 2px solid {c('accent')};
}}
QScrollArea#stageFilmstrip, QScrollArea#stageFilmstrip QWidget {{ background: transparent; {font_decl} }}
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
