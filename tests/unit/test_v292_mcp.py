"""v2.9.2: ReplSlide as an MCP server, so a teacher's own assistant can work on a lesson."""
from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

from application.ai_studio.mcp_server import McpServer, client_config, serve
from application.ai_studio.service import AIStudioService
from infrastructure.ai_studio.secrets_store import MemorySecretStore
from test_v292_ai_slides import DRAFT

ROOT = Path(__file__).resolve().parents[2]
MODERN = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {}}


def _rpc(server, method, params=None, ident=1):
    message = {"jsonrpc": "2.0", "id": ident, "method": method}
    if params is not None:
        message["params"] = params
    return server.handle(message)


def _call(server, name, **arguments):
    result = _rpc(server, "tools/call", {"name": name, "arguments": arguments})["result"]
    return result["content"][0]["text"], result["isError"]


def _lesson(server):
    fields = {k: DRAFT[k] for k in ("objectives", "slides", "polls", "code", "takeaway", "transfer_question") if k in DRAFT}
    return _call(server, "create_lesson", topic="Binary search", **fields)


def test_a_current_client_discovers_the_server_without_a_handshake(tmp_path):
    result = _rpc(McpServer(tmp_path), "server/discover", {"_meta": MODERN})["result"]
    assert result["resultType"] == "complete" and "2026-07-28" in result["supportedVersions"]
    assert "tools" in result["capabilities"] and result["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "replslide"
    assert "create_lesson" in result["instructions"]


def test_a_version_it_does_not_speak_is_refused_with_the_ones_it_does(tmp_path):
    old = {**MODERN, "io.modelcontextprotocol/protocolVersion": "2031-01-01"}
    error = _rpc(McpServer(tmp_path), "tools/list", {"_meta": old})["error"]
    assert error["code"] == -32022 and error["data"]["requested"] == "2031-01-01" and error["data"]["supported"]
    assert _rpc(McpServer(tmp_path), "server/discover", {})["error"]["code"] == -32602


def test_an_older_client_can_still_shake_hands(tmp_path):
    server = McpServer(tmp_path)
    result = _rpc(server, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "x"}})["result"]
    assert result["protocolVersion"] == "2025-06-18" and "tools" in result["capabilities"] and result["serverInfo"]["name"] == "replslide"
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert _rpc(server, "ping")["result"] == {}
    assert _rpc(server, "initialize", {"protocolVersion": "1999-01-01"})["result"]["protocolVersion"] == "2025-11-25"


def test_the_tools_are_listed_in_a_steady_order_with_closed_schemas(tmp_path):
    first = _rpc(McpServer(tmp_path), "tools/list", {"_meta": MODERN})["result"]
    names = [t["name"] for t in first["tools"]]
    assert names == [t["name"] for t in _rpc(McpServer(tmp_path), "tools/list")["result"]["tools"]]
    assert {"create_lesson", "read_lesson", "add_slide", "update_slide", "search_files", "undo_last_change"} <= set(names)
    assert not [n for n in names if "present" in n or "run" in n or "share" in n]
    assert all(t["inputSchema"]["additionalProperties"] is False and t["description"] for t in first["tools"])
    assert first["resultType"] == "complete" and first["ttlMs"] > 0


def test_an_assistant_builds_a_lesson_changes_it_and_takes_the_change_back(tmp_path):
    server = McpServer(tmp_path)
    said, failed = _lesson(server)
    assert not failed and "ai_studio_deck.pptx" in said
    assert (tmp_path / "presentation" / "ai_studio_deck.pptx").is_file()
    text, _ = _call(server, "read_lesson")
    assert "Halve the window" in text
    said, failed = _call(server, "update_slide", number=1, title="Think of a number")
    assert not failed and "Think of a number" in (tmp_path / "notes" / "ai_studio_lesson.md").read_text(encoding="utf-8")
    said, failed = _call(server, "undo_last_change")
    assert not failed and "Think of a number" not in _call(server, "read_lesson")[0]


def test_an_existing_lesson_is_not_replaced_by_accident(tmp_path):
    server = McpServer(tmp_path)
    _lesson(server)
    said, failed = _lesson(server)
    assert failed and "replace" in said
    said, failed = _call(server, "create_lesson", topic="Heaps", slides=[{"title": "A heap", "bullets": ["x"], "notes": "y"}], replace=True)
    assert not failed and "A heap" in _call(server, "read_lesson")[0]


def test_mistakes_come_back_as_answers_the_assistant_can_act_on(tmp_path):
    server = McpServer(tmp_path)
    said, failed = _call(server, "add_slide", title="x")
    assert failed and "create_lesson" in said
    assert _call(server, "create_lesson", topic="Empty")[1] is True
    _lesson(server)
    said, failed = _call(server, "remove_slide", number=99)
    assert failed and "99" in said
    assert _rpc(server, "tools/call", {"name": "add_slide", "arguments": "not an object"})["result"]["isError"] is True
    assert _rpc(server, "tools/call", {"name": "open_the_projector", "arguments": {}})["error"]["code"] == -32602
    assert _rpc(server, "resources/list")["error"]["code"] == -32601
    assert server.handle(["not", "a", "request"])["error"]["code"] == -32600


def test_the_app_sees_what_the_assistant_did(tmp_path):
    server = McpServer(tmp_path)
    _lesson(server)
    app = AIStudioService(secrets=MemorySecretStore({}))
    app.bind_project(tmp_path)
    _call(server, "update_slide", number=1, title="Changed outside the app")
    assert app.refresh() is True
    assert "Changed outside the app" in json.dumps(app.lesson_document())
    assert app.refresh() is False


def test_a_suggestion_is_kept_for_the_teacher_to_act_on(tmp_path):
    server = McpServer(tmp_path)
    _lesson(server)
    feature = json.loads(_call(server, "list_app_features")[0])[0]["id"]
    said, failed = _call(server, "suggest_feature", id=feature, why="Good for checking understanding")
    assert not failed, said
    app = AIStudioService(secrets=MemorySecretStore({}))
    app.bind_project(tmp_path)
    assert app.state.extra["assistant_suggestions"][0][1] == "Good for checking understanding"


def test_lines_in_lines_out_and_nothing_else_on_stdout(tmp_path):
    lines = [b"this is not json\n", b"\n", json.dumps({"jsonrpc": "2.0", "id": 7, "method": "ping"}).encode() + b"\n"]
    out = io.BytesIO()
    serve(McpServer(tmp_path), io.BytesIO(b"".join(lines)), out)
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    assert replies[0]["error"]["code"] == -32700 and replies[1] == {"jsonrpc": "2.0", "id": 7, "result": {}}


def test_the_real_app_serves_it_without_opening_a_window(tmp_path):
    ask = "\n".join(
        json.dumps(m)
        for m in (
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "create_lesson", "arguments": {
                "topic": "Heaps", "slides": [{"title": "A heap", "bullets": ["Parent ≥ children"], "notes": "Draw it."}]}}},
        )
    )
    run = subprocess.run(
        [sys.executable, str(ROOT / "app.py"), "--mcp", str(tmp_path)],
        input=(ask + "\n").encode("utf-8"), capture_output=True, timeout=90, cwd=str(tmp_path),
    )
    replies = [json.loads(line) for line in run.stdout.decode("utf-8").splitlines()]
    assert run.returncode == 0 and [r["id"] for r in replies] == [1, 2], run.stderr.decode(errors="replace")[-800:]
    assert replies[1]["result"]["isError"] is False, replies[1]["result"]["content"][0]["text"]
    assert (tmp_path / "presentation" / "ai_studio_deck.pptx").is_file()


def test_the_setup_to_paste_names_the_program_and_the_folder(tmp_path):
    packaged = client_config(tmp_path, executable="C:/Apps/ReplSlide.exe", frozen=True)
    assert packaged["json"]["mcpServers"]["replslide"] == {"command": "C:/Apps/ReplSlide.exe", "args": ["--mcp", str(tmp_path)]}
    source = client_config(tmp_path, executable="C:/py/python.exe", frozen=False)
    args = source["json"]["mcpServers"]["replslide"]["args"]
    assert args[0].endswith("app.py") and args[1:] == ["--mcp", str(tmp_path)]
    assert packaged["command_line"].startswith("claude mcp add replslide -- ") and str(tmp_path) in packaged["command_line"]
