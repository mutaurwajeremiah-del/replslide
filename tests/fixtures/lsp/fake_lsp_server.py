"""A tiny LSP server for tests (stdio). Publishes a diagnostic for each line containing
TODO, answers completion with fixed items, asks the client for configuration once, and
honours shutdown/exit. Stdlib only."""
import json
import sys

out = sys.stdout.buffer
inp = sys.stdin.buffer


def send(msg):
    body = json.dumps(msg).encode()
    out.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
    out.flush()


def read():
    length = None
    while True:
        line = inp.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            break
        k, _, v = line.partition(b":")
        if k.lower() == b"content-length":
            length = int(v)
    return json.loads(inp.read(length))


def publish(uri, text):
    diags = []
    for i, line in enumerate(text.split("\n")):
        col = line.find("TODO")
        if col >= 0:
            diags.append({"range": {"start": {"line": i, "character": col}, "end": {"line": i, "character": col + 4}},
                          "severity": 2, "source": "fake", "code": "todo", "message": "Unfinished  work"})
    send({"jsonrpc": "2.0", "method": "textDocument/publishDiagnostics", "params": {"uri": uri, "diagnostics": diags}})


asked = False
while True:
    msg = read()
    if msg is None:
        break
    m = msg.get("method")
    if m == "initialize":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"capabilities": {"textDocumentSync": 1, "completionProvider": {}}}})
    elif m == "initialized" and not asked:
        asked = True
        send({"jsonrpc": "2.0", "id": "cfg1", "method": "workspace/configuration", "params": {"items": [{"section": "x"}]}})
    elif m == "textDocument/didOpen":
        td = msg["params"]["textDocument"]
        publish(td["uri"], td["text"])
    elif m == "textDocument/didChange":
        publish(msg["params"]["textDocument"]["uri"], msg["params"]["contentChanges"][-1]["text"])
    elif m == "textDocument/completion":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"isIncomplete": False, "items": [
            {"label": "printf"}, {"label": "puts"}, {"label": "printf"}, {"label": "putchar", "insertText": "putchar"}]}})
    elif m == "shutdown":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": None})
    elif m == "exit":
        break
