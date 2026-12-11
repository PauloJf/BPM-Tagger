"""Per-account libraries (docs/plans/users-and-libraries.md, step 5, D1).

* A member edits their own library: "Add to my library" / "Remove" on tracks of
  the pool (``library_items``).
* The admin edits every account's rules (``all`` / ``folder`` / ``playlist``)
  and items, their own included: the admin has a library too ("My library"),
  apart from the pool their tools work on.
* Players (kiosk) edit nothing; they see what the admin assigns.
"""

from flask import Blueprint, jsonify, request, session

from ..auth import _check_csrf, login_required, session_owner
from ..state import state

library_bp = Blueprint("api_library", __name__)

_MAX_PATHS = 5000


def _body() -> dict:
    return request.get_json(force=True, silent=True) or {}


def _target_owner(raw):
    """(owner, error response). Members act on themselves; the admin may name
    any account (default: themselves)."""
    role = session.get("role")
    if role == "admin":
        owner = str(raw or "admin")
        if owner != "admin" and not _known_player(owner):
            return None, (jsonify(ok=False, error="No such account."), 404)
        return owner, None
    if role == "member" and session.get("player_id") is not None:
        mine = session_owner()
        if raw not in (None, "", mine):
            return None, (jsonify(ok=False, error="Forbidden."), 403)
        return mine, None
    return None, (jsonify(ok=False, error="Forbidden."), 403)


def _known_player(owner: str) -> bool:
    if not owner.startswith("player:") or not owner[7:].isdigit():
        return False
    return state().db.get_player(int(owner[7:])) is not None


@library_bp.route("/api/library")
@login_required
def api_library():
    owner, err = _target_owner(request.args.get("owner"))
    if err:
        return err
    return jsonify(ok=True, **state().db.library_summary(owner))


@library_bp.route("/api/library/accounts")
@login_required
def api_library_accounts():
    """Every other account's library at a glance (admin)."""
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    db = state().db
    out = [{**db.library_summary(f"player:{p['id']}"), "username": p["username"],
            "role": p.get("role") or "player"} for p in db.list_players()]
    return jsonify(ok=True, accounts=out)


@library_bp.route("/api/library/items", methods=["POST"])
@login_required
def api_library_items():
    """{paths: [...], action: add | remove | reset, owner?}."""
    _check_csrf()
    data = _body()
    owner, err = _target_owner(data.get("owner"))
    if err:
        return err
    action = str(data.get("action") or "")
    state_map = {"add": "added", "remove": "removed", "reset": None}
    if action not in state_map:
        return jsonify(ok=False, error="action must be add, remove or reset."), 400
    paths = data.get("paths")
    if not isinstance(paths, list) or not paths:
        return jsonify(ok=False, error="paths is required."), 400
    db = state().db
    ids = [db.track_id_for_path(str(p)) for p in paths[:_MAX_PATHS]]
    ids = [i for i in ids if i is not None]
    if not ids:
        return jsonify(ok=False, error="Unknown tracks."), 400
    changed = db.set_library_items(owner, ids, state_map[action], "manual")
    return jsonify(ok=True, changed=changed, **db.library_summary(owner))


@library_bp.route("/api/library/rules", methods=["POST"])
@login_required
def api_library_rules():
    """{owner, rules: [{kind, ref}]} — the admin sets an account's rules."""
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    _check_csrf()
    data = _body()
    owner = str(data.get("owner") or "")
    if owner != "admin" and not _known_player(owner):
        return jsonify(ok=False, error="No such account."), 404
    rules = data.get("rules")
    if not isinstance(rules, list):
        return jsonify(ok=False, error="rules must be a list."), 400
    try:
        state().db.set_library_rules(owner, rules)
    except (TypeError, ValueError) as exc:
        return jsonify(ok=False, error=str(exc)), 400
    return jsonify(ok=True, **state().db.library_summary(owner))
