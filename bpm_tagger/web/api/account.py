"""Per-account connections: ListenBrainz (docs/plans/users-and-libraries.md, D7).

Every account manages its own link; the admin can also manage any player
account's (``owner`` in the query or body), since the player kiosk has no
settings page. The shared guest login has no account, so it gets 403. The
token is never returned: views carry ``has_token`` only.
"""

from flask import Blueprint, jsonify, request, session

from ...integrations import listenbrainz as lb
from ..auth import _check_csrf, admin_username, login_required, session_owner
from ..state import state

account_bp = Blueprint("api_account", __name__)

_MASK = "********"


def _owner(data: dict | None = None):
    """(owner, error_response). Admin may target any existing account; everyone
    else only their own."""
    me = session_owner()
    if me == "guest":
        return None, (jsonify(ok=False, error="The guest login has no account."), 403)
    wanted = str((data or {}).get("owner") or request.args.get("owner") or "").strip()
    if not wanted or wanted == me:
        return me, None
    if session.get("role") != "admin":
        return None, (jsonify(ok=False, error="Forbidden."), 403)
    if wanted == "admin":
        return wanted, None
    if wanted.startswith("player:") and wanted[7:].isdigit() \
            and state().db.get_player(int(wanted[7:])):
        return wanted, None
    return None, (jsonify(ok=False, error="No such account."), 404)


def _view(owner: str) -> dict:
    db = state().db
    link = db.get_link(owner, lb.SERVICE) or {}
    return {
        "owner": owner,
        "enabled": bool(link.get("enabled")),
        "has_token": bool(str(link.get("secret") or "").strip()),
        "last_error": link.get("last_error"),
        "last_sync_at": link.get("last_sync_at"),
        "counts": db.count_lb(owner),
        "backfill": lb.backfill_status(owner),
    }


def _body() -> dict:
    return request.get_json(force=True, silent=True) or {}


@account_bp.route("/api/account/listenbrainz", methods=["GET", "POST"])
@login_required
def api_account_listenbrainz():
    data = _body() if request.method == "POST" else {}
    owner, err = _owner(data)
    if err:
        return err
    if request.method == "POST":
        _check_csrf()
        token = str(data.get("token") or "").strip()
        secret = None
        if token and token != _MASK:
            secret = token
        elif data.get("clear_token"):
            secret = ""
        enabled = data.get("enabled")
        state().db.set_link(owner, lb.SERVICE,
                            enabled=None if enabled is None else bool(enabled), secret=secret)
    return jsonify(ok=True, **_view(owner))


@account_bp.route("/api/account/listenbrainz/test", methods=["POST"])
@login_required
def api_account_listenbrainz_test():
    _check_csrf()
    data = _body()
    owner, err = _owner(data)
    if err:
        return err
    token = str(data.get("token") or "").strip()
    if not token or token == _MASK:  # masked in the UI: test the stored one
        link = state().db.get_link(owner, lb.SERVICE) or {}
        token = str(link.get("secret") or "")
    ok, msg = lb.validate_token(token)
    return jsonify(ok=ok, message=f"Connected as {msg}." if ok else None,
                   error=None if ok else msg)


@account_bp.route("/api/account/listenbrainz/backfill", methods=["GET", "POST"])
@login_required
def api_account_listenbrainz_backfill():
    """POST starts the export of this account's not-yet-exported plays
    (background); GET reports progress and the sent / waiting counts."""
    data = _body() if request.method == "POST" else {}
    owner, err = _owner(data)
    if err:
        return err
    if request.method == "POST":
        _check_csrf()
        if not lb.configured(state().db, owner):
            return jsonify(ok=False, error="Turn ListenBrainz on and save a token first."), 400
        if not lb.start_backfill(state().db, owner):
            return jsonify(ok=False, error="An export is already running."), 409
    return jsonify(ok=True, **_view(owner))


@account_bp.route("/api/account/listenbrainz/accounts")
@login_required
def api_account_listenbrainz_accounts():
    """Admin: every account's ListenBrainz status, for the Settings overview."""
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    db = state().db
    links = {r["owner"]: r for r in db.list_links(lb.SERVICE)}
    rows = [{"owner": "admin", "username": admin_username() or "admin", "role": "admin"}]
    rows += [{"owner": f"player:{p['id']}", "username": p["username"],
              "role": p.get("role") or "player"} for p in db.list_players()]
    out = []
    for r in rows:
        link = links.get(r["owner"]) or {}
        out.append({**r, "enabled": bool(link.get("enabled")),
                    "has_token": bool(str(link.get("secret") or "").strip()),
                    "last_error": link.get("last_error"),
                    "counts": db.count_lb(r["owner"])})
    return jsonify(ok=True, accounts=out)
