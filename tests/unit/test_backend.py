from __future__ import annotations

from pathlib import Path
from typing import Mapping, Optional

import pytest

from contracts.enums import BackendMode, BlankKind
from contracts.errors import InternalError
from contracts.view_states import Capability
from domain.presentation_state import NavSnapshot
from infrastructure.powerpoint.backend import DeckInfo, ShowInfo, assert_backend


class _MinimalBackend:
    @property
    def mode(self) -> BackendMode:
        return BackendMode.NONE

    def open_deck(self, path: Path) -> DeckInfo:
        return DeckInfo(slide_count=1, title=path.name)

    def start_show(self, *, from_slide: Optional[int], windowed: bool) -> ShowInfo:
        return ShowInfo(slide_count=1, window_handle=None, applied_settings={})

    def read_state(self) -> NavSnapshot:
        return NavSnapshot(slide=1, slide_count=1, click_index=0, click_count=0)

    def next(self) -> None:
        return None

    def previous(self) -> None:
        return None

    def goto(self, slide: int) -> None:
        return None

    def first(self) -> None:
        return None

    def last(self) -> None:
        return None

    def set_blank(self, kind: BlankKind) -> None:
        return None

    def end_show(self) -> None:
        return None

    def close_deck(self) -> None:
        return None

    def window_handle(self) -> Optional[int]:
        return None

    def thumbnail(self, slide: int, width: int, height: int, dest: Path) -> Path:
        return dest

    def speaker_notes(self, slide: int) -> Optional[str]:
        return None

    def capabilities(self) -> Mapping[str, Capability]:
        return {}

    def shutdown(self) -> None:
        return None


class _IncompleteBackend:
    @property
    def mode(self) -> BackendMode:
        return BackendMode.NONE

    def open_deck(self, path: Path) -> DeckInfo:
        return DeckInfo(slide_count=0)


def test_assert_backend_passes_for_minimal_implementation() -> None:
    assert_backend(_MinimalBackend())


def test_assert_backend_lists_missing_methods() -> None:
    with pytest.raises(InternalError) as exc_info:
        assert_backend(_IncompleteBackend())
    assert exc_info.value.info.code == "BACKEND_CONTRACT"
    message = exc_info.value.info.safe_message
    assert "start_show" in message
    assert "read_state" in message
    assert "shutdown" in message
    assert "open_deck" not in message
