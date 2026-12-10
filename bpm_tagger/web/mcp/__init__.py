"""BPM Tagger's MCP server: the protocol half.

Model Context Protocol over Streamable HTTP, stateless: one JSON-RPC message
per POST, one JSON response back (or 202 for a notification). Only the
``tools`` capability is offered. The tools themselves are in ``tools.py``.

Loaded lazily by ``web/api/mcp.py`` on the first request, so an install that
never turns the server on never imports it.
"""

import json
import logging

from ...config import __version__
from .tools import TOOLS, ToolError, call_tool

log = logging.getLogger(__name__)

# Newest first. The client's version is echoed back when we know it; otherwise
# the newest is offered and the client decides.
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")

INSTRUCTIONS = (
    "BPM Tagger's music library: every track's detected BPM (per detector, with "
    "confidence), tags, ISRC, genre, ratings, play counts and playlists. Tracks "
    "are addressed by their file path, as search_tracks returns it. Start with "
    "library_stats or search_tracks (e.g. filter='review' for tracks whose BPM "
    "needs a human, missing='genre' for untagged ones). Write tools change the "
    "audio files' tags and the database: pass dry_run=true first to see what "
    "would change, and confirm with the user before bulk edits. Ratings and "
    "dislikes are the admin account's.")

# JSON-RPC error codes.
PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = (
    -32700, -32600, -32601, -32602, -32603)


class Context:
    """Who is calling: the API key's view, and what it may do."""

    def __init__(self, st, key: dict):
        self.st = st
        self.key = key
        self.can_write = "mcp:write" in (key.get("scopes") or [])
        # Keys are the admin's: ratings and dislikes land on the admin account.
        self.owner = "admin"


def _error(mid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def _result(mid, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _tool_result(payload, is_error: bool = False) -> dict:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, default=str)
    out = {"content": [{"type": "text", "text": text}], "isError": is_error}
    if isinstance(payload, dict) and not is_error:
        out["structuredContent"] = payload
    return out


def visible_tools(ctx: Context) -> list[dict]:
    return [t.schema() for t in TOOLS.values() if ctx.can_write or not t.write]


def handle_message(ctx: Context, msg) -> dict | None:
    """Answer one JSON-RPC message; None for a notification (no reply)."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _error(msg.get("id") if isinstance(msg, dict) else None, INVALID_REQUEST, "Invalid request")
    method, mid = msg["method"], msg.get("id")
    params = msg.get("params") or {}
    if "id" not in msg:                       # notifications/initialized, cancelled, …
        return None
    if not isinstance(params, dict):
        return _error(mid, INVALID_PARAMS, "params must be an object")

    if method == "initialize":
        asked = params.get("protocolVersion")
        version = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        return _result(mid, {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "bpm-tagger", "title": "BPM Tagger", "version": __version__},
            "instructions": INSTRUCTIONS + ("" if ctx.can_write else
                                            " This key is read-only (scope mcp): write tools are hidden."),
        })
    if method == "ping":
        return _result(mid, {})
    if method == "tools/list":
        return _result(mid, {"tools": visible_tools(ctx)})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        tool = TOOLS.get(name) if isinstance(name, str) else None
        if tool is None or (tool.write and not ctx.can_write):
            return _error(mid, INVALID_PARAMS, f"Unknown tool: {name}")
        if not isinstance(args, dict):
            return _error(mid, INVALID_PARAMS, "arguments must be an object")
        try:
            payload = call_tool(ctx, tool, args)
        except ToolError as e:
            return _result(mid, _tool_result(str(e), is_error=True))
        except Exception as e:  # a tool's bug must not take the endpoint down
            log.exception("MCP tool %s failed", name)
            return _result(mid, _tool_result(f"{name} failed: {e}", is_error=True))
        if tool.write:
            log.info("MCP %s via key %r (%s)%s", name, ctx.key.get("name"), ctx.key.get("prefix"),
                     " [dry run]" if args.get("dry_run") else "")
        return _result(mid, _tool_result(payload))
    if method in ("resources/list", "prompts/list"):
        return _result(mid, {method.split("/")[0]: []})
    return _error(mid, METHOD_NOT_FOUND, f"Method not found: {method}")


def handle_http(st, raw: bytes, key: dict) -> tuple[dict | list | None, int]:
    """(JSON body or None, HTTP status) for one POST body."""
    try:
        msg = json.loads(raw or b"")
    except (ValueError, UnicodeDecodeError):
        return _error(None, PARSE_ERROR, "Parse error"), 400
    ctx = Context(st, key)
    if isinstance(msg, list):                 # a batch (protocol 2025-03-26)
        if not msg:
            return _error(None, INVALID_REQUEST, "Empty batch"), 400
        replies = [r for r in (handle_message(ctx, m) for m in msg) if r is not None]
        return (replies, 200) if replies else (None, 202)
    reply = handle_message(ctx, msg)
    return (reply, 200) if reply is not None else (None, 202)
