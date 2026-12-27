"""App factory + Waitress entry point.

``start(config, progress, tagger)`` keeps the exact signature the monolith
exposed and is still launched as a daemon thread from ``main()``.

Since M2 the browser UI is a React SPA built to ``frontend/dist``. Flask serves
that bundle: hashed assets under ``/assets``, the SPA's own static files, and an
``index.html`` catch-all for every non-API client route. The JSON API blueprints
are unchanged.
"""

import logging
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_file, session
from flask.sessions import SecureCookieSessionInterface
from itsdangerous import BadSignature

from ..db import BPMDatabase
from .api.activity import activity_bp
from .api.auth import api_auth_bp
from .api.bulk import bulk_bp
from .api.ecosystem import ecosystem_bp
from .api.grabber import grabber_bp
from .api.images import images_bp
from .api.listen import listen_bp
from .api.loudness import loudness_bp
from .api.lyrics import lyrics_bp
from .api.media import media_bp
from .api.scan import scan_bp
from .api.waveform import waveform_bp
from .api.player_state import player_state_bp
from .api.players import players_bp
from .api.playlist_ops import playlist_ops_bp
from .api.playlists import playlists_bp
from .api.related import related_bp
from .api.run import run_bp
from .api.settings import settings_bp
from .api.stats import stats_bp
from .api.stats_summary import stats_summary_bp
from .api.account import account_bp
from .api.dedup import dedup_bp
from .api.folders import folders_bp
from .api.library import library_bp
from .api.ingest import ingest_bp
from .api.jobs import jobs_bp
from .api.mcp import mcp_bp
from .api.subsonic_admin import subsonic_admin_bp
from .api.tracks import tracks_bp
from .auth import _csrf_token, is_signed_out, longest_session, password_stamp
from . import ecosystem_token, transport
from .state import AppState

log = logging.getLogger(__name__)

# static/ (fonts, favicon) lives at the repository/image root; the built SPA
# lives in frontend/dist next to it.
_ROOT = Path(__file__).resolve().parent.parent.parent
_STATIC_DIR = str(_ROOT / "static")
_FRONTEND_DIST = _ROOT / "frontend" / "dist"

# Endpoints that must not force CSRF-token creation (see _ensure_csrf).
# The SPA obtains its token from /api/me, so /api/login and the static shell are
# exempt.
_CSRF_EXEMPT_ENDPOINTS = (None, "static", "media.healthz", "api_auth.api_login",
                          "spa", "spa_assets", "api_stats_summary.api_stats_summary",
                          # Step 10: an API key authenticates it, not a session.
                          "api_ingest.api_v1_ingest", "api_ingest.api_v1_accounts",
                          "api_ingest.api_v1_library_items",
                          # The optional MCP server: an API key too (web/api/mcp.py).
                          "api_mcp.api_mcp", "api_mcp.api_v1_tools", "api_mcp.api_v1_tool_call",
                          # The bulk jobs for scripts: an API key too (web/api/jobs.py).
                          "api_jobs.api_v1_jobs", "api_jobs.api_v1_job_start",
                          "api_jobs.api_v1_job_status", "api_jobs.api_v1_job_cancel")

# Path prefixes owned by the backend — never served the SPA shell.
# "rest/" is the optional Subsonic API: listed even when it's disabled, so /rest/*
# 404s instead of being handed the SPA shell.
_API_PREFIXES = ("api/", "audio", "healthz", "static/", "assets/", "rest/")

# Player-only ("Run-only") role scope. A session that logged in with the run
# password may reach ONLY these endpoints; every other API endpoint is 403'd by
# _enforce_player_scope. This is a DEFAULT-DENY allowlist: any endpoint added in
# future is automatically off-limits to players until deliberately listed here.
# The SPA shell / static assets (None, "static", "spa", "spa_assets") always
# load so the client router can bounce the player to /run.
_PLAYER_ALWAYS = {None, "static", "spa", "spa_assets"}
_PLAYER_ALLOWED = {
    # Auth / bootstrap
    "api_auth.api_me", "api_auth.api_login", "api_auth.api_logout",
    # Per-user accent preference (a player user persists it; the shared Guest is a no-op)
    "api_auth.api_accent",
    # The account's theme follows it across devices (step 11)
    "api_account.api_account_theme",
    # Cross-device queue snapshot (a player user persists it; the shared Guest is a no-op)
    "api_player_state.api_player_state_get", "api_player_state.api_player_state_put",
    # Building and playing the run queue (+ the playlist sources it can draw from)
    "api_run.api_run_queue", "api_run.api_run_playlists",
    # Reporting run-mode usage: the write-only counter/journal path, the exact
    # sibling of media.api_scrobble below. Without it a kiosk's runs were the
    # only ones the Stats page never saw — and per-account attribution would
    # have no Guest or player-user data to attribute. Write-only: the numbers it
    # feeds are readable on the admin-only /api/stats* endpoints, which stay off
    # this list.
    "api_run.api_run_stat",
    # The Listen (regular player) queue — additionally gated inside the handler
    # by the player_listen_mode setting, so listing it here only opens the door
    # when the admin has turned the feature on.
    "api_listen.api_listen_queue",
    # The radio refill's rating-weighted batch draw — same gate as the queue.
    "api_listen.api_listen_pick",
    # Offline "similar from your library" (Similar panel + similar radio) —
    # scoped to the player's own playlists inside the handler.
    "api_related.related_library",
    "media.audio", "media.healthz", "media.api_scrobble",
    # Now-playing display + the two allowed track flags (star / dislike)
    "api_tracks.api_track", "api_tracks.api_track_cover_get",
    "api_tracks.api_waveform", "api_tracks.api_track_star",
    "api_tracks.api_track_dislike",
    "api_tracks.api_track_rating",
    # Run presets/tolerances (returned filtered to run_* keys for players)
    "settings.api_settings_get",
    # Per-account rating distribution + one run's played tracks: both handlers
    # already self-scope to the caller's own account (a named player can never
    # read another account's numbers or another run's tracks; the shared Guest
    # gets an empty distribution and no runs of its own to look up).
    "api_stats.api_stats_ratings", "api_stats.api_run_tracks",
}


# Member accounts (regular UI, no admin tools) reach everything a player can, plus
# read-only browsing of the library and playlists, the Related panel's catalogue
# lookups, lyrics, run readiness, the activity feed and Music Grabber requests.
# Also DEFAULT-DENY: scanning, tagging, review, duplicates, trash, playlist editing,
# settings writes and account admin stay admin-only.
_MEMBER_ALLOWED = _PLAYER_ALLOWED | {
    # Their own library (step 5): view it, add and remove pool tracks.
    "api_library.api_library", "api_library.api_library_items",
    "api_tracks.api_tracks", "api_tracks.api_artists", "api_tracks.api_artist",
    # The filters' genre/decade menus, and "select every track this filter shows".
    "api_tracks.api_library_facets", "api_tracks.api_track_paths",
    # Rate, star or dislike many picked tracks at once (their own marks).
    "api_bulk.api_tracks_bulk_mark",
    "api_tracks.api_artist_image", "api_tracks.api_albums", "api_tracks.api_album",
    "api_lyrics.api_track_lyrics_get",
    "api_playlists.list_playlists", "api_playlists.playlist_tracks",
    "api_playlists.playlist_stats", "api_playlists.get_playlist_cover",
    "api_playlists.export_m3u",
    # Their own Local playlists (step 6): create, edit, share, delete. The
    # playlist guard refuses anyone else's.
    "api_playlists.add_playlist", "api_playlists.patch_playlist",
    "api_playlists.delete_playlist", "api_playlists.add_local_track",
    "api_playlists.import_into_local", "api_playlists.reorder_local_playlist",
    "api_playlists.remove_local_track", "api_playlists.set_playlist_cover",
    "api_playlists.delete_playlist_cover",
    # Refresh their own smart playlists (the guard refuses synced ones).
    "api_playlists.sync_playlist",
    # Export or preview the tracks they picked on the Library page.
    "api_bulk.api_tracks_bulk_export", "api_bulk.api_tracks_bulk_preview",
    "api_related.related_artists", "api_related.related_tracks",
    "api_related.related_description", "api_related.deezer_artist",
    "api_related.deezer_album", "api_related.deezer_resolve",
    "api_related.deezer_search_artists",
    "api_run.api_run_readiness", "api_run.api_run_ready",
    "api_stats.api_most_played",
    # The library counts and tempo histogram, and their own runs: both handlers
    # hand a non-admin only that slice.
    "api_stats.api_stats", "api_stats.api_stats_runs",
    "api_activity.api_activity", "media.api_progress", "media.api_changelog",
    "api_grabber.grabber_status", "api_grabber.grabber_request",
    "api_grabber.grabber_requests",
    # Their own ListenBrainz link (the handlers refuse other accounts' links)
    "api_account.api_account_listenbrainz", "api_account.api_account_listenbrainz_test",
    "api_account.api_account_listenbrainz_backfill",
    # Their own Navidrome login (step 8); the admin's is the Settings login.
    "api_account.api_account_navidrome", "api_account.api_account_navidrome_test",
    "api_account.api_account_navidrome_sync",
    # Their own preferences (step 11); the handler keeps permissions admin-only.
    "api_account.api_account_prefs",
    # The Library page's folder filter (names only for non-admins)
    "api_folders.api_folders",
    # Single sign-on into a companion app (admin + members only: kiosk players
    # never get a token; the handler also refuses them).
    "api_ecosystem.ecosystem_token_route",
}


# Files anyone may load: no session is read or refreshed for them.
_STATIC_ENDPOINTS = ("static", "spa_assets")


class _RoleSessionInterface(SecureCookieSessionInterface):
    """Give the player ("Run-only") role a longer cookie lifetime than the admin.

    Flask's ``PERMANENT_SESSION_LIFETIME`` is app-wide, so per-role expiry is set
    here: a permanent player session expires ``RUN_SESSION_SECONDS`` from now
    (sliding, since the cookie is re-sent each request); every other session
    keeps Flask's default behaviour."""

    def open_session(self, app, request):
        # Flask refuses any cookie older than PERMANENT_SESSION_LIFETIME, whatever
        # expiry it was sent with, which ended a 30-day player session after one
        # idle day. Same check, with the limit of the role the cookie is for.
        signer = self.get_signing_serializer(app)
        value = request.cookies.get(self.get_cookie_name(app))
        if signer is None or not value:
            return super().open_session(app, request)
        try:
            data = signer.loads(value, max_age=longest_session(app))
            if data.get("role") != "player":
                data = signer.loads(value, max_age=int(app.permanent_session_lifetime.total_seconds()))
            return self.session_class(data)
        except BadSignature:
            return self.session_class()

    def get_expiration_time(self, app, session):
        if session.permanent and session.get("role") == "player":
            secs = int(app.config.get("RUN_SESSION_SECONDS") or 0)
            if secs > 0:
                return datetime.now(timezone.utc) + timedelta(seconds=secs)
        return super().get_expiration_time(app, session)

    def should_set_cookie(self, app, session):
        # A hashed asset is cached publicly and for good; it must never carry
        # anyone's session cookie along (Flask re-sends a sliding one everywhere).
        return request.endpoint not in _STATIC_ENDPOINTS and super().should_set_cookie(app, session)


def create_app(config: dict) -> Flask:
    app = Flask(__name__, static_folder=_STATIC_DIR)
    app.session_interface = _RoleSessionInterface()

    st = AppState()
    st.db = BPMDatabase(config["db_path"])
    st.db.ensure_main_folder(config["music_dir"])   # folder 1 follows MUSIC_DIR
    st.music_dir = config["music_dir"]
    st.write_tags = config.get("write_tags", True)
    st.preserve_mtime = config.get("preserve_mtime", True)
    st.conf_threshold = config.get("review_confidence_threshold", 0.4)
    st.bpm_min = float(config.get("bpm_min", 60.0))
    st.bpm_max = float(config.get("bpm_max", 200.0))
    st.max_login_attempts = int(config.get("ui_max_login_attempts", 5))
    st.lockout_seconds = int(config.get("ui_lockout_seconds", 300))
    st.account_max_login_attempts = int(config.get("ui_account_max_login_attempts", 15))
    st.global_max_login_attempts = int(config.get("ui_global_max_login_attempts", 50))
    st.global_lockout_seconds = int(config.get("ui_global_lockout_seconds", 60))
    st.config = config
    # Too short a secret leaves sign-on off, which otherwise looks like a
    # missing route on the companion's side. Never log the value.
    if config.get("ecosystem_secret") and not ecosystem_token.usable_secret(config["ecosystem_secret"]):
        log.warning("ECOSYSTEM_SECRET is shorter than %d characters: single sign-on stays off.",
                    ecosystem_token.MIN_SECRET_LENGTH)
    st.settings_path = str(Path(config["db_path"]).parent / "settings.json")
    st.signed_out = st.db.signed_out_sessions(time.time())
    app.extensions["state"] = st

    # settings.json from older versions stores the UI password in clear —
    # replace it with a hash on first boot (no-op afterwards).
    try:
        from ..config import migrate_plaintext_password
        migrate_plaintext_password(st.settings_path, config)
    except Exception as exc:  # pragma: no cover - best effort
        log.warning("UI: password-hash migration failed: %s", exc)

    # ListenBrainz tokens are per account now: move the old install-wide token
    # to the admin's link, once per database (no-op afterwards).
    try:
        from ..integrations.listenbrainz import migrate_global_token
        migrate_global_token(st.db, config)
    except Exception as exc:  # pragma: no cover - best effort
        log.warning("UI: ListenBrainz token migration failed: %s", exc)

    # A stable secret key keeps sessions valid across restarts (including the
    # in-place /api/restart). When none is configured, generate one once and
    # persist it so users aren't silently logged out on every restart.
    secret = config.get("ui_secret_key")
    if not secret:
        secret = secrets.token_hex(32)
        config["ui_secret_key"] = secret
        try:
            from ..config import save_settings
            save_settings(st.settings_path, {"ui_secret_key": secret})
            log.info("UI: generated and persisted a UI_SECRET_KEY for stable sessions")
        except Exception as exc:  # pragma: no cover - best effort
            log.warning("UI: could not persist generated secret key: %s", exc)
    app.secret_key = secret
    app.config["UI_PASSWORD"] = config.get("ui_password", "")
    app.config["UI_PASSWORD_HASH"] = config.get("ui_password_hash", "")
    # Optional admin username (empty = password-only login, the historical
    # behaviour). Read live from AppState on each login, so a change from the
    # Settings page applies without a restart.
    app.config["UI_USERNAME"] = str(config.get("ui_username", "") or "").strip()
    # Sessions carry this stamp; login_required rejects sessions minted under a
    # previous password, so a password change logs out every other device.
    app.config["PW_STAMP"] = password_stamp(
        app.config["UI_PASSWORD_HASH"], app.config["UI_PASSWORD"], secret)
    # Player-only ("Run-only") password — a second credential whose sessions are
    # confined to the Run page by the player-scope gate below. Its stamp is None
    # when unset, so login_required never accepts a stale player session once the
    # password is cleared (mirrors PW_STAMP for the admin password).
    app.config["RUN_PASSWORD"] = config.get("run_password", "")
    app.config["RUN_PASSWORD_HASH"] = config.get("run_password_hash", "")
    _run_stamp_src = app.config["RUN_PASSWORD_HASH"] or app.config["RUN_PASSWORD"]
    app.config["RUN_PW_STAMP"] = (
        password_stamp(app.config["RUN_PASSWORD_HASH"], app.config["RUN_PASSWORD"], secret)
        if _run_stamp_src else None)
    # Player session length (see _RoleSessionInterface). Clamped to a sane range.
    _run_days = max(1, min(365, int(config.get("run_session_days", 30) or 30)))
    app.config["RUN_SESSION_SECONDS"] = _run_days * 86400
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(
        hours=int(config.get("ui_session_hours", 24))
    )
    app.config["SESSION_PERMANENT"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    # Mark the cookie Secure when the UI is served over HTTPS — detected from an
    # https UI_PUBLIC_URL, or forced via UI_FORCE_SECURE_COOKIE for a
    # TLS-terminating proxy that forwards plain http (and where the public URL
    # isn't set). Left off for plain-http/local use so login still works there.
    app.config["SESSION_COOKIE_SECURE"] = (
        str(config.get("ui_public_url") or "").lower().startswith("https://")
        or bool(config.get("ui_force_secure_cookie")))

    # Behind a reverse proxy the login lockout must key on the real client IP,
    # not the proxy's. Opt-in via UI_TRUSTED_PROXIES (= number of proxies) so a
    # directly exposed instance can't have its IP spoofed by a forged header.
    trusted = int(config.get("ui_trusted_proxies", 0) or 0)
    if trusted > 0:
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=trusted, x_proto=trusted,
                                x_host=trusted)
        if not app.config["SESSION_COOKIE_SECURE"]:
            log.warning(
                "UI: running behind a proxy but the session cookie is not marked "
                "Secure — if TLS terminates at the proxy, set UI_PUBLIC_URL to your "
                "https origin (or UI_FORCE_SECURE_COOKIE=true) so the cookie is "
                "never sent over plain http")

    for bp in (api_auth_bp, activity_bp, tracks_bp, scan_bp, stats_bp, stats_summary_bp, settings_bp, media_bp,
               playlists_bp, lyrics_bp, images_bp,
               run_bp, related_bp, players_bp, player_state_bp, loudness_bp,
               listen_bp, playlist_ops_bp, waveform_bp, subsonic_admin_bp, grabber_bp,
               account_bp, folders_bp, dedup_bp, library_bp, ingest_bp, mcp_bp, jobs_bp, bulk_bp,
               ecosystem_bp):
        app.register_blueprint(bp)

    # Optional Subsonic API: registered only when enabled, so a disabled install
    # has no /rest routes at all. Imported lazily for the same reason.
    if config.get("subsonic_enabled"):
        from .subsonic import ENDPOINTS as SUBSONIC_ENDPOINTS
        from .subsonic import subsonic_bp
        app.register_blueprint(subsonic_bp)
        csrf_exempt = _CSRF_EXEMPT_ENDPOINTS + SUBSONIC_ENDPOINTS
        st.db.ensure_album_index()
        log.info("Subsonic API enabled at /rest")
    else:
        csrf_exempt = _CSRF_EXEMPT_ENDPOINTS
        # No API, no album-index upkeep: scans don't pay for the triggers.
        st.db.drop_album_index_triggers()

    # ── SPA serving ─────────────────────────────────────────────────────────
    @app.route("/assets/<path:filename>")
    def spa_assets(filename):
        return transport.send_asset(_FRONTEND_DIST / "assets", filename)

    @app.route("/", defaults={"path": ""})
    @app.route("/<path:path>")
    def spa(path):
        # Backend-owned paths are handled by their own routes; if we get here
        # for one, it doesn't exist.
        if path.startswith(_API_PREFIXES):
            abort(404)
        # Serve a real dist file when it exists (e.g. a bundled icon); otherwise
        # hand back index.html so the client router can take over.
        candidate = (_FRONTEND_DIST / path).resolve()
        if path and candidate.is_file() and \
                str(candidate).startswith(str(_FRONTEND_DIST.resolve()) + os.sep):
            return send_file(candidate)
        index = _FRONTEND_DIST / "index.html"
        if not index.is_file():
            return ("Frontend not built. Run `npm run build` in frontend/.", 501)
        return send_file(index)

    @app.after_request
    def _security_headers(resp):
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
        # Vite emits external, hashed script bundles, so 'unsafe-inline' is no
        # longer needed for scripts. Inline styles are still used (React style
        # props), so style-src keeps 'unsafe-inline'.
        # Spotify serves album/playlist art from its image CDNs, and the image
        # picker shows Deezer candidates from dzcdn; allow those hosts so covers
        # render in the UI (default-src stays same-origin). 30-second track
        # previews stream from Deezer's cdns-preview-*.dzcdn.net hosts, so
        # media-src allows *.dzcdn.net too.
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; "
            "img-src 'self' data: https://i.scdn.co https://*.scdn.co "
            "https://*.spotifycdn.com https://*.dzcdn.net; "
            "media-src 'self' https://*.dzcdn.net; "
            "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
        )
        return resp

    app.before_request(transport.limit_body)
    app.after_request(transport.compress)

    @app.before_request
    def _refuse_signed_out():
        # Runs first: a cookie re-sent by a response that was still under way at
        # sign-out (or copied before it) must not count as a session again.
        if request.endpoint not in csrf_exempt and session.get("ok") and is_signed_out(session):
            session.clear()

    @app.before_request
    def _ensure_csrf():
        if request.endpoint not in csrf_exempt:
            _csrf_token()

    @app.before_request
    def _enforce_player_scope():
        # Confine run-only sessions to the Run page's endpoints. SPA/static
        # routes still load (so the client router can redirect to /run); any
        # other API endpoint is refused. Admin sessions are unaffected.
        if request.endpoint in _STATIC_ENDPOINTS:
            return
        role = session.get("role")
        if role not in ("player", "member"):
            return
        ep = request.endpoint
        allowed = _MEMBER_ALLOWED if role == "member" else _PLAYER_ALLOWED
        if ep in _PLAYER_ALWAYS or ep in allowed:
            return
        return jsonify(error="forbidden"), 403

    return app


def _weak_env_password(config: dict) -> bool:
    """True when the admin password is a plaintext env value (no stored hash)
    shorter than 8 chars. The UI change-password flow already enforces the
    minimum; this only catches the env fallback."""
    pw = config.get("ui_password") or ""
    return bool(pw and not config.get("ui_password_hash") and len(pw) < 8)


def start(config: dict, progress=None, tagger=None):
    if not (config.get("ui_password") or config.get("ui_password_hash")):
        log.error("UI: UI_PASSWORD is not set — web UI will not start")
        return

    # Warn (don't refuse — refusing would lock out an existing install on
    # upgrade) on a weak env password.
    if _weak_env_password(config):
        log.warning("UI: UI_PASSWORD is shorter than 8 characters — set a longer "
                    "one, or change it in Settings (which stores a hash and drops "
                    "the plaintext value)")

    app = create_app(config)
    st = app.extensions["state"]
    st.progress = progress
    st.tagger = tagger
    from .api.playlists import start_smart_refresher
    st.db.undo_close_stale()
    start_smart_refresher(st.db)

    from waitress import serve
    port = int(config.get("ui_port", 5000))
    log.info("BPM UI running on http://0.0.0.0:%d", port)
    # Worker threads. 12 is plenty for the web UI; Subsonic apps are far more
    # parallel (cover grids, look-ahead streams), and a request that finds every
    # thread busy waits in Waitress's queue — for an audio stream, that's a
    # playback stall. So the default doubles while the API is on.
    threads = int(config.get("ui_threads") or (24 if config.get("subsonic_enabled") else 12))
    # Waitress spools a request body to disk before the app sees it, up to 1 GB by
    # default. The largest one accepted here is an audio upload.
    max_body = max(transport.MAX_BODY, (int(config.get("ingest_max_mb") or 300) + 1) << 20)
    serve(app, host="0.0.0.0", port=port, threads=max(4, min(64, threads)),
          max_request_body_size=max_body)
