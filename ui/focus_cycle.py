"""Focus zone cycling helper (v2.x B6): Lab -> Stage -> Bottom panel.

Skips hidden panes cleanly so keyboard navigation never lands on invisible widgets.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractButton, QWidget

from contracts.enums import FocusZone, WorkbenchMode


class FocusZoneCycler:
    """Cycles keyboard focus across the three primary workspace zones."""

    ZONE_ORDER: tuple[FocusZone, ...] = (
        FocusZone.WORKBENCH,
        FocusZone.STAGE,
        FocusZone.BOTTOM_PANEL,
    )

    @classmethod
    def is_zone_available(cls, window, zone: FocusZone) -> bool:
        if zone is FocusZone.WORKBENCH:
            wb = getattr(window, "workbench", None)
            return wb is not None and not wb.isHidden()
        if zone is FocusZone.STAGE:
            st = getattr(window, "stage", None)
            return st is not None and not st.isHidden()
        if zone is FocusZone.BOTTOM_PANEL:
            bp = getattr(window, "bottom_panel", None)
            return bp is not None and not bp.isHidden()
        return False

    @classmethod
    def available_zones(cls, window) -> list[FocusZone]:
        return [z for z in cls.ZONE_ORDER if cls.is_zone_available(window, z)]

    @staticmethod
    def _pick_focusable(candidates: list[Optional[QWidget]], fallback_root: Optional[QWidget] = None) -> Optional[QWidget]:
        for w in candidates:
            if w is not None and w.isEnabled() and not w.isHidden() and w.focusPolicy() != Qt.FocusPolicy.NoFocus:
                return w
        if fallback_root is not None:
            for btn in fallback_root.findChildren(QAbstractButton):
                if btn.isEnabled() and not btn.isHidden() and btn.focusPolicy() != Qt.FocusPolicy.NoFocus:
                    return btn
        return candidates[0] if candidates else None

    @classmethod
    def focus_widget_for(cls, window, zone: FocusZone) -> Optional[QWidget]:
        if zone is FocusZone.WORKBENCH:
            wb = window.workbench
            primary: Optional[QWidget] = None
            if wb.mode is WorkbenchMode.CODE:
                primary = getattr(wb, "editor", None)
            elif wb.mode is WorkbenchMode.NOTES and getattr(wb, "notes_view", None) is not None:
                primary = getattr(wb.notes_view, "editor", None)
            elif wb.mode is WorkbenchMode.BOARD:
                primary = getattr(wb, "whiteboard", None)
            elif wb.mode is WorkbenchMode.IMAGE:
                primary = getattr(wb, "image_view", None)
            return cls._pick_focusable([primary, getattr(wb, "btn_mode_code", None)], wb)
        if zone is FocusZone.STAGE:
            st = window.stage
            return cls._pick_focusable(
                [
                    getattr(st, "btn_start_end", None),
                    getattr(st, "btn_notes", None),
                    getattr(st, "canvas", None),
                    getattr(st, "filmstrip", None),
                ],
                st,
            )
        if zone is FocusZone.BOTTOM_PANEL:
            bp = window.bottom_panel
            if bp.is_collapsed:
                return cls._pick_focusable([getattr(bp, "btn_toggle", None)], bp)
            return cls._pick_focusable([getattr(bp, "tabs", None), getattr(bp, "btn_toggle", None)], bp)
        return None

    @classmethod
    def cycle(cls, window, current_zone: FocusZone, *, forward: bool = True) -> FocusZone:
        avail = cls.available_zones(window)
        if not avail:
            return current_zone
        if current_zone in avail:
            idx = avail.index(current_zone)
            nxt = avail[(idx + (1 if forward else -1)) % len(avail)]
        else:
            nxt = avail[0] if forward else avail[-1]
        target = cls.focus_widget_for(window, nxt)
        if target is not None:
            target.setFocus(Qt.FocusReason.TabFocusReason)
        return nxt
