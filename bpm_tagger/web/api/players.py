"""Player-user administration (Phase 5, docs/plans/phase5-player-users.md §4).

Admin-only CRUD for the local player accounts that log into Run mode. Every player
user is scoped to a set of playlists via player_playlists — a full-library non-admin
login is the shared Guest login (RUN_PASSWORD) only. Passwords are werkzeug hashes,
exactly like the admin and RUN_PASSWORD credentials.

These routes are deliberately NOT in _PLAYER_ALLOWED, so the app-factory player-scope
gate already 403s any player session before it reaches here; the in-handler
``session.role == "player"`` check is belt-and-suspenders, mirroring the guard in
``api_settings_run_password``.
"""

import logging
import sqlite3

from flask import Blueprint, jsonify, request, session

from ..auth import (_check_csrf, is_admin_username, login_required,
                    verify_ui_password)
from ...db.players import PLAYER_ROLES
from ..state import state
from .listen import _LISTEN_MODES

log = logging.getLogger(__name__)

players_bp = Blueprint("api_players", __name__)

MIN_PASSWORD = 8


def _admin_only():
    """None if the caller is an admin, else a (json, status) 403 tuple."""
    if session.get("role") != "admin":
        return jsonify(error="forbidden"), 403
    return None


def _hash(pw: str):
    from werkzeug.security import generate_password_hash
    return generate_password_hash(pw)


def _validate_password(pw: str):
    """None if OK, else an (json, status) error tuple."""
    if len(pw) < MIN_PASSWORD:
        return jsonify(error=f"Password must be at least {MIN_PASSWORD} characters."), 400
    if verify_ui_password(pw):
        return jsonify(error="Password must differ from the admin password."), 400
    return None


def _clean_role(raw):
    """('player' | 'member', None) or (None, a 400 response)."""
    role = str(raw or "player").strip().lower()
    if role not in PLAYER_ROLES:
        return None, (jsonify(error="role must be player or member."), 400)
    return role, None


def _clean_listen_mode(raw):
    """(value, error) for a per-user Listen-mode override.

    None / "" / "inherit" all mean "no override — follow the global
    player_listen_mode setting"; anything else must be one of the four modes."""
    if raw is None:
        return None, None
    mode = str(raw).strip().lower()
    if mode in ("", "inherit"):
        return None, None
    if mode not in _LISTEN_MODES:
        return None, (jsonify(error="listen_mode must be off, on, default, only or null."), 400)
    return mode, None


def _clean_ids(raw) -> list:
    if not isinstance(raw, list):
        return []
    out = []
    for x in raw:
        try:
            out.append(int(x))
        except (ValueError, TypeError):
            continue
    return out


@players_bp.route("/api/players", methods=["GET"])
@login_required
def list_players():
    guard = _admin_only()
    if guard:
        return guard
    users = state().db.list_players()
    # Never leak the hash to the client.
    for u in users:
        u.pop("password_hash", None)
    return jsonify(players=users)



def _clean_library(data: dict):
    """The new account's library (step 5, D2): ``library`` = all | empty | custom
    (with ``library_rules`` [{kind, ref}]). Absent = what the account would have
    seen before libraries (full access / member → all, else its playlists)."""
    choice = data.get("library")
    if choice in (None, ""):
        return None, None
    if choice == "all":
        return [{"kind": "all"}], None
    if choice == "empty":
        return [], None
    if choice == "custom":
        rules = data.get("library_rules")
        if not isinstance(rules, list):
            return None, (jsonify(error="library_rules must be a list."), 400)
        out = []
        for r in rules:
            if not isinstance(r, dict) or r.get("kind") not in ("folder", "playlist"):
                return None, (jsonify(error="A custom library takes folder or playlist rules."), 400)
            try:
                out.append({"kind": r["kind"], "ref": int(r.get("ref"))})
            except (TypeError, ValueError):
                return None, (jsonify(error="A rule needs a numeric ref."), 400)
        return out, None
    return None, (jsonify(error="library must be all, empty or custom."), 400)

@players_bp.route("/api/players", methods=["POST"])
@login_required
def create_player():
    guard = _admin_only()
    if guard:
        return guard
    _check_csrf()
    data = request.get_json(force=True, silent=True) or {}
    username = str(data.get("username") or "").strip()
    if not username:
        return jsonify(error="A username is required."), 400
    # The admin's own username (when one is configured) is taken — a duplicate
    # would be ambiguous at login, where the admin credential wins.
    if is_admin_username(username):
        return jsonify(error="That username is already taken."), 409
    password = str(data.get("password") or "")
    bad = _validate_password(password)
    if bad:
        return bad
    mode, bad = _clean_listen_mode(data.get("listen_mode"))
    if bad:
        return bad
    role, bad = _clean_role(data.get("role", "player"))
    if bad:
        return bad
    rules, bad = _clean_library(data)
    if bad:
        return bad
    db = state().db
    try:
        # A kiosk player is scoped to its playlists unless given full library
        # access; a member always sees the whole library.
        pid = db.add_player(username, _hash(password), bool(data.get("full_access")),
                            _clean_ids(data.get("playlist_ids")), mode, role,
                            library_rules=rules)
    except sqlite3.IntegrityError:
        return jsonify(error="That username is already taken."), 409
    except ValueError as exc:            # a library rule the account can't have
        created = db.get_player_by_username(username.strip().lower())
        if created:
            db.delete_player(created["id"])
        return jsonify(error=str(exc)), 400
    user = db.get_player(pid)
    user["playlist_ids"] = sorted(db.playlist_ids_for_player(pid))
    user.pop("password_hash", None)
    return jsonify(ok=True, player=user)


@players_bp.route("/api/players/<int:pid>", methods=["PATCH"])
@login_required
def patch_player(pid):
    guard = _admin_only()
    if guard:
        return guard
    _check_csrf()
    db = state().db
    if not db.get_player(pid):
        return jsonify(error="not_found"), 404
    data = request.get_json(force=True, silent=True) or {}
    kwargs = {}
    if "full_access" in data:
        kwargs["full_access"] = bool(data["full_access"])
    if "role" in data:
        role, bad = _clean_role(data["role"])
        if bad:
            return bad
        kwargs["role"] = role
    if "enabled" in data:
        kwargs["enabled"] = bool(data["enabled"])
    if "playlist_ids" in data:
        kwargs["playlist_ids"] = _clean_ids(data["playlist_ids"])
    if "listen_mode" in data:
        # Present-but-null clears the override (back to inheriting the global
        # setting); absent leaves it untouched (see update_player's sentinel).
        mode, bad = _clean_listen_mode(data["listen_mode"])
        if bad:
            return bad
        kwargs["listen_mode"] = mode
    db.update_player(pid, **kwargs)
    user = db.get_player(pid)
    user["playlist_ids"] = sorted(db.playlist_ids_for_player(pid))
    user.pop("password_hash", None)
    return jsonify(ok=True, player=user)


@players_bp.route("/api/players/<int:pid>/password", methods=["POST"])
@login_required
def reset_player_password(pid):
    guard = _admin_only()
    if guard:
        return guard
    _check_csrf()
    db = state().db
    if not db.get_player(pid):
        return jsonify(error="not_found"), 404
    new_pw = str((request.get_json(force=True, silent=True) or {}).get("new_password") or "")
    bad = _validate_password(new_pw)
    if bad:
        return bad
    # Changing the hash changes the session stamp, so the user's existing sessions
    # stop validating (see login_required) — a reset logs them out everywhere.
    db.set_player_password(pid, _hash(new_pw))
    return jsonify(ok=True)


@players_bp.route("/api/players/<int:pid>", methods=["DELETE"])
@login_required
def delete_player(pid):
    guard = _admin_only()
    if guard:
        return guard
    _check_csrf()
    # delete_player also drops the player_playlists join rows (no SQLite FKs).
    state().db.delete_player(pid)
    # …and its Subsonic credentials, queue and bookmarks, so a later player
    # reusing the id can't inherit them (auth would refuse a missing player anyway).
    state().db.delete_subsonic_account_data(f"player:{pid}")
    return jsonify(ok=True)
