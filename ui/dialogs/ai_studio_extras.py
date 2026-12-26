"""AI Studio additions: attached files, key test/remove, the free-account bridge, "Ask AI" feature
advice, free-licensed media search and AI pictures. Mixed into :class:`AIStudioDialog`.

Every network action shows the consent box with the exact text first, then runs off the UI
thread so the window never freezes.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, List, Optional

from PySide6.QtCore import QObject, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from application.ai_studio.attachments import FILE_DIALOG_FILTER
from application.ai_studio.bridge import CHATBOTS
from application.ai_studio.consent import ConsentToken
from domain.ai_studio.models import IMAGE_FALLBACKS, IMAGE_PROVIDERS
from application.ai_studio.service import SOURCE_SERVICES
from ui.labels import ai_studio as ai_labels
from ui.widgets.dialog_shell import DialogShell

YOUTUBE_SEARCH = "https://www.youtube.com/results?search_query="

PICTURE_LABELS = {
    "same_as_text": "Same as the AI provider",
    "none": "Nothing (show the error)",
    "cloudflare": "Cloudflare Workers AI (free daily allowance)",
    "pollinations": "Pollinations (free, no key; slow, small watermark)",
    "openai_compatible": "OpenAI (paid)",
    "gemini": "Gemini Imagen (may need billing)",
}
CLOUDFLARE_HELP = (
    "Cloudflare (free, no card): sign in at dash.cloudflare.com, open AI > Workers AI and choose "
    "'Use REST API'. Copy the Account ID and create a Workers AI API token there."
)



def _narrow_combo(box: QComboBox, chars: int = 18) -> None:
    """Size a dropdown to a fixed width, not its longest choice: long service names otherwise
    made the Research tab wider than the window. The full name shows in the open list and tooltip."""
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(chars)
    box.view().setMinimumWidth(box.view().sizeHintForColumn(0) + 24)
    box.setToolTip(box.currentText())
    box.currentTextChanged.connect(box.setToolTip)


class PictureKeysDialog(DialogShell):
    """Save the picture services' keys to Windows Credential Manager. A saved key is never shown
    back: the boxes stay empty and say "Saved"; typing in a box replaces that key."""

    def __init__(self, service, parent: Optional[QWidget] = None) -> None:
        super().__init__("Picture keys", "For free AI pictures. Keys are kept in Windows Credential Manager.", parent=parent)
        from application.ai_studio.service import PICTURE_SECRET_NAMES

        self._service = service
        self.setFixedWidth(520)
        account, token, pollinations = PICTURE_SECRET_NAMES
        self.fields: dict = {}
        any_saved = False
        for name, text, secret, help_line in (
            (account, "Cloudflare account ID", False, ""),
            (token, "Cloudflare API token", True, "Find both at dash.cloudflare.com, under Workers AI, Use REST API."),
            (pollinations, "Pollinations key (optional)", True, ""),
        ):
            saved = service.has_picture_secret(name)
            any_saved = any_saved or saved
            ed = QLineEdit(self)
            if secret:
                ed.setEchoMode(QLineEdit.EchoMode.Password)
            ed.setPlaceholderText("Saved. Type to replace it" if saved else "Not saved")
            ed.setAccessibleName(text)
            ed.setAccessibleDescription(help_line)
            group = QVBoxLayout()
            group.setSpacing(6)
            lbl = QLabel(text, self)
            lbl.setObjectName("softText")
            group.addWidget(lbl)
            group.addWidget(ed)
            if help_line:
                more = QLabel(help_line, self)
                more.setObjectName("rowLine")
                more.setToolTip(CLOUDFLARE_HELP)
                group.addWidget(more)
            self.body.addLayout(group)
            self.fields[name] = ed
        self.btn_remove_all = self.add_button("Remove all keys", "dangerButton")
        self.btn_remove_all.setEnabled(any_saved)
        self.buttons.addStretch(1)
        self.btn_cancel = self.add_button("Cancel", "ghostButton")
        self.btn_save = self.add_button("Save", "primaryButton")
        self.btn_save.clicked.connect(self._save)
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_remove_all.clicked.connect(self._remove_all)
        self.result_text = ""
        self.fit_height()

    def _save(self) -> None:
        saved = []
        for name, ed in self.fields.items():
            if ed.text().strip():
                self._service.save_picture_secret(name, ed.text())
                saved.append(name)
            ed.clear()
        self.result_text = f"Saved to Windows Credential Manager: {', '.join(saved)}." if saved else "Nothing new to save."
        self.accept()

    def _remove_all(self) -> None:
        gone = self._service.remove_picture_secrets()
        self.result_text = f"Removed: {', '.join(gone)}." if gone else "No picture keys were saved."
        self.accept()


class _CallWorker(QObject):
    finished = Signal(object, str)  # (result, error)

    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            self.finished.emit(self._fn(), "")
        except Exception as exc:  # shown in the status line
            self.finished.emit(None, str(exc) or type(exc).__name__)


class AIStudioExtrasMixin:
    """Needs from the dialog: _service, _collect_request, _consent_box, lbl_status, tabs, _output_dir."""

    # -- running things off the UI thread -------------------------------------------

    run_sync = False  # tests: run calls inline (no thread)

    def _run_async(self, label: str, fn: Callable[[], Any], done: Callable[[Any, str], None]) -> None:
        self.lbl_status.setText(label)
        if self.run_sync:
            try:
                done(fn(), "")
            except Exception as exc:
                done(None, str(exc) or type(exc).__name__)
            return
        # Keep the worker referenced as well as the thread: the worker has no Qt parent, so
        # without a Python reference it was collected before it ran and the call never ended
        # (Ask AI stayed on "Choosing features..." in the live app). Finished pairs are dropped
        # here, on the UI thread; the thread itself is a child of the dialog.
        self._threads = [(t, w) for (t, w) in getattr(self, "_threads", []) if not t.isFinished()]
        thread = QThread(self)
        worker = _CallWorker(fn)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(done)
        worker.finished.connect(thread.quit)
        self._threads.append((thread, worker))
        thread.start()

    def _consent_for(self, manifest, provider_id: str) -> Optional[ConsentToken]:
        """Ask before sending; None when the teacher says no (or sending is off)."""
        if not self.chk_external.isChecked():
            self.lbl_status.setText("Sending to online services is off: tick 'Allow sending...' in the Create tab first.")
            return None
        if self._consent_box(manifest).exec() != QMessageBox.StandardButton.Yes:
            self.lbl_status.setText("Nothing was sent.")
            return None
        return ConsentToken(manifest.digest, provider_id, confirmed_by_user=True)

    # -- attached files (Create tab) ------------------------------------------------

    def _build_attach_row(self, parent: QWidget) -> QWidget:
        box = QWidget(parent)
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        self.list_attach = QListWidget(box)
        self.list_attach.setMaximumHeight(72)
        self.list_attach.setAccessibleName("Attached teaching files")
        self.list_attach.setToolTip("Your notes, handouts, slides or papers: read on this computer. Excerpts are sent to an online AI only after you confirm.")
        lay.addWidget(self.list_attach, 1)
        col = QVBoxLayout()
        self.btn_attach_files = QPushButton("Attach Files…", box)
        self.btn_attach_files.clicked.connect(self._attach_files)
        self.btn_remove_attach = QPushButton("Remove", box)
        self.btn_remove_attach.clicked.connect(self._remove_attachment)
        col.addWidget(self.btn_attach_files)
        col.addWidget(self.btn_remove_attach)
        lay.addLayout(col)
        return box

    def attached_paths(self) -> List[str]:
        return [str(self.list_attach.item(i).data(Qt.ItemDataRole.UserRole)) for i in range(self.list_attach.count())]

    def add_attachments(self, paths: List[str]) -> None:
        from application.ai_studio.attachments import read_attachment

        have = set(self.attached_paths())
        for p in paths:
            if p in have:
                continue
            have.add(p)
            a = read_attachment(p)
            label = f"{a.name}  ·  {len(a.text):,} characters" if a.ok else f"{a.name}  ·  not usable: {a.error}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, p)
            self.list_attach.addItem(item)
        self.lbl_status.setText(f"{self.list_attach.count()} file(s) attached. They are read on this computer.")

    def _attach_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Attach teaching materials", "", FILE_DIALOG_FILTER)
        if paths:
            self.add_attachments(paths)

    def _remove_attachment(self) -> None:
        row = self.list_attach.currentRow()
        if row >= 0:
            self.list_attach.takeItem(row)

    # -- key test / remove ------------------------------------------------------------

    def _build_key_buttons(self, row: QHBoxLayout, parent: QWidget) -> None:
        self.btn_test_key = QPushButton("Test Connection", parent)
        self.btn_test_key.setToolTip("Checks the key works, follows ReplSlide's JSON format, and whether it can draw pictures")
        self.btn_test_key.clicked.connect(self._test_connection)
        self.btn_remove_key = QPushButton("Remove Key", parent)
        self.btn_remove_key.setToolTip("Delete this provider's key from Windows Credential Manager")
        self.btn_remove_key.clicked.connect(self._remove_key)
        row.addWidget(self.btn_test_key)
        row.addWidget(self.btn_remove_key)

    def _remove_key(self) -> None:
        pid = str(self.cmb_provider.currentData())
        name = self._service.remove_api_key(pid)
        self.lbl_status.setText(f"Key '{name}' removed from Windows Credential Manager." if name else f"No key is stored for {pid}.")
        if hasattr(self, "_refresh_provider_status"):
            self._refresh_provider_status()

    def _test_connection(self) -> None:
        req = self._collect_request()
        provider = self._service.get_provider(req)
        token = None
        if provider.requires_network:
            ok, msg = provider.health_check()
            if not ok:
                self.lbl_status.setText(msg)
                return
            token = self._consent_for(self._service.test_manifest(req), provider.provider_id)
            if token is None:
                return
        self._run_async("Testing the connection...", lambda: self._service.test_provider(req, consent_token=token), self._on_tested)

    def _on_tested(self, report, err: str) -> None:
        if err or report is None:
            self.lbl_status.setText(f"Test failed: {err}")
            return
        mark = lambda b: "yes" if b else "no"  # noqa: E731
        self.last_test_report = report
        self.lbl_status.setText(
            f"{report['message']}  Text: {mark(report['text'])} · JSON: {mark(report['json'])} · "
            f"Pictures: {mark(report['images'])} ({report['images_note']})"
        )
        self._sync_image_button()

    # -- Free account (External Assistant Bridge) ---------------------------------------

    def _build_tab_bridge(self) -> None:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        intro = QLabel(ai_labels.BRIDGE_PRIVACY_TEXT, w)
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.lbl_bridge_privacy = intro
        row = QHBoxLayout()
        self.btn_copy_bridge = QPushButton(ai_labels.BRIDGE_STEP_1, w)
        self.btn_copy_bridge.clicked.connect(self._copy_bridge_prompt)
        row.addWidget(self.btn_copy_bridge)
        self.bridge_buttons: dict = {}
        for name, url in CHATBOTS.items():
            b = QPushButton(f"2. Open {name}", w)
            b.clicked.connect(lambda _c=False, u=url: QDesktopServices.openUrl(QUrl(u)))
            row.addWidget(b)
            self.bridge_buttons[name] = b
        row.addStretch(1)
        lay.addLayout(row)
        self.btn_bridge_tech = QPushButton(ai_labels.BRIDGE_SHOW_TECH, w)
        self.btn_bridge_tech.setCheckable(True)
        self.btn_bridge_tech.toggled.connect(self._toggle_bridge_tech)
        lay.addWidget(self.btn_bridge_tech, 0, Qt.AlignmentFlag.AlignLeft)
        self.txt_bridge_prompt = QPlainTextEdit(w)
        self.txt_bridge_prompt.setReadOnly(True)
        self.txt_bridge_prompt.setPlaceholderText("The prompt appears here when you copy it (this is exactly what you will paste).")
        self.txt_bridge_prompt.setMaximumHeight(150)
        self.txt_bridge_prompt.hide()
        lay.addWidget(self.txt_bridge_prompt)
        lay.addWidget(QLabel(f"{ai_labels.BRIDGE_STEP_3}:", w))
        self.txt_bridge_reply = QPlainTextEdit(w)
        self.txt_bridge_reply.setPlaceholderText('{"schema": 1, "objectives": [...], ...}')
        lay.addWidget(self.txt_bridge_reply, 1)
        self.btn_bridge_build = QPushButton(ai_labels.BRIDGE_BUILD_LABEL, w)
        self.btn_bridge_build.setObjectName("primaryButton")
        self.btn_bridge_build.clicked.connect(self._build_from_bridge)
        lay.addWidget(self.btn_bridge_build)
        self.tabs.addTab(w, "Free Account")

    def _toggle_bridge_tech(self, on: bool) -> None:
        self.txt_bridge_prompt.setVisible(bool(on))
        self.btn_bridge_tech.setText(ai_labels.BRIDGE_HIDE_TECH if on else ai_labels.BRIDGE_SHOW_TECH)

    def _copy_bridge_prompt(self) -> None:
        req = self._collect_request()
        if not req.prompt:
            self.lbl_status.setText("Describe your lecture in the Create tab first.")
            return
        text = self._service.bridge_prompt(req)
        self.txt_bridge_prompt.setPlainText(text)
        QGuiApplication.clipboard().setText(text)
        self.lbl_status.setText("Prompt copied. Paste it into the chatbot, then paste its reply below.")

    def _build_from_bridge(self) -> None:
        reply = self.txt_bridge_reply.toPlainText().strip()
        if not reply:
            self.lbl_status.setText("Paste the chatbot's reply first.")
            return
        req = self._collect_request()
        if not req.prompt:
            self.lbl_status.setText("Describe your lecture in the Create tab first.")
            return
        svc = self._service
        out = self._output_dir

        def job():
            svc.create_plan(req)
            svc.gather_research(req)
            return svc.build_artifacts(output_dir=out, bridge_reply=reply)

        self._run_async("Building from the pasted reply (nothing is sent anywhere)...", job, self._on_bridge_built)

    def _on_bridge_built(self, _state, err: str) -> None:
        if err:
            self.lbl_status.setText(f"Could not use the pasted reply: {err}")
            return
        self.lbl_status.setText("Built from your chatbot's reply (checked like any AI reply).")
        self._refresh_views()

    # -- Ask AI: which features suit this lesson ---------------------------------------------

    def _build_tab_ask(self) -> None:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Describe the lesson (empty = the request in the Create tab). Which ReplSlide features should you use?", w))
        self.ed_ask = QPlainTextEdit(w)
        self.ed_ask.setMaximumHeight(90)
        lay.addWidget(self.ed_ask)
        row = QHBoxLayout()
        self.btn_ask = QPushButton("Suggest Features", w)
        self.btn_ask.setToolTip("Offline advice from ReplSlide's feature list; with an online provider, the AI chooses from the same list")
        self.btn_ask.clicked.connect(self._ask_ai)
        self.btn_open_feature = QPushButton("Open Selected Feature", w)
        self.btn_open_feature.clicked.connect(self._open_feature)
        row.addWidget(self.btn_ask)
        row.addWidget(self.btn_open_feature)
        row.addStretch(1)
        lay.addLayout(row)
        self.list_advice = QListWidget(w)
        self.list_advice.setWordWrap(True)
        self.list_advice.itemDoubleClicked.connect(lambda _i: self._open_feature())
        lay.addWidget(self.list_advice, 1)
        self.lbl_advice_by = QLabel("", w)
        self.lbl_advice_by.setObjectName("captionLabel")
        lay.addWidget(self.lbl_advice_by)
        self.tabs.addTab(w, "Ask AI")

    def _ask_ai(self) -> None:
        req = self._collect_request()
        text = self.ed_ask.toPlainText().strip() or req.prompt
        if not text:
            self.lbl_status.setText("Describe the lesson first.")
            return
        provider = self._service.get_provider(req)
        token = None
        if provider.requires_network:
            token = self._consent_for(self._service.advisor_manifest(req, text), provider.provider_id)
            if token is None:
                return
        self._run_async("Choosing features...", lambda: self._service.ask_ai(req, text, consent_token=token), self._on_advice)

    def _on_advice(self, result, err: str) -> None:
        if err or result is None:
            self.lbl_status.setText(f"Ask AI failed: {err}")
            return
        advice, who = result
        self.list_advice.clear()
        for cap, why in advice:
            item = QListWidgetItem(f"{cap.name}: {why}")
            item.setData(Qt.ItemDataRole.UserRole, cap.command_id)
            item.setToolTip(cap.summary)
            self.list_advice.addItem(item)
        self.lbl_advice_by.setText(f"Answered by {who}. Only features ReplSlide really has are listed.")
        self.lbl_status.setText(f"{len(advice)} feature(s) suggested.")

    def _open_feature(self) -> None:
        item = self.list_advice.currentItem()
        cb = getattr(self, "_on_run_command", None)
        if item is None or cb is None:
            return
        cb(str(item.data(Qt.ItemDataRole.UserRole)))

    # -- Research tab: free-licensed media and AI pictures ----------------------------------

    def _build_source_section(self, lay: QVBoxLayout, w: QWidget) -> None:
        """Research & Media Curator: find citable sources (OpenAlex, Wikipedia) after consent."""
        row = QHBoxLayout()
        self.ed_source_query = QLineEdit(w)
        self.ed_source_query.setPlaceholderText("Find sources to cite, e.g. 'binary search analysis' (only these words are sent)")
        self.cmb_source_service = QComboBox(w)
        for key, label in SOURCE_SERVICES.items():
            self.cmb_source_service.addItem(label, key)
        self.cmb_source_service.setAccessibleName("Where to search for sources")
        _narrow_combo(self.cmb_source_service)
        self.btn_source_search = QPushButton("Find Sources", w)
        self.btn_source_search.clicked.connect(self._search_sources)
        row.addWidget(self.ed_source_query, 1)
        row.addWidget(self.cmb_source_service)
        row.addWidget(self.btn_source_search)
        lay.addLayout(row)
        self.list_sources_found = QListWidget(w)
        self.list_sources_found.setMaximumHeight(140)
        self.list_sources_found.setWordWrap(True)
        self.list_sources_found.setAccessibleName("Sources found on the web")
        lay.addWidget(self.list_sources_found)
        row2 = QHBoxLayout()
        self.btn_source_add = QPushButton("Add to Sources (unverified)", w)
        self.btn_source_add.setToolTip("Adds it to the source register as found, not yet read. Mark it checked once you have read it.")
        self.btn_source_add.clicked.connect(self._add_source)
        self.btn_source_open = QPushButton("Open in Browser", w)
        self.btn_source_open.clicked.connect(self._open_source)
        row2.addWidget(self.btn_source_add)
        row2.addWidget(self.btn_source_open)
        row2.addStretch(1)
        lay.addLayout(row2)
        self._source_results: list = []

    def _search_sources(self) -> None:
        q = self.ed_source_query.text().strip()
        if not q:
            self.lbl_status.setText("Type what to search for.")
            return
        req = self._collect_request()
        service = str(self.cmb_source_service.currentData())
        token = self._consent_for(self._service.source_manifest(req, q, service), f"source_search_{service}")
        if token is None:
            return
        opener = getattr(self, "source_opener", None)
        self._run_async(
            f"Searching {SOURCE_SERVICES[service]}...",
            lambda: self._service.search_sources(req, q, service, consent_token=token, opener=opener),
            self._on_sources,
        )

    def _on_sources(self, results, err: str) -> None:
        if err or results is None:
            self.lbl_status.setText(f"Source search failed: {err}")
            return
        self._source_results = list(results)
        self.list_sources_found.clear()
        for c in self._source_results:
            tags = ", ".join(t for t in (c.year, c.venue, "open access" if c.open_access else "", f"cited {c.cited_by}x" if c.cited_by else "") if t)
            item = QListWidgetItem(f"{c.title}  ·  {c.authors or c.venue}" + (f"  ·  {tags}" if tags else ""))
            item.setToolTip(c.citation)
            self.list_sources_found.addItem(item)
        self.lbl_status.setText(f"{len(results)} source(s) found. Read one before you rely on it; added sources stay marked unverified.")

    def _selected_source(self):
        row = self.list_sources_found.currentRow()
        return self._source_results[row] if 0 <= row < len(self._source_results) else None

    def _add_source(self) -> None:
        c = self._selected_source()
        if c is None:
            self.lbl_status.setText("Pick a source first.")
            return
        self.lbl_status.setText(self._service.add_source(c))
        self._refresh_views()

    def _open_source(self) -> None:
        c = self._selected_source()
        if c is not None:
            QDesktopServices.openUrl(QUrl(f"https://doi.org/{c.doi}" if c.doi else c.url))

    def _build_media_section(self, lay: QVBoxLayout, w: QWidget) -> None:
        row = QHBoxLayout()
        self.ed_media_query = QLineEdit(w)
        self.ed_media_query.setPlaceholderText("Search free-licensed pictures or videos, e.g. 'eigenvector transformation'")
        self.cmb_media_kind = QComboBox(w)
        self.cmb_media_kind.addItem("Pictures", "image")
        self.cmb_media_kind.addItem("Videos", "video")
        self.btn_media_search = QPushButton("Search Wikimedia Commons", w)
        self.btn_media_search.clicked.connect(self._search_media)
        self.btn_youtube = QPushButton("YouTube in Browser", w)
        self.btn_youtube.setToolTip("Opens a YouTube search; paste a link you choose into your request to cite it")
        self.btn_youtube.clicked.connect(self._open_youtube)
        row.addWidget(self.ed_media_query, 1)
        row.addWidget(self.cmb_media_kind)
        row.addWidget(self.btn_media_search)
        lay.addLayout(row)
        self.list_media = QListWidget(w)
        self.list_media.setMaximumHeight(140)
        self.list_media.setAccessibleName("Media search results with licences")
        lay.addWidget(self.list_media)
        row2 = QHBoxLayout()
        self.btn_media_add = QPushButton("Add Selected to Lesson", w)
        self.btn_media_add.clicked.connect(self._add_media)
        row2.addWidget(self.btn_media_add)
        row2.addWidget(self.btn_youtube)
        row2.addStretch(1)
        lay.addLayout(row2)
        row_svc = QHBoxLayout()
        self.cmb_image_service = QComboBox(w)
        for pid in IMAGE_PROVIDERS:
            self.cmb_image_service.addItem(PICTURE_LABELS.get(pid, pid), pid)
        self.cmb_image_service.setCurrentIndex(max(0, self.cmb_image_service.findData(self._settings.image_provider)))
        self.cmb_image_service.setAccessibleName("Picture service")
        _narrow_combo(self.cmb_image_service)
        self.cmb_image_fallback = QComboBox(w)
        for pid in IMAGE_FALLBACKS:
            self.cmb_image_fallback.addItem(PICTURE_LABELS.get(pid, pid), pid)
        self.cmb_image_fallback.setCurrentIndex(max(0, self.cmb_image_fallback.findData(self._settings.image_fallback)))
        self.cmb_image_fallback.setAccessibleName("If the picture service fails, try")
        _narrow_combo(self.cmb_image_fallback)
        self.btn_picture_keys = QPushButton("Picture Keys...", w)
        self.btn_picture_keys.setToolTip("Save a Cloudflare account ID and token, or a Pollinations key (kept in Windows Credential Manager)")
        self.btn_picture_keys.clicked.connect(self._open_picture_keys)
        row_svc.addWidget(QLabel("Pictures by:", w))
        row_svc.addWidget(self.cmb_image_service, 1)
        row_svc.addWidget(QLabel("If it fails:", w))
        row_svc.addWidget(self.cmb_image_fallback, 1)
        row_svc.addWidget(self.btn_picture_keys)
        lay.addLayout(row_svc)
        row3 = QHBoxLayout()
        self.ed_image_prompt = QLineEdit(w)
        self.ed_image_prompt.setPlaceholderText("Describe a picture for a slide, e.g. 'a matrix stretching a grid, arrows showing eigenvectors'")
        self.btn_gen_image = QPushButton("Generate Picture with AI", w)
        self.btn_gen_image.clicked.connect(self._generate_image)
        row3.addWidget(self.ed_image_prompt, 1)
        row3.addWidget(self.btn_gen_image)
        lay.addLayout(row3)
        self._media_results: list = []
        self.cmb_provider.currentIndexChanged.connect(lambda _i: self._sync_image_button())
        self.cmb_image_service.currentIndexChanged.connect(lambda _i: self._sync_image_button())
        self._sync_image_button()

    def _picture_service_id(self) -> str:
        chosen = str(self.cmb_image_service.currentData())
        return str(self.cmb_provider.currentData()) if chosen == "same_as_text" else chosen

    def _sync_image_button(self) -> None:
        if not hasattr(self, "btn_gen_image") or not hasattr(self, "cmb_image_service"):
            return
        sup = self._service.image_support(self._picture_service_id(), "")
        self.btn_gen_image.setEnabled(sup.supported)
        self.btn_gen_image.setToolTip(sup.note)

    def _open_picture_keys(self) -> None:
        dlg = PictureKeysDialog(self._service, self)
        try:
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.result_text:
                self.lbl_status.setText(dlg.result_text)
        finally:
            dlg.deleteLater()

    def _open_youtube(self) -> None:
        from urllib.parse import quote_plus

        q = self.ed_media_query.text().strip() or self.prompt_edit.toPlainText().strip()[:80]
        QDesktopServices.openUrl(QUrl(YOUTUBE_SEARCH + quote_plus(q)))

    def _search_media(self) -> None:
        q = self.ed_media_query.text().strip()
        if not q:
            self.lbl_status.setText("Type what to search for.")
            return
        req = self._collect_request()
        kind = str(self.cmb_media_kind.currentData())
        token = self._consent_for(self._service.media_manifest(req, q, kind), "wikimedia_commons")
        if token is None:
            return
        self._run_async("Searching Wikimedia Commons...", lambda: self._service.search_media(req, q, kind, consent_token=token, opener=getattr(self, "media_opener", None)), self._on_media)

    def _on_media(self, results, err: str) -> None:
        if err or results is None:
            self.lbl_status.setText(f"Search failed: {err}")
            return
        self._media_results = list(results)
        self.list_media.clear()
        for c in self._media_results:
            flag = "" if c.licence_ok else "  [check licence]"
            item = QListWidgetItem(f"{c.title}  ·  {c.licence or 'licence unknown'}  ·  {c.author or 'unknown author'}{flag}")
            item.setToolTip(c.page_url)
            self.list_media.addItem(item)
        self.lbl_status.setText(f"{len(results)} result(s). Each keeps its licence and author for the credit line.")

    def _add_media(self) -> None:
        row = self.list_media.currentRow()
        if row < 0 or row >= len(self._media_results):
            return
        c = self._media_results[row]
        if not c.licence_ok:
            ok = QMessageBox.question(self, "Licence", f"'{c.licence or 'Unknown licence'}' may not allow use in your slides. Use it anyway?")
            if ok != QMessageBox.StandardButton.Yes:
                return
        svc, out = self._service, self._output_dir
        self._run_async("Adding...", lambda: svc.add_media(c, output_dir=out, opener=getattr(self, "media_opener", None)), self._on_media_added)

    def _on_media_added(self, msg, err: str) -> None:
        self.lbl_status.setText(f"Could not add it: {err}" if err else f"{msg} It goes into the deck at the next build.")
        self._refresh_views()

    def _generate_image(self) -> None:
        text = self.ed_image_prompt.text().strip()
        if not text:
            self.lbl_status.setText("Describe the picture first.")
            return
        self._draw_picture(self._collect_request(), text, None)

    def _draw_picture(self, req, text: str, service: Optional[str]) -> None:
        sup = self._service.picture_support(req, service)
        if not sup.supported:
            self.lbl_status.setText(sup.note)
            return
        token = self._consent_for(self._service.image_manifest(req, text, sup.provider_id), sup.provider_id)
        if token is None:
            return
        self._last_picture = (req, text, sup.provider_id)
        svc, out, pid = self._service, self._output_dir, sup.provider_id
        self._run_async(
            f"Drawing the picture with {PICTURE_LABELS.get(pid, pid)} (this can take a minute)...",
            lambda: svc.generate_image(req, text, consent_token=token, output_dir=out, opener=getattr(self, "image_opener", None), service=pid),
            self._on_image,
        )

    def _on_image(self, path, err: str) -> None:
        self.lbl_status.setText(f"Picture failed: {err}" if err else f"Picture saved: {Path(path).name}. It goes into the deck at the next build.")
        self._refresh_views()
        last = getattr(self, "_last_picture", None)
        if not err or last is None:
            return
        req, text, failed = last
        alt = self._service.picture_fallback(req, failed)
        if alt is None:
            return
        answer = QMessageBox.question(
            self, "Picture", f"{PICTURE_LABELS.get(failed, failed)} could not draw it:\n{err}\n\nTry {PICTURE_LABELS.get(alt, alt)} instead?"
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._draw_picture(req, text, alt)

    # -- onboarding -----------------------------------------------------------------------------

    def guide_class(self) -> str:
        return self.ed_audience.text()

    def set_guide_class(self, text: str) -> None:
        self.ed_audience.setText(text)

    def guide_web_account(self) -> None:
        self.show_tab("Free Account")

    def guide_build(self, words: str) -> None:
        self.prompt_edit.setPlainText(words)
        self._run_full_build()

    def open_onboarding(self, *, exec_dialog: bool = True):
        from ui.dialogs.ai_studio_onboarding import AIStudioOnboarding

        dlg = AIStudioOnboarding(self)
        if exec_dialog:
            dlg.exec()
        return dlg
