"""Stage 4 (v2.7.0) Batch E security threat & functional tests: R3-8 Safe In-App Updates.

Written test-first BEFORE production code. No Velopack/vpk install required.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest


def test_update_https_sha256_offline_and_garbage_feed(tmp_path: Path) -> None:
    from application.update_service import UpdateService
    from domain.updates import UpdateSettings, validate_https_url, verify_sha256

    # 1. Non-HTTPS URLs refused
    for bad in ("http://example.com/feed.json", "file:///C:/a.zip", "ftp://example.com/a", ""):
        with pytest.raises(ValueError):
            validate_https_url(bad)
    assert validate_https_url("https://api.github.com/repos/a/b/releases/latest").startswith("https://")

    # 2. SHA-256 verification rejects tampered file & deletes it when asked
    pkg = tmp_path / "update.zip"
    pkg.write_bytes(b"good-bytes")
    good_hash = hashlib.sha256(b"good-bytes").hexdigest()
    assert verify_sha256(pkg, good_hash) is True
    assert verify_sha256(pkg, "0" * 64) is False

    # 3. Offline / don't-check makes zero network calls
    called = []
    svc_off = UpdateService(
        current_version="2.7.0",
        settings=UpdateSettings(auto_check=False, offline_mode=False),
        fetcher=lambda _url: (called.append(_url), b"{}")[1],
    )
    res_off = svc_off.check_for_updates()
    assert called == []
    assert res_off.status == "disabled"

    svc_airgap = UpdateService(
        current_version="2.7.0",
        settings=UpdateSettings(auto_check=True, offline_mode=True),
        fetcher=lambda _url: (called.append(_url), b"{}")[1],
    )
    assert svc_airgap.check_for_updates().status == "offline"
    assert called == []

    # 4. Corrupt / deeply nested / HTTP error feed fails safely
    for bad_payload in (b"not json", ("{" * 1500 + "}" * 1500).encode("utf-8"), b"[]"):
        svc_bad = UpdateService(
            current_version="2.7.0",
            settings=UpdateSettings(auto_check=True, offline_mode=False),
            fetcher=lambda _url, b=bad_payload: b,
        )
        res = svc_bad.check_for_updates()
        assert res.status == "error"

    def _boom(_url: str) -> bytes:
        raise OSError("network unreachable")

    svc_net = UpdateService(current_version="2.7.0", settings=UpdateSettings(auto_check=True), fetcher=_boom)
    assert svc_net.check_for_updates().status == "error"

    # 5. Valid newer release with SHA-256 asset check & tampered download deleted
    payload = json.dumps(
        {
            "tag_name": "v2.8.0",
            "body": "Final v2.x release",
            "assets": [
                {
                    "name": "ReplSlide-2.8.0-windows-x64.zip",
                    "browser_download_url": "https://github.com/mutaurwajeremiah-del/replslide/releases/download/v2.8.0/ReplSlide-2.8.0-windows-x64.zip",
                    "digest": f"sha256:{good_hash}",
                }
            ],
        }
    ).encode("utf-8")
    svc = UpdateService(
        current_version="2.7.0",
        settings=UpdateSettings(auto_check=True),
        fetcher=lambda _url: payload,
    )
    res_ok = svc.check_for_updates()
    assert res_ok.status == "update_available"
    assert res_ok.release is not None and res_ok.release.version == "2.8.0"

    # Tampered download fails verification and removes bad file
    bad_dest = tmp_path / "tampered.zip"
    ok_t, msg_t = svc.download_and_verify(res_ok.release, bad_dest, downloader=lambda _u, d: d.write_bytes(b"TAMPERED"))
    assert ok_t is False
    assert "sha-256" in msg_t.lower()
    assert not bad_dest.exists()

    # Valid download passes
    good_dest = tmp_path / "valid.zip"
    ok_g, _ = svc.download_and_verify(res_ok.release, good_dest, downloader=lambda _u, d: d.write_bytes(b"good-bytes"))
    assert ok_g is True and good_dest.is_file()


def test_update_apply_safety_gate_backup_rollback_and_velopack_optional(tmp_path: Path) -> None:
    from application.update_service import UpdateService, is_velopack_available
    from domain.updates import can_apply_update_now

    # Never apply while a show is running or files are unsaved
    d_show = can_apply_update_now(show_running=True, has_unsaved_files=False)
    assert d_show.can_apply_now is False
    assert "close" in d_show.recommended_action.lower()

    d_unsaved = can_apply_update_now(show_running=False, has_unsaved_files=True)
    assert d_unsaved.can_apply_now is False
    assert "close" in d_unsaved.recommended_action.lower()

    d_safe = can_apply_update_now(show_running=False, has_unsaved_files=False)
    assert d_safe.can_apply_now is True

    # Backup & rollback before migration
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "settings.json").write_text('{"theme": "dark"}', encoding="utf-8")
    backups = tmp_path / "backups"

    svc = UpdateService(current_version="2.7.0")
    bdir = svc.backup_before_migration(cfg, backups)
    assert bdir.is_dir() and (bdir / "settings.json").is_file()

    # Corrupt settings then rollback
    (cfg / "settings.json").write_text('{"corrupt": true}', encoding="utf-8")
    svc.rollback_backup(bdir, cfg)
    assert json.loads((cfg / "settings.json").read_text(encoding="utf-8")) == {"theme": "dark"}

    # Optional Velopack probe never crashes when not installed
    assert isinstance(is_velopack_available(), bool)
