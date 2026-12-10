"""The optional MCP server's HTTP endpoint, the same tools as a plain REST
API (``/api/v1/tools``), and the settings toggle they share.

``POST /api/mcp`` speaks the Model Context Protocol's Streamable HTTP
transport in its simplest, stateless form: each request carries one JSON-RPC
message and gets one JSON answer (no SSE stream, no session id). It is off
unless ``mcp_enabled`` is set (404 otherwise), and authenticates with an API
key from Settings → Integrations → API keys: ``mcp`` reads, ``mcp:write`` reads
and edits. No session, no CSRF token. The protocol and the tools live in
``bpm_tagger.web.mcp``, imported only when a request arrives.

``GET /api/v1/tools`` lists the tools a key may call and ``POST
/api/v1/tools/<name>`` calls one with a JSON object of arguments, for scripts
and programs that don't speak MCP: same keys, same checks, same results.
"""

import logging

from flask import Blueprint, jsonify, request, session

from ...config import save_settings
from ..auth import _check_csrf, login_required
from ..state import state
from .ingest import _bearer

log = logging.getLogger(__name__)

mcp_bp = Blueprint("api_mcp", __name__)

MCP_SCOPES = ("mcp", "mcp:write")


def _origin_ok() -> bool:
    """MCP's guard against DNS rebinding: a browser's request carries an Origin,
    and it must be this server's own. Desktop clients send none."""
    origin = request.headers.get("Origin")
    if not origin:
        return True
    allowed = {request.host_url.rstrip("/")}
    public = str(state().config.get("ui_public_url") or "").rstrip("/")
    if public:
        allowed.add(public)
    return origin.rstrip("/") in allowed


def _gate():
    """(the API key's view, None) when the request may go on, else (None, response)."""
    st = state()
    if not st.config.get("mcp_enabled"):
        return None, (jsonify(error="not_found",
                              message="The tools API and MCP server are off (Settings → Integrations)."), 404)
    if not _origin_ok():
        return None, (jsonify(error="forbidden", message="Cross-origin requests are refused."), 403)
    key = st.db.api_key_for(_bearer(), MCP_SCOPES)
    if key is None:
        return None, (jsonify(error="unauthorized", message="Send an API key with the mcp or mcp:write scope."),
                      401, {"WWW-Authenticate": 'Bearer realm="bpm-tagger"'})
    return key, None


@mcp_bp.route("/api/mcp", methods=["POST", "GET", "DELETE"])
def api_mcp():
    key, denied = _gate()
    if denied:
        return denied
    if request.method != "POST":
        # Stateless server: no server-to-client stream, no session to end.
        return jsonify(error="method_not_allowed"), 405, {"Allow": "POST"}
    from ..mcp import handle_http
    body, status = handle_http(state(), request.get_data(), key)
    if body is None:
        return "", status
    return jsonify(body), status


# ── The same tools as plain REST, for scripts and anything that isn't an MCP client ──

@mcp_bp.route("/api/v1/tools", methods=["GET"])
def api_v1_tools():
    """The tools this key may call, with each one's JSON-schema arguments."""
    key, denied = _gate()
    if denied:
        return denied
    from ..mcp import Context, visible_tools
    ctx = Context(state(), key)
    return jsonify(tools=visible_tools(ctx), can_write=ctx.can_write)


@mcp_bp.route("/api/v1/tools/<name>", methods=["POST"])
def api_v1_tool_call(name: str):
    """Call one tool with a JSON object of arguments: 200 with its result, or
    {error, message} (400 bad arguments, 403 write tool on a read-only key,
    404 unknown tool, 500 tool failure)."""
    key, denied = _gate()
    if denied:
        return denied
    from ..mcp import Context
    from ..mcp.tools import TOOLS, ToolError, call_tool
    ctx = Context(state(), key)
    tool = TOOLS.get(name)
    if tool is None:
        return jsonify(error="unknown_tool", message=f"No tool called {name!r}; GET /api/v1/tools lists them."), 404
    if tool.write and not ctx.can_write:
        return jsonify(error="forbidden", message=f"{name} edits the library: it needs a key with mcp:write."), 403
    raw = request.get_data()
    args = request.get_json(force=True, silent=True) if raw.strip() else {}
    if not isinstance(args, dict):
        return jsonify(error="bad_request", message="Send the arguments as a JSON object."), 400
    try:
        result = call_tool(ctx, tool, args)
    except ToolError as e:
        return jsonify(error="bad_request", message=str(e)), 400
    except Exception as e:
        log.exception("Tools API %s failed", name)
        return jsonify(error="failed", message=f"{name} failed: {e}"), 500
    if tool.write:
        log.info("Tools API %s via key %r (%s)%s", name, key.get("name"), key.get("prefix"),
                 " [dry run]" if args.get("dry_run") else "")
    return jsonify(result)


@mcp_bp.route("/api/settings/mcp", methods=["POST"])
@login_required
def api_settings_mcp():
    """Turn the MCP server on or off (admin only, no restart needed)."""
    if session.get("role") != "admin":
        return jsonify(error="forbidden"), 403
    _check_csrf()
    st = state()
    data = request.get_json(force=True, silent=True) or {}
    enabled = bool(data.get("enabled"))
    st.config["mcp_enabled"] = enabled
    save_settings(st.settings_path, {"mcp_enabled": enabled})
    log.info("MCP server %s", "enabled" if enabled else "disabled")
    return jsonify(ok=True, enabled=enabled)
