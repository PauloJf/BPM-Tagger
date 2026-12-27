"""Auth helpers: CSRF tokens, brute-force lockout, login_required.

Since the React SPA replaced the Jinja UI (M2), the browser-facing login/logout
routes live in ``api/auth.py`` (JSON). This module now only holds the shared
helpers those routes and the protected API endpoints depend on.
"""

import hashlib
import hmac
import logging
import secrets
import time

from typing import Optional

from flask import abort, current_app, g, jsonify, request, session
from functools import lru_cache, wraps

log = logging.getLogger(__name__)


def same_secret(a: str, b: str) -> bool:
    """Constant-time comparison of two strings. ``hmac.compare_digest`` raises on
    non-ASCII ``str``, and both sides here can be anything a visitor types (or a
    password with an accent in it), so compare the bytes."""
    return hmac.compare_digest(str(a).encode("utf-8", "surrogatepass"),
                               str(b).encode("utf-8", "surrogatepass"))


def _csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def verify_ui_password(candidate: str) -> bool:
    """Check a login/current-password attempt.

    A stored hash (set once the password is changed from the UI) is
    authoritative; the plaintext UI_PASSWORD env var is the fallback for
    fresh installs that never changed it.
    """
    hashed = current_app.config.get("UI_PASSWORD_HASH", "")
    if hashed:
        from werkzeug.security import check_password_hash
        try:
            return check_password_hash(hashed, candidate)
        except Exception:
            return False
    expected = current_app.config.get("UI_PASSWORD", "")
    return bool(expected) and same_secret(candidate, expected)


def admin_username() -> str:
    """The configured admin username, or "" when the admin logs in with a
    password alone (the historical default).

    Read from live AppState first so a change on the Settings page takes effect
    without a restart; ``current_app.config`` is the boot-time fallback."""
    name = ""
    try:
        from .state import state
        cfg = getattr(state(), "config", None)
        if isinstance(cfg, dict):
            name = str(cfg.get("ui_username", "") or "")
    except Exception:
        name = ""
    if not name:
        name = str(current_app.config.get("UI_USERNAME", "") or "")
    return name.strip()


def is_admin_username(candidate: str) -> bool:
    """True when ``candidate`` names the admin account. Matching is
    case-insensitive, mirroring player usernames. False when no admin username
    is configured — a blank username is then the only way in."""
    name = admin_username()
    return bool(name) and str(candidate or "").strip().lower() == name.lower()


def verify_run_password(candidate: str) -> bool:
    """Check a login attempt against the player-only ("Run-only") password.

    Mirrors ``verify_ui_password``: a stored hash (set once changed from the UI)
    is authoritative, else the plaintext ``RUN_PASSWORD`` env fallback. Returns
    False when no run password is configured, so the player role is simply
    unreachable until an admin sets one."""
    hashed = current_app.config.get("RUN_PASSWORD_HASH", "")
    if hashed:
        from werkzeug.security import check_password_hash
        try:
            return check_password_hash(hashed, candidate)
        except Exception:
            return False
    expected = current_app.config.get("RUN_PASSWORD", "")
    return bool(expected) and same_secret(candidate, expected)


@lru_cache(maxsize=1)
def _decoy_hash() -> str:
    """A hash no password matches, made the way account passwords are."""
    from werkzeug.security import generate_password_hash
    return generate_password_hash(secrets.token_hex(16))


def verify_player(username: str, candidate: str) -> Optional[dict]:
    """Return the enabled player-user row whose username+password match, else None.

    Reuses werkzeug ``check_password_hash`` — the same primitive
    ``verify_ui_password`` / ``verify_run_password`` use. Usernames are stored
    lowercased; matching is therefore case-insensitive. Disabled users never match
    (an admin can lock a user out without deleting it)."""
    if not username or not candidate:
        return None
    # Local import avoids any import cycle between auth.py and web.state.
    from .state import state
    db = state().db
    if db is None:
        return None
    row = db.get_player_by_username(username)
    from werkzeug.security import check_password_hash
    if not row or not row.get("enabled"):
        # Do the same work as for a real account, so the response time doesn't
        # tell a stranger which usernames exist.
        check_password_hash(_decoy_hash(), candidate)
        return None
    try:
        if check_password_hash(row["password_hash"], candidate):
            return row
    except Exception:
        return None
    return None


def password_stamp(hashed: str, plain: str, key: str = "") -> str:
    """A short opaque value tied to the current password. Stored in every
    session at login and checked by login_required, so changing the password
    invalidates all previously issued sessions.

    The session cookie is signed, not encrypted: whoever holds one can read the
    stamp. A salted hash gives nothing away, but a plaintext password (the
    UI_PASSWORD / RUN_PASSWORD env vars) must be keyed with the app's secret, or
    a stolen cookie could be used to guess it offline."""
    if hashed:
        return hashlib.sha256(f"pw:{hashed}".encode()).hexdigest()[:16]
    return hmac.new(str(key).encode(), f"pw:{plain}".encode(), hashlib.sha256).hexdigest()[:16]


def _check_csrf():
    token = (request.form.get("csrf_token")
             or request.headers.get("X-CSRF-Token", ""))
    stored = session.get("csrf_token", "")
    if not token or not stored or not same_secret(token, stored):
        abort(403)


def longest_session(app) -> int:
    """Seconds after which no session cookie can still be valid, whatever its role."""
    return max(int(app.permanent_session_lifetime.total_seconds()),
               int(app.config.get("RUN_SESSION_SECONDS") or 0))


def _session_key(sess) -> str:
    """Names one sign-in: every session gets its own CSRF token when it starts."""
    token = sess.get("csrf_token") or ""
    return hashlib.sha256(f"session:{token}".encode()).hexdigest() if token else ""


def sign_out(sess) -> None:
    """End this sign-in for good. The session lives in a signed cookie, so clearing
    it only asks the browser to forget; remembering it here is what makes a copy,
    or one re-sent by a response still under way, worthless."""
    from .state import state
    key = _session_key(sess)
    if key and sess.get("ok"):
        st = state()
        until = time.time() + longest_session(current_app)
        st.signed_out[key] = until
        st.db.add_signed_out(key, until)
    sess.clear()


def is_signed_out(sess) -> bool:
    from .state import state
    return _session_key(sess) in state().signed_out


def login_required(f):
    """Protect an API endpoint. Returns 401 JSON when unauthenticated so the SPA
    can react (redirect to its own /login) instead of following an HTML redirect.
    """
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get("ok"):
            return jsonify(error="unauthorized"), 401
        # Player-USER sessions (Phase 5) carry a player_id and a per-user password
        # stamp — the two global stamps below can't cover them. Validate against the
        # live row instead: a missing/disabled user or a reset password (stamp
        # mismatch) is rejected immediately, so delete/disable/reset all log the user
        # out. The fresh row is stashed on g for the run-scope helper (§3).
        if session.get("role") in ("player", "member") and session.get("player_id") is not None:
            from .state import state
            row = state().db.get_player(session["player_id"])
            if not row or not row.get("enabled"):
                return jsonify(error="unauthorized"), 401
            if session.get("pw") != password_stamp(row["password_hash"], ""):
                return jsonify(error="unauthorized"), 401
            # An admin switching the account's role logs it out, so the session's
            # role always matches the row (and so the scope the app enforces).
            if row.get("role", "player") != session.get("role"):
                return jsonify(error="unauthorized"), 401
            g.player = row
            return f(*args, **kwargs)
        # Admin, or the shared guest (RUN_PASSWORD) player with no player_id. Each
        # role answers to its own password only: accepting either stamp for either
        # role kept an old admin session alive after a password change whenever the
        # guest password was the same as the old admin one.
        key = "PW_STAMP" if session.get("role") == "admin" else "RUN_PW_STAMP"
        stamp = current_app.config.get(key)
        if not stamp or session.get("pw") != stamp:
            return jsonify(error="unauthorized"), 401
        return f(*args, **kwargs)
    return wrapper


def session_owner() -> str:
    """The account key this session's plays and runs are attributed to.

    The convention player_state already stores under — ``'admin'`` (every admin
    session shares one) or ``'player:<id>'`` for a named player user — extended
    with ``'guest'`` for the shared Guest login (RUN_PASSWORD), which has no
    account row and therefore pools every Guest device into one bucket.
    Callers that need a *storable account* (player_state, accent) treat
    ``'guest'`` as "no account"; attribution deliberately keeps it."""
    if session.get("role") in ("player", "member"):
        pid = session.get("player_id")
        return f"player:{pid}" if pid is not None else "guest"
    return "admin"


def is_admin() -> bool:
    """True only for the admin session. Use this (not ``not is_player()``) for
    admin-only checks, so every non-admin role is refused by default."""
    return session.get("role") == "admin"


def is_member() -> bool:
    """True for a member account (regular UI, no admin tools)."""
    return session.get("role") == "member"


def is_player() -> bool:
    """True when the current session authenticated with the run-only password."""
    return session.get("role") == "player"
