"""JSON auth endpoints for the React SPA (login / logout / me).

These mirror the session, CSRF and per-IP lockout semantics of the Jinja
``auth`` blueprint but speak JSON so the SPA can drive them with
``fetch(..., {credentials: 'same-origin'})`` + an ``X-CSRF-Token`` header. The
legacy form routes (``/login`` / ``/logout``) stay intact for the M0 Jinja UI.
"""

import logging
import time

from flask import Blueprint, current_app, jsonify, request, session

from ...config import __version__, save_settings
from ..auth import (_check_csrf, _csrf_token, admin_username, is_admin_username,
                    login_required, password_stamp, sign_out, verify_player,
                    verify_run_password, verify_ui_password)
from ..state import state

log = logging.getLogger(__name__)

api_auth_bp = Blueprint("api_auth", __name__)


# Longest username looked at: a login attempt's name is kept as a lockout key.
MAX_USERNAME = 256


@api_auth_bp.route("/api/login", methods=["POST"])
def api_login():
    """Authenticate via JSON. Reuses the same lockout counters as the form login."""
    st = state()
    data = request.get_json(force=True, silent=True)
    if not isinstance(data, dict):
        data = {}
    password = data.get("password", "")
    username = str(data.get("username", "") or "").strip()[:MAX_USERNAME]
    ip = request.remote_addr or "unknown"
    # Does this attempt name the admin account (optional UI_USERNAME)? When it
    # does, the username is just an identifier for the same admin credential —
    # resolution and lockout keying both treat it like the blank-username form.
    # With no UI_USERNAME the account is called "admin" everywhere else (Subsonic,
    # the 2FA QR code, so also a password manager's saved login): take that too,
    # unless a named account already goes by it.
    admin_named = is_admin_username(username) or (
        username.lower() == "admin" and not admin_username()
        and st.db.get_player_by_username("admin") is None)
    # The account this attempt targets: a named player by username, or the shared
    # key for an admin/blank-username attempt (admin or the RUN_PASSWORD guest).
    # Keyed lowercase to match the case-insensitive username matching in
    # verify_player, so case variants can't dodge the per-account counter.
    account_key = "__shared__" if (not username or admin_named) else username.lower()
    now = time.time()
    with st.login_lock:
        if st.login_locked(ip, account_key, now):
            retry = st.login_retry_after(ip, account_key, now)
            return jsonify(ok=False, error="locked_out", retry_after=retry), 429, {"Retry-After": str(retry)}
        # Resolution order (Phase 5, + the optional admin username):
        #  * username matches UI_USERNAME → the admin credential (so a password
        #    manager has a user field to store; UI_USERNAME unset = never matches).
        #  * any other username → a named player user (Run page only).
        #  * username blank → admin password wins, else the shared-guest run
        #    password grants the restricted "player" role (unchanged legacy flow).
        #    A blank username keeps working for the admin even with UI_USERNAME
        #    set, so configuring one can never lock the admin out.
        role = None
        player_id = None
        # Set when the admin password is right but the TOTP code was wrong/absent,
        # so the failure below can be reported as a code problem (not a password
        # one) — the password's validity is already implied by that point anyway.
        bad_code = ""
        if isinstance(password, str) and password:
            if username and not admin_named:
                player = verify_player(username, password)
                if player:
                    role = player.get("role") or "player"      # 'player' (kiosk) or 'member'
                    player_id = player["id"]
                    stamp = password_stamp(player["password_hash"], "")
            elif verify_ui_password(password):
                # Admin password correct. Enforce the second factor if enabled.
                if st.config.get("totp_enabled"):
                    code = str(data.get("totp", "") or "").strip()
                    if not code:
                        # First step done — ask for the code and resubmit. This is
                        # not a failed attempt, so it doesn't feed the lockout.
                        return jsonify(ok=False, error="totp_required"), 401
                    bad_code = _consume_second_factor(st, code)
                    if not bad_code:
                        role = "admin"
                        stamp = current_app.config.get("PW_STAMP")
                else:
                    role = "admin"
                    stamp = current_app.config.get("PW_STAMP")
            elif not username and verify_run_password(password):
                # The shared Guest login is password-only — it has no username
                # to give, so an admin-named attempt never lands here.
                role = "player"
                stamp = current_app.config.get("RUN_PW_STAMP")
        if role:
            st.login_succeeded(ip, account_key)
            session.clear()   # nothing from before the sign-in carries over
            session["ok"] = True
            session["role"] = role
            session["pw"] = stamp
            session["player_id"] = player_id   # None for admin + shared guest
            if player_id is not None:
                st.db.touch_player_login(player_id)
            # Persistent (sliding) session for both roles so the configured
            # lifetime is actually honored: admins get UI_SESSION_HOURS (via
            # PERMANENT_SESSION_LIFETIME), players get the longer RUN_SESSION
            # window (see _RoleSessionInterface).
            session.permanent = True
            return jsonify(ok=True, role=role, csrf_token=_csrf_token())
        # The right code, sent a second time: not a guess, so it isn't counted.
        if bad_code == "totp_used":
            return jsonify(ok=False, error=bad_code), 401
        # A wrong code is a real failed attempt — count it so code guessing is
        # rate-limited by the same lockout as password guessing.
        st.login_failed(ip, account_key, now)
        if bad_code:
            return jsonify(ok=False, error=bad_code), 401
    return jsonify(ok=False, error="invalid_password"), 401


def _consume_second_factor(st, code: str) -> str:
    """"" if ``code`` is the current admin TOTP or an unused recovery code, and
    uses it up (a TOTP step works once; a recovery code is removed and the change
    persisted). Otherwise the error to report: ``totp_used`` for a code that was
    already used, else ``totp_invalid``. Called while holding ``login_lock``."""
    from ..totp import matching_step, normalize_recovery_code
    step = matching_step(st.config.get("totp_secret", ""), code)
    if step is not None:
        if step <= st.totp_last_step:
            return "totp_used"
        st.totp_last_step = step
        return ""
    from werkzeug.security import check_password_hash
    hashes = list(st.config.get("totp_recovery_hashes") or [])
    candidate = normalize_recovery_code(code)
    for h in hashes:
        try:
            matched = check_password_hash(h, candidate)
        except Exception:
            matched = False
        if matched:
            hashes.remove(h)
            st.config["totp_recovery_hashes"] = hashes
            save_settings(st.settings_path, {"totp_recovery_hashes": hashes})
            return ""
    return "totp_invalid"


@api_auth_bp.route("/api/logout", methods=["POST"])
def api_logout():
    _check_csrf()
    sign_out(session)
    return jsonify(ok=True)


@api_auth_bp.route("/api/me")
def api_me():
    """Report auth state + a few globals the SPA shell needs on boot.

    Not ``login_required``: an unauthenticated SPA calls this first to learn it
    must show the login screen. A fresh CSRF token is always minted so the
    login POST can be sent immediately.
    """
    st = state()
    authenticated = bool(session.get("ok"))
    role = session.get("role") if authenticated else None
    is_admin = role == "admin"
    resp = {
        "authenticated": authenticated,
        "role": role,
        "version": __version__,
        "csrf_token": _csrf_token(),
    }
    # Player identity (Phase 5): a named player user reports its username; it is always
    # playlist-scoped (full_access=False), so the Run source picker hides Whole-library/
    # Starred. The shared Guest login (no player_id) and admin are full-access with no
    # username. (The server still gates every request regardless of what the client shows.)
    # Per-user accent hue (server-side, follows the account across devices). None
    # means "no preference" → the SPA keeps its per-browser localStorage value.
    resp["accent_hue"] = None
    prow = None
    if role == "player":
        pid = session.get("player_id")
        if pid is not None and st.db is not None:
            prow = st.db.get_player(pid)
            resp["username"] = prow["username"] if prow else None
            resp["full_access"] = bool(prow and prow.get("full_access"))
            resp["accent_hue"] = prow.get("accent_hue") if prow else None
        else:
            resp["username"] = None          # shared Guest login (RUN_PASSWORD)
            resp["full_access"] = True        # accent stays per-browser (no account row)
    elif role == "member":
        pid = session.get("player_id")
        prow = st.db.get_player(pid) if (pid is not None and st.db is not None) else None
        resp["username"] = prow["username"] if prow else None
        resp["full_access"] = True
        resp["accent_hue"] = prow.get("accent_hue") if prow else None
    elif is_admin:
        # The configured admin username (None when the login is password-only),
        # so the UI can show who is signed in.
        resp["username"] = admin_username() or None
        resp["full_access"] = True
        resp["accent_hue"] = st.config.get("accent_hue")
    # Loudness levelling — every role's player needs these on boot to decide
    # whether, and how far, to attenuate a track (see bpm/loudness.py).
    # Per-account preferences (step 11): the account's own levelling and theme
    # over the install-wide values.
    from ..prefs import prefs as _prefs
    from ..prefs import theme as _theme
    from ..auth import session_owner
    owner = session_owner() if authenticated else None
    mine = _prefs(st, owner) if st.db is not None else st.config
    resp["normalize_playback"] = bool(mine.get("normalize_playback", True))
    resp["loudness_target_lufs"] = float(mine.get("loudness_target_lufs", -14))
    resp["theme"] = _theme(st, owner) if st.db is not None else None
    # Offline preloading — every role's player needs these on boot: the
    # look-ahead depth (0 = off) and the audio-cache cap it evicts against.
    resp["preload_ahead"] = int(st.config.get("preload_ahead", 5))
    resp["preload_cache_mb"] = int(st.config.get("preload_cache_mb", 500))
    # Standalone servers don't mention Navidrome in the shell or on Playlists.
    from ...config import navidrome_active
    resp["navidrome"] = navidrome_active(st.config)
    # Kiosk Listen mode: the SPA's player shell routes off this (which tabs a
    # player-role session gets, and where it lands). Admin/guest ignore it —
    # their Listen page is always routable. This is the EFFECTIVE mode — a named
    # player user's own override wins over the global setting — so the SPA needs
    # no knowledge of where the value came from.
    if authenticated:
        from .listen import effective_listen_mode
        resp["listen_mode"] = effective_listen_mode(st, player=prow)
    # Library stats and the install-ping prompt are admin-only — a player session
    # is a locked-down kiosk and never sees them.
    if is_admin and st.db is not None:
        try:
            resp["review_count"] = st.db.count_needs_review()
        except Exception:
            resp["review_count"] = 0
    else:
        resp["review_count"] = 0
    # Prompt for the one-time install ping only for an admin, when a ping URL is
    # configured and the user hasn't answered yet. See install_ping.py.
    resp["install_ping_ask"] = bool(
        is_admin
        and st.config.get("install_ping_consent") is None
        and str(st.config.get("install_ping_url") or "").strip()
    )
    return jsonify(resp)


@api_auth_bp.route("/api/accent", methods=["POST"])
@login_required
def api_accent():
    """Persist the current user's accent hue server-side so it follows the account
    across browsers/devices. Body: ``{"hue": 0-360}`` to set, or ``{"hue": null}``
    to clear (fall back to the client default).

    - A named player user is stored on its ``players`` row.
    - The admin is stored in settings.json (updated in-memory too, no restart).
    - The shared Guest login (RUN_PASSWORD, no account row) has nowhere to persist
      it, so the call is accepted as a no-op and the SPA keeps its localStorage
      value. ``persisted`` in the response says which happened.
    """
    _check_csrf()
    st = state()
    data = request.get_json(force=True, silent=True) or {}
    raw = data.get("hue", None)
    hue = None
    if raw is not None:
        try:
            hue = max(0, min(360, int(raw)))
        except (TypeError, ValueError):
            return jsonify(ok=False, error="invalid_hue"), 400

    role = session.get("role")
    persisted = False
    if role in ("player", "member") and session.get("player_id") is not None:
        if st.db is not None:
            st.db.set_player_accent(session["player_id"], hue)
            persisted = True
    elif role == "admin":
        st.config["accent_hue"] = hue          # None → key removed by save_settings
        save_settings(st.settings_path, {"accent_hue": hue})
        persisted = True
    # else: shared Guest — accepted, but not stored server-side.

    return jsonify(ok=True, accent_hue=hue, persisted=persisted)
