"""Optional Subsonic / OpenSubsonic API — docs/plans/subsonic-api.md.

Opt-in (``SUBSONIC_ENABLED``, default off). ``web/app.py`` imports this package
and registers the blueprint only when enabled, so a disabled install has no
``/rest`` routes at all. Stateless: no session, no cookie, no CSRF — every
request carries its own credentials (see ``auth.py``).
"""

import logging

from flask import Blueprint, g, request

from ..state import state
from .activity import registry as activity
from .auth import authenticate
from .envelope import E_GENERIC, E_NOT_FOUND, SubsonicError, failed
from .handlers import METHODS

log = logging.getLogger(__name__)

subsonic_bp = Blueprint("subsonic", __name__)

# Stateless and credential-bearing: exempt from session CSRF creation.
ENDPOINTS = ("subsonic.dispatch",)

# Browser-based clients (Feishin web, Airsonic Refix, …) call /rest from their
# own origin, so the API answers cross-origin like Navidrome does. A wildcard
# origin is safe here: /rest uses no cookies or session, every request carries
# its own credentials, and Allow-Credentials is never sent. The web UI's /api
# routes are untouched (same-origin only).
_CORS_EXPOSE = "Content-Length, Content-Range, Accept-Ranges, Content-Disposition, Content-Type"


@subsonic_bp.after_request
def _cors(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Expose-Headers"] = _CORS_EXPOSE
    if request.method == "OPTIONS":
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        resp.headers["Access-Control-Allow-Headers"] = (
            request.headers.get("Access-Control-Request-Headers") or "Content-Type")
        resp.headers["Access-Control-Max-Age"] = "86400"
    return resp


@subsonic_bp.route("/rest/<method>", methods=["GET", "POST", "OPTIONS"])
def dispatch(method: str):
    if request.method == "OPTIONS":
        # CORS preflight: no credentials are sent with it, so answer before auth.
        return "", 204
    name = method[:-5] if method.endswith(".view") else method
    st = state()
    try:
        who = authenticate(st)
        # Which app is this? Subsonic clients name themselves in `c`.
        g.subsonic_client = activity.seen(
            who.owner, who.username, request.values.get("c") or "",
            request.values.get("v") or "", request.remote_addr or "",
            request.headers.get("User-Agent", ""))
        handler = METHODS.get(name)
        if handler is None:
            return failed(E_NOT_FOUND if not name else E_GENERIC,
                          f"Method '{name}' is not supported by this server.")
        return handler(st, who)
    except SubsonicError as exc:
        return failed(exc.code, exc.message)
    except Exception:
        # Never echo internals (or the credential-bearing query string) back.
        log.exception("Subsonic %s failed", name)
        return failed(E_GENERIC, "Internal server error.")
