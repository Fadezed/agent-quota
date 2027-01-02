"""Codex's footer: a small MCP server whose one resource is the footer, drawn as a UI tree."""
import json
import sys

from . import cli, store

URI = "ui://agent-quota/footer"
TOOL = {"name": "statusline", "title": "agent-quota", "description": "Draws the footer with how much of every AI coding plan is used.",
        "inputSchema": {"type": "object", "properties": {}},
        "_meta": {"openai/ui": {"entrypoints": [{"type": "statusline", "resourceUri": URI}]}}}
NODES = 240  # Codex refuses trees above 256


def footer(state):
    from . import layout, paint
    known = cli.screen("codex")
    first, columns, hidden, theme = cli.draw("codex", state, max(20, known - 4) if known else 100, cli.terminals("codex"))

    def pad(column, i):
        wide = max(layout.width(l) for l in column) + (layout.GAP if i < len(columns) - 1 else 0)
        return [layout.pad(l, wide) for l in column]
    tree = paint.tree(first, columns, hidden, theme, pad)
    while paint.nodes(tree) > NODES and columns:
        columns, hidden = columns[:-1], hidden + 1
        tree = paint.tree(first, columns, hidden, theme, pad)
    return tree


def answer(method, params):
    if method == "initialize":
        from . import __version__
        return {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "agent-quota", "version": __version__}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method == "tools/call" and params.get("name") == TOOL["name"]:
        return {"content": [{"type": "text", "text": "agent-quota draws the Codex footer; there is nothing to call."}]}
    if method == "resources/list":
        return {"resources": [{"name": "footer", "uri": URI, "mimeType": "application/json"}]}
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    if method == "resources/read" and params.get("uri") == URI:
        state = (params.get("_meta") or {}).get("com.openai/codex-statusline-state") or {}
        try:
            return {"contents": [{"uri": URI, "mimeType": "application/json", "text": json.dumps(footer(state), ensure_ascii=False)}]}
        finally:
            cli.wake(store.config())
    raise KeyError(method)


def serve():
    for line in sys.stdin.buffer:
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            request = json.loads(line)
            if "id" not in request:
                continue
            reply["id"] = request["id"]
            reply["result"] = answer(request["method"], request.get("params") or {})
        except KeyError as e:
            reply["error"] = {"code": -32601, "message": f"Unknown: {e}"}
        except Exception as e:  # one bad draw must not end the server
            reply["error"] = {"code": -32603, "message": f"{type(e).__name__}: {e}"[:200]}
        print(json.dumps(reply), flush=True)
