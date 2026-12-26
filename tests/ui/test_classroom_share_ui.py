"""P3-24: confirmation, visible indicator with one-click Stop, snapshot from the real app, auto-stop."""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from tests.fakes.raw_http import request as raw_request


def _get(url_host, port, method, path, body=None, token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["X-PW-Token"] = token
    status, data, _ = raw_request(url_host, port, method, path, json.dumps(body).encode() if body else None, h)
    return status, data


def test_share_flow_and_auto_stop(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    c = w.controller
    try:
        w.show()
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        ui = w.share_ui
        assert not c.share.active and not ui.indicator.isVisible()  # off by default
        ui.choose = lambda dlg: False  # lecturer cancels the confirmation
        assert ui.start() is False and not c.share.active
        seen = {}

        def accept(dlg):
            seen["text"] = dlg.findChildren(type(dlg.chk_code))  # checkboxes exist
            assert not dlg.chk_notes.isChecked()  # notes off by default
            dlg.net.setCurrentIndex(dlg.net.findData("127.0.0.1"))
            return True

        ui.choose = accept
        ui.exec_dialogs = False
        assert ui.start() is True and c.share.active
        QApplication.processEvents()
        st = c.share.view_state()
        assert ui.indicator.isVisible() and st.pin in ui.indicator.chip.text()
        info = ui.show_info()
        assert st.pin[:3] in info.lbl_pin.text() and info.lbl_url.accessibleName() == st.url
        info.close()
        # Code goes to phones only while the lecturer shows it (the frame pump reports this).
        c.share.set_presenting("code")
        c.share.refresh()
        host, port = c.share._server.address
        status, body = _get(host, port, "POST", "/auth", {"pin": st.pin})
        tok = json.loads(body)["token"]
        status, body = _get(host, port, "GET", "/state", token=tok)
        snap = json.loads(body)
        assert status == 200 and snap["file"] == c.tabs.active and snap["code"] == c.buffer_text(c.tabs.active)
        assert snap["notes"] == ""

        c.close_project()  # auto-stop when the project closes
        QApplication.processEvents()
        assert not c.share.active and not ui.indicator.isVisible()
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()
