"""The optional MCP server's HTTP endpoint and its settings toggle.

``POST /api/mcp`` speaks the Model Context Protocol's Streamable HTTP
transport in its simplest, stateless form: each request carries one JSON-RPC
message and gets one JSON answer (no SSE stream, no session id). It is off
unless ``mcp_enabled`` is set (404 otherwise), and authenticates with an API
key from Settings → Integrations → API keys: ``mcp`` reads, ``mcp:write`` reads
and edits. No session, no CSRF token. The protocol and the tools live in
``bpm_tagger.web.mcp``, imported only when a request arrives.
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


@mcp_bp.route("/api/mcp", methods=["POST", "GET", "DELETE"])
def api_mcp():
    st = state()
    if not st.config.get("mcp_enabled"):
        return jsonify(error="not_found", message="The MCP server is off (Settings → Integrations)."), 404
    if not _origin_ok():
        return jsonify(error="forbidden", message="Cross-origin requests are refused."), 403
    key = st.db.api_key_for(_bearer(), MCP_SCOPES)
    if key is None:
        return (jsonify(error="unauthorized", message="Send an API key with the mcp or mcp:write scope."),
                401, {"WWW-Authenticate": 'Bearer realm="bpm-tagger"'})
    if request.method != "POST":
        # Stateless server: no server-to-client stream, no session to end.
        return jsonify(error="method_not_allowed"), 405, {"Allow": "POST"}
    from ..mcp import handle_http
    body, status = handle_http(st, request.get_data(), key)
    if body is None:
        return "", status
    return jsonify(body), status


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
