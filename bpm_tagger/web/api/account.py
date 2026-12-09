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


# ── Navidrome (step 8, D4) ────────────────────────────────────────────────────
# The admin's Navidrome login is the one in Settings → Integrations (it also
# drives rescans and playlist syncs); every other account links its own user.

def _nd_view(owner: str) -> dict:
    st = state()
    from ...config import navidrome_active
    from ...integrations.navidrome_accounts import server_url
    base = {"owner": owner, "server": bool(server_url(st.config)),
            "active": navidrome_active(st.config),
            "star_sync": bool(st.config.get("navidrome_star_sync")),
            "rating_sync": bool(st.config.get("navidrome_sync_ratings")),
            "scrobble": bool(st.config.get("navidrome_scrobble"))}
    if owner == "admin":
        return {**base, "settings_login": True,
                "username": str(st.config.get("navidrome_user") or ""),
                "enabled": bool(st.config.get("navidrome_user") and st.config.get("navidrome_pass")),
                "has_password": bool(st.config.get("navidrome_pass")),
                "last_error": None, "last_sync_at": None}
    link = st.db.get_link(owner, "navidrome") or {}
    return {**base, "settings_login": False,
            "username": str(link.get("username") or ""),
            "enabled": bool(link.get("enabled")),
            "has_password": bool(str(link.get("secret") or "")),
            "last_error": link.get("last_error"), "last_sync_at": link.get("last_sync_at"),
            "plays_pulled": st.db.nd_play_total(owner)}


@account_bp.route("/api/account/navidrome", methods=["GET", "POST"])
@login_required
def api_account_navidrome():
    data = _body() if request.method == "POST" else {}
    owner, err = _owner(data)
    if err:
        return err
    if request.method == "POST":
        _check_csrf()
        if owner == "admin":
            return jsonify(ok=False, error="The admin's Navidrome login is set in "
                                           "Settings → Integrations."), 400
        pwd = str(data.get("password") or "")
        secret = None
        if pwd and pwd != _MASK:
            secret = pwd
        elif data.get("clear_password"):
            secret = ""
        username = data.get("username")
        enabled = data.get("enabled")
        state().db.set_link(owner, "navidrome",
                            enabled=None if enabled is None else bool(enabled), secret=secret,
                            username=None if username is None else str(username).strip()[:200])
    return jsonify(ok=True, **_nd_view(owner))


@account_bp.route("/api/account/navidrome/test", methods=["POST"])
@login_required
def api_account_navidrome_test():
    """Check a login against the Navidrome server (the stored password when the
    form still shows it masked)."""
    _check_csrf()
    data = _body()
    owner, err = _owner(data)
    if err:
        return err
    from ...integrations.navidrome_accounts import check_login, creds, server_url
    url = server_url(state().config)
    if not url:
        return jsonify(ok=False, error="No Navidrome server is configured."), 400
    user = str(data.get("username") or "").strip()
    pwd = str(data.get("password") or "")
    if not user or not pwd or pwd == _MASK:
        login = creds(state().db, state().config, owner)
        if owner != "admin" and login is None:
            link = state().db.get_link(owner, "navidrome") or {}
            login = (url, str(link.get("username") or ""), str(link.get("secret") or ""))
        if login is None or not (login[1] and login[2]):
            return jsonify(ok=False, error="Enter a username and password first."), 400
        _url, user_s, pwd_s = login
        user = user or user_s
        pwd = pwd_s if (not pwd or pwd == _MASK) else pwd
    error = check_login(url, user, pwd)
    return jsonify(ok=error is None, message=f"Connected as {user}." if error is None else None,
                   error=error)


@account_bp.route("/api/account/navidrome/sync", methods=["POST"])
@login_required
def api_account_navidrome_sync():
    """Sync this account with its Navidrome user now: ratings and stars when
    those syncs are on, and play counts."""
    _check_csrf()
    data = _body()
    owner, err = _owner(data)
    if err:
        return err
    st = state()
    from ...config import navidrome_active
    from ...integrations.navidrome_accounts import creds
    if not navidrome_active(st.config):
        return jsonify(ok=False, error="Navidrome is not used (standalone mode)."), 400
    if creds(st.db, st.config, owner) is None:
        return jsonify(ok=False, error="Link a Navidrome login and turn it on first."), 400
    from ...integrations.play_sync import pull_play_counts
    from ...integrations.rating_sync import sync_ratings
    from ...integrations.star_sync import sync_stars
    results, errors = {}, []
    jobs = [("plays", pull_play_counts, True),
            ("ratings", sync_ratings, st.config.get("navidrome_sync_ratings")),
            ("stars", sync_stars, st.config.get("navidrome_star_sync"))]
    for name, fn, on in jobs:
        if not on:
            continue
        try:
            res = fn(st.db, st.config, owner)
        except Exception as exc:
            res = {"ok": False, "error": str(exc)}
        results[name] = res
        if not res.get("ok", True):
            errors.append(f"{name}: {res.get('error')}")
    from ...integrations.navidrome_accounts import scrub
    error = scrub("; ".join(errors)) or None
    for res in results.values():
        if isinstance(res, dict) and res.get("error"):
            res["error"] = scrub(res["error"])
    if owner != "admin":
        st.db.note_link_result(owner, "navidrome", error)
    return jsonify(ok=not errors, results=results, error=error, **_nd_view(owner))


@account_bp.route("/api/account/navidrome/accounts")
@login_required
def api_account_navidrome_accounts():
    """Admin: every account's Navidrome link, for the Settings overview."""
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    db = state().db
    rows = [{"owner": "admin", "username_here": admin_username() or "admin", "role": "admin"}]
    rows += [{"owner": f"player:{p['id']}", "username_here": p["username"],
              "role": p.get("role") or "player"} for p in db.list_players()]
    return jsonify(ok=True, accounts=[{**r, **_nd_view(r["owner"])} for r in rows])


# ── preferences (step 11, D8) ────────────────────────────────────────────────
@account_bp.route("/api/account/prefs", methods=["GET", "POST"])
@login_required
def api_account_prefs():
    """An account's own preferences over the install-wide defaults. Members
    edit theirs; the admin edits a player's (``owner``), since the kiosk has no
    settings page. The admin's own values are the Settings page, so only a
    theme is kept for the admin. ``{"values": {key: null}}`` goes back to the
    default; ``can_request`` is the admin's to set."""
    from .. import prefs as pf
    data = _body() if request.method == "POST" else {}
    owner, err = _owner(data)
    if err:
        return err
    st = state()
    if request.method == "POST":
        _check_csrf()
        admin = session.get("role") == "admin"
        raw = data.get("values")
        if not isinstance(raw, dict) or not raw:
            return jsonify(ok=False, error="Send values."), 400
        if owner == "admin" and set(raw) - {"theme"}:
            return jsonify(ok=False, error="Your own defaults are in Settings."), 400
        clean = {}
        try:
            for key, value in raw.items():
                clean[key] = pf.clean(str(key), value, admin=admin)
        except PermissionError as e:
            return jsonify(ok=False, error=f"Only the admin can change {e}."), 403
        except ValueError as e:
            return jsonify(ok=False, error=str(e)), 400
        st.db.set_account_settings(owner, clean)
    return jsonify(ok=True, **pf.view(st, owner))


@account_bp.route("/api/account/theme", methods=["POST"])
@login_required
def api_account_theme():
    """The signed-in account's theme, so it follows the account across devices
    (any role; the shared guest login keeps it in the browser only)."""
    from .. import prefs as pf
    _check_csrf()
    owner = session_owner()
    theme = (_body().get("theme") or None)
    try:
        theme = pf.clean("theme", theme, admin=False)
    except ValueError as e:
        return jsonify(ok=False, error=str(e)), 400
    if owner == "guest":
        return jsonify(ok=True, theme=theme, persisted=False)
    state().db.set_account_settings(owner, {"theme": theme})
    return jsonify(ok=True, theme=theme, persisted=True)
