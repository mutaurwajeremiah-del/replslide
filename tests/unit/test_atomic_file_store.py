from __future__ import annotations

from pathlib import Path
import pytest

from contracts.errors import FileCorruptionError, PersistenceError, ValidationError
from infrastructure.persistence.atomic_file_store import AtomicFileStore


def test_write_and_read(tmp_path: Path) -> None:
    """write_text creates parent directories and read_text retrieves the exact content."""
    store = AtomicFileStore(tmp_path)
    assert not store.exists("src/main.c")
    written_path = store.write_text("src/main.c", "int main(void) { return 0; }\n")
    assert written_path == tmp_path / "src" / "main.c"
    assert store.exists("src/main.c")
    assert store.read_text("src/main.c") == "int main(void) { return 0; }\n"

    text, used_backup = store.read_text_or_backup("src/main.c")
    assert text == "int main(void) { return 0; }\n"
    assert used_backup is False


def test_backup_created_on_second_write(tmp_path: Path) -> None:
    """First write produces no .bak; second write copies previous non-empty content to .bak first."""
    store = AtomicFileStore(tmp_path)
    store.write_text("notes/lecture.md", "v1 content")
    bak_path = tmp_path / "notes" / "lecture.md.bak"
    assert not bak_path.exists()

    store.write_text("notes/lecture.md", "v2 content")
    assert bak_path.is_file()
    assert bak_path.read_text(encoding="utf-8") == "v1 content"
    assert store.read_text("notes/lecture.md") == "v2 content"


def test_fallback_to_backup_when_main_is_garbage_bytes_or_missing(tmp_path: Path) -> None:
    """read_text_or_backup falls back to .bak when main file has invalid UTF-8 bytes or is missing."""
    store = AtomicFileStore(tmp_path)
    store.write_text("project.pw.json", '{"version": 1}')
    store.write_text("project.pw.json", '{"version": 2}')

    # Corrupt primary with invalid UTF-8 sequences
    target = tmp_path / "project.pw.json"
    target.write_bytes(b"\xff\xfe\xfd\x80\x81")

    text, used_backup = store.read_text_or_backup("project.pw.json")
    assert used_backup is True
    assert text == '{"version": 1}'

    # Delete primary completely -> still falls back to .bak
    target.unlink()
    text2, used_backup2 = store.read_text_or_backup("project.pw.json")
    assert used_backup2 is True
    assert text2 == '{"version": 1}'

    # Corrupt backup too -> re-raises original error
    (tmp_path / "project.pw.json.bak").write_bytes(b"\xff\xff\xff")
    target.write_bytes(b"\xff\xff\xff")
    with pytest.raises(FileCorruptionError):
        store.read_text_or_backup("project.pw.json")


def test_escape_attempt_rejected(tmp_path: Path) -> None:
    """Paths attempting to escape the project root raise ValidationError('PATH_ESCAPES_ROOT')."""
    store = AtomicFileStore(tmp_path)
    with pytest.raises(ValidationError) as exc_info:
        store.write_text("../outside.txt", "nope")
    assert exc_info.value.info.code == "PATH_ESCAPES_ROOT"

    with pytest.raises(ValidationError):
        store.read_text("../outside.txt")

    with pytest.raises(ValidationError):
        store.exists("../outside.txt")
