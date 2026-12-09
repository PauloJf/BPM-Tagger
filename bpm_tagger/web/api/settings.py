"""Settings endpoints for the SPA: GET merged config + JSON POST per section.

Persist to settings.json and update live AppState. GET masks secrets.
"""

import logging
import re

import requests
from flask import Blueprint, current_app, jsonify, request, session

from ...activity import track as track_activity
from ...config import (SERVER_MODES, WAVEFORM_MODES, __version__, effective_server_mode,
                       env_locked_keys, navidrome_credentials_set, save_settings,
                       server_mode_setting)
from ...integrations.navidrome import ping_navidrome
from ...notify.ntfy import NotificationManager
from ..auth import _check_csrf, login_required, password_stamp, verify_ui_password
from ..state import state
from ..weighting import (LEVELS, expected_share, parse_new_factor, parse_weights,
                         weights_from_config)

log = logging.getLogger(__name__)

settings_bp = Blueprint("settings", __name__)

# Admin usernames: the characters a password manager and a login form both
# handle without surprises. Same spirit as the player-user names.
_USERNAME_RE = re.compile(r"^[A-Za-z0-9._@-]+$")

# Values that must never be returned to the client in the clear.
_SECRET_KEYS = {"ui_password", "ui_password_hash", "ui_secret_key",
                "run_password", "run_password_hash",
                "totp_secret", "totp_recovery_hashes",
                "navidrome_pass", "listenbrainz_token", "music_grabber_api_key",
                "stats_api_token"}

# Keys a player-role session is allowed to read from /api/settings — just what
# the Run page needs to render (presets, tolerances, playback buffer, offline
# preloading).
def _player_settings_keys(cfg: dict) -> list:
    return [k for k in cfg if k.startswith("run_") and k != "run_password"
            and k != "run_password_hash"] + [
        "playback_buffer", "preload_ahead", "preload_cache_mb"]


def _json_body() -> dict:
    return request.get_json(force=True, silent=True) or {}


@settings_bp.route("/api/settings")
@login_required
def api_settings_get():
    st = state()
    cfg = dict(st.config)
    # Players get only the run-relevant keys — never the full config (which
    # carries Navidrome hosts, paths, and masked secrets).
    if session.get("role") != "admin":
        keys = _player_settings_keys(cfg)
        out = {k: (sorted(cfg[k]) if isinstance(cfg[k], (set, frozenset)) else cfg[k])
               for k in keys if k in cfg}
        return jsonify(settings=out, version=__version__, env_locked=[])
    out = {}
    for key, val in cfg.items():
        if key in _SECRET_KEYS:
            out[key] = "********" if val else ""
        elif isinstance(val, (set, frozenset)):
            out[key] = sorted(val)
        else:
            out[key] = val
    # Surface how many one-time recovery codes are left (the hashes stay masked).
    out["totp_recovery_remaining"] = len(cfg.get("totp_recovery_hashes") or [])
    # Rating-weighted picking: normalize whatever shape the config holds (env
    # gives a comma string; settings.json / a live update gives a list) so the
    # Settings page always gets six floats and a bool, never a raw string.
    out["pick_use_ratings"] = bool(cfg.get("pick_use_ratings", True))
    out["pick_weights"] = list(parse_weights(cfg.get("pick_weights")))
    out["pick_new_factor"] = parse_new_factor(cfg.get("pick_new_factor"))
    # What the app actually runs as (auto resolves here), for the Navidrome card.
    out["server_mode"] = server_mode_setting(cfg)
    out["server_mode_effective"] = effective_server_mode(cfg)
    out["navidrome_credentials_set"] = navidrome_credentials_set(cfg)
    return jsonify(settings=out, version=__version__, env_locked=env_locked_keys())


@settings_bp.route("/api/settings/ntfy", methods=["POST"])
@login_required
def api_settings_ntfy():
    _check_csrf()
    st = state()
    data = _json_body()
    updates = {
        "ntfy_url":           str(data.get("ntfy_url", "")).strip(),
        "ntfy_topic":         str(data.get("ntfy_topic", "")).strip(),
        "ntfy_batch_size":    int(data.get("ntfy_batch_size", 10) or 10),
        "ntfy_min_interval":  int(data.get("ntfy_min_interval", 300) or 300),
        "ntfy_notify_review": bool(data.get("ntfy_notify_review")),
    }
    st.config.update(updates)
    save_settings(st.settings_path, updates)
    if st.tagger is not None:
        if updates["ntfy_url"] and updates["ntfy_topic"]:
            st.tagger.notifier = NotificationManager(
                ntfy_url=updates["ntfy_url"],
                topic=updates["ntfy_topic"],
                batch_size=updates["ntfy_batch_size"],
                min_interval=updates["ntfy_min_interval"],
                notify_review=updates["ntfy_notify_review"],
            )
        else:
            st.tagger.notifier = None
    return jsonify(ok=True)


@settings_bp.route("/api/settings/scan", methods=["POST"])
@login_required
def api_settings_scan():
    _check_csrf()
    st = state()
    data = _json_body()
    try:
        workers = max(1, min(8, int(data.get("workers", 1) or 1)))
    except (ValueError, TypeError):
        workers = 1
    try:
        conf_thr = max(0.0, min(1.0, float(data.get("review_confidence_threshold", 0.4) or 0.4)))
    except (ValueError, TypeError):
        conf_thr = 0.4
    try:
        bpm_min = float(data.get("bpm_min", 60.0) or 60.0)
        bpm_max = float(data.get("bpm_max", 200.0) or 200.0)
    except (ValueError, TypeError):
        bpm_min, bpm_max = 60.0, 200.0

    wf_mode = str(data.get("compute_waveforms", st.config.get("compute_waveforms", "auto"))).lower()
    if wf_mode not in WAVEFORM_MODES:
        wf_mode = "auto"

    updates = {
        "workers":                     workers,
        "use_deeprhythm":              bool(data.get("use_deeprhythm")),
        "use_essentia":                bool(data.get("use_essentia")),
        "write_tags":                  bool(data.get("write_tags")),
        "preserve_mtime":              bool(data.get("preserve_mtime", True)),
        "compute_waveforms":           wf_mode,
        "review_confidence_threshold": conf_thr,
        "bpm_min":                     bpm_min,
        "bpm_max":                     bpm_max,
    }
    # Env-locked settings are controlled by docker-compose — ignore client edits
    # so they are neither applied nor persisted to settings.json.
    for key in env_locked_keys():
        updates.pop(key, None)
    st.config.update(updates)
    if st.tagger is not None:
        st.tagger.config.update(updates)
    st.conf_threshold = conf_thr
    st.bpm_min = bpm_min
    st.bpm_max = bpm_max
    st.write_tags = updates["write_tags"]
    st.preserve_mtime = st.config.get("preserve_mtime", True)
    save_settings(st.settings_path, updates)
    return jsonify(ok=True)


@settings_bp.route("/api/settings/mode", methods=["POST"])
@login_required
def api_settings_mode():
    _check_csrf()
    st = state()
    valid_modes = ("watch", "watch_all", "scan_all", "scan_unscanned", "scan_review", "report")
    mode = _json_body().get("mode", "watch")
    if mode not in valid_modes:
        return jsonify(ok=False, error="Invalid mode."), 400
    st.config["mode"] = mode
    save_settings(st.settings_path, {"mode": mode})
    return jsonify(ok=True, restart_required=True)


@settings_bp.route("/api/settings/navidrome", methods=["POST"])
@login_required
def api_settings_navidrome():
    _check_csrf()
    st = state()
    data = _json_body()
    updates = {
        "navidrome_url":       str(data.get("navidrome_url", "")).strip(),
        "navidrome_user":      str(data.get("navidrome_user", "")).strip(),
        "navidrome_star_sync": bool(data.get("navidrome_star_sync")),
        "navidrome_sync_ratings": bool(data.get("navidrome_sync_ratings")),
        "navidrome_scrobble":  bool(data.get("navidrome_scrobble")),
    }
    # Only overwrite the stored password when a non-masked value is supplied.
    pw = str(data.get("navidrome_pass", ""))
    if pw and pw != "********":
        updates["navidrome_pass"] = pw.strip()
    st.config.update(updates)
    if st.tagger is not None:
        st.tagger.config.update(updates)
    save_settings(st.settings_path, updates)
    return jsonify(ok=True)


@settings_bp.route("/api/settings/server-mode", methods=["POST"])
@login_required
def api_settings_server_mode():
    """Admin-only: companion (use Navidrome) / standalone (BPM Tagger is the
    server) / auto. Takes effect immediately for rescans, manual syncs and
    scrobbles; the background scheduler checks it on every pass."""
    _check_csrf()
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    st = state()
    mode = str(_json_body().get("server_mode", "")).strip().lower()
    if mode not in SERVER_MODES:
        return jsonify(ok=False, error="Server mode must be auto, companion or standalone."), 400
    st.config["server_mode"] = mode
    if st.tagger is not None:
        st.tagger.config["server_mode"] = mode
    save_settings(st.settings_path, {"server_mode": mode})
    return jsonify(ok=True, server_mode=mode, server_mode_effective=effective_server_mode(st.config))


@settings_bp.route("/api/settings/listenbrainz", methods=["POST"])
@login_required
def api_settings_listenbrainz():
    _check_csrf()
    st = state()
    data = _json_body()
    updates = {
        "listenbrainz_enabled": bool(data.get("listenbrainz_enabled")),
        "listenbrainz_owners": "all" if data.get("listenbrainz_owners") == "all" else "admin",
    }
    # Same masking rule as the other secrets: only a real new value overwrites.
    tok = str(data.get("listenbrainz_token", "")).strip()
    if tok and tok != "********":
        updates["listenbrainz_token"] = tok
    elif data.get("clear_token"):
        updates["listenbrainz_token"] = ""
    st.config.update(updates)
    if st.tagger is not None:
        st.tagger.config.update(updates)
    save_settings(st.settings_path, updates)
    return jsonify(ok=True)


@settings_bp.route("/api/settings/test-listenbrainz", methods=["POST"])
@login_required
def api_test_listenbrainz():
    _check_csrf()
    from ...integrations.listenbrainz import validate_token
    tok = str(_json_body().get("listenbrainz_token", "")).strip()
    if not tok or tok == "********":  # masked in the UI: test the stored one
        tok = str(state().config.get("listenbrainz_token", ""))
    ok, msg = validate_token(tok)
    return jsonify(ok=ok, message=f"Connected as {msg}." if ok else None, error=None if ok else msg)


@settings_bp.route("/api/settings/listenbrainz/backfill", methods=["GET", "POST"])
@login_required
def api_listenbrainz_backfill():
    """POST starts the export of every not-yet-exported play (background);
    GET reports progress plus how many plays are sent / waiting."""
    st = state()
    from ...integrations.listenbrainz import (backfill_status, configured, owner_filter,
                                              start_backfill)
    if request.method == "POST":
        _check_csrf()
        if not configured(st.config):
            return jsonify(ok=False, error="Enable ListenBrainz and save a token first."), 400
        if not start_backfill(st.db, st.config):
            return jsonify(ok=False, error="A backfill is already running."), 409
    return jsonify(ok=True, **backfill_status(), counts=st.db.count_lb(owner_filter(st.config)))


@settings_bp.route("/api/settings/playback", methods=["POST"])
@login_required
def api_settings_playback():
    _check_csrf()
    st = state()
    data = _json_body()
    try:
        buf = max(0.0, min(30.0, float(data.get("playback_buffer", 3) or 3)))
    except (ValueError, TypeError):
        buf = 3.0
    try:
        # -30..-5 LUFS spans "quiet podcast" to "loudness-war master"; -14 is the
        # streaming-platform norm and the default.
        target = max(-30.0, min(-5.0, float(data.get("loudness_target_lufs", -14) or -14)))
    except (ValueError, TypeError):
        target = -14.0
    try:
        # 0 turns the automatic look-ahead off entirely.
        preload_ahead = max(0, min(20, int(data.get("preload_ahead", 5))))
    except (ValueError, TypeError):
        preload_ahead = 5
    try:
        preload_cache_mb = max(50, min(5000, int(data.get("preload_cache_mb", 500))))
    except (ValueError, TypeError):
        preload_cache_mb = 500
    updates = {
        "playback_buffer":      buf,
        "normalize_playback":   bool(data.get("normalize_playback", True)),
        "loudness_target_lufs": target,
        "measure_loudness":     bool(data.get("measure_loudness", True)),
        "preload_ahead":        preload_ahead,
        "preload_cache_mb":     preload_cache_mb,
    }
    st.config.update(updates)
    # The scanner holds its own config copy, so a live scan picks up a
    # measure_loudness change without a restart (mirrors the Navidrome block).
    if st.tagger is not None:
        st.tagger.config.update(updates)
    save_settings(st.settings_path, updates)
    return jsonify(ok=True)


@settings_bp.route("/api/settings/run", methods=["POST"])
@login_required
def api_settings_run():
    _check_csrf()
    st = state()
    data = _json_body()

    def _num(v, lo, hi, dflt):
        try:
            return max(lo, min(hi, float(v)))
        except (ValueError, TypeError):
            return dflt

    from ...config import RUN_PRESET_DEFAULTS
    presets = []
    raw = data.get("run_presets", [])
    if isinstance(raw, list):
        for p in raw[:4]:
            dflt_name, dflt_bpm = RUN_PRESET_DEFAULTS[len(presets)]
            if isinstance(p, dict):
                name = str(p.get("name", "")).strip()[:20] or dflt_name
                bpm = int(_num(p.get("bpm"), 30, 300, dflt_bpm))
            else:  # legacy shape: plain number
                name, bpm = dflt_name, int(_num(p, 30, 300, dflt_bpm))
            presets.append({"name": name, "bpm": bpm})
    presets += [{"name": n, "bpm": b} for n, b in RUN_PRESET_DEFAULTS[len(presets):]]

    updates = {
        "run_presets":           presets,
        "run_octave_fold":       bool(data.get("run_octave_fold", True)),
        "run_queue_size":        int(_num(data.get("run_queue_size"), 1, 200, 20)),
        "run_stretch_limit_pct": _num(data.get("run_stretch_limit_pct"), 1, 50, 15.0),
        "run_preload_tracks":    int(_num(data.get("run_preload_tracks"), 1, 50, 10)),
    }
    st.config.update(updates)
    save_settings(st.settings_path, updates)
    return jsonify(ok=True)


@settings_bp.route("/api/settings/ratings", methods=["POST"])
@login_required
def api_settings_ratings():
    """Admin-only: the global rating-weighted-picking knobs (D7) — the "Use
    ratings" toggle, the six level weights (order: 1,2,3,unrated,4,5), and the
    new-songs multiplier. One shared setting applied to every account's own
    ratings; parse_weights/parse_new_factor clamp and fall back to the
    Moderate defaults on anything malformed, so this endpoint never 400s on a
    bad number — it just normalizes."""
    _check_csrf()
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    st = state()
    data = _json_body()
    updates = {
        "pick_use_ratings": bool(data.get("pick_use_ratings", True)),
        "pick_weights":     list(parse_weights(data.get("pick_weights"))),
        "pick_new_factor":  parse_new_factor(data.get("pick_new_factor")),
    }
    st.config.update(updates)
    save_settings(st.settings_path, updates)
    return jsonify(ok=True, **updates)


@settings_bp.route("/api/settings/pick-preview")
@login_required
def api_settings_pick_preview():
    """Admin-only: the expected share of picks per rating level for the current
    (possibly unsaved) weights, over one account's library — drives the
    Settings page's live preview bar. Unspecified query params fall back to the
    saved config, so reopening the page previews what's actually in effect.

    ``owner`` (default 'admin') lets the preview show a chosen account's own
    distribution; the counts come from ``rating_distribution`` (D19's Stats
    card query) plus a "new" count so the new-songs multiplier's effect shows
    too — "new" is unrated + unplayed by that account, matching D9, and is
    carved out of "unrated" so the two don't double count."""
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    st = state()
    args = request.args
    cfg = dict(st.config)
    if "use_ratings" in args:
        cfg["pick_use_ratings"] = args.get("use_ratings") not in ("0", "false", "")
    if "weights" in args:
        cfg["pick_weights"] = args.get("weights")
    if "new_factor" in args:
        cfg["pick_new_factor"] = args.get("new_factor")
    owner = str(args.get("owner") or "admin")
    weights = weights_from_config(cfg, owner)

    dist = st.db.rating_distribution(owner)
    counts = {lvl: dist.get(lvl, 0) for lvl in LEVELS}
    # "New" = unrated and unplayed by this account (D9); carve it out of
    # "unrated" so expected_share's ('unrated', 'new') split adds up.
    new = st.db.count_new_for_owner(owner)
    counts["unrated"] = max(0, counts.get("unrated", 0) - new)
    counts["new"] = new
    share = expected_share(counts, weights)
    return jsonify(counts=counts, share=share,
                   use_ratings=weights.use_ratings, weights=list(
                       weights.levels[lvl] for lvl in LEVELS),
                   new_factor=weights.new_factor)


@settings_bp.route("/api/settings/artwork", methods=["POST"])
@login_required
def api_settings_artwork():
    _check_csrf()
    st = state()
    data = _json_body()
    updates = {
        "fetch_artist_images":      bool(data.get("fetch_artist_images")),
        "artist_images_to_library": bool(data.get("artist_images_to_library")),
    }
    st.config.update(updates)
    save_settings(st.settings_path, updates)
    return jsonify(ok=True)


@settings_bp.route("/api/settings/lyrics", methods=["POST"])
@login_required
def api_settings_lyrics():
    _check_csrf()
    st = state()
    data = _json_body()
    mode = str(data.get("lyrics_mode", "embed")).strip()
    if mode not in ("embed", "sidecar"):
        mode = "embed"
    updates = {"lyrics_mode": mode}
    st.config.update(updates)
    if st.tagger is not None:
        st.tagger.config.update(updates)
    save_settings(st.settings_path, updates)
    return jsonify(ok=True)


@settings_bp.route("/api/settings/library", methods=["POST"])
@login_required
def api_settings_library():
    _check_csrf()
    st = state()
    data = _json_body()
    updates = {}
    if "index_tags" in data:
        updates["index_tags"] = bool(data["index_tags"])
    if "ui_public_url" in data:
        updates["ui_public_url"] = str(data["ui_public_url"]).strip()
    if "path_template" in data:
        updates["path_template"] = str(data["path_template"]).strip()
    st.config.update(updates)
    save_settings(st.settings_path, updates)
    return jsonify(ok=True)


@settings_bp.route("/api/settings/test-ntfy", methods=["POST"])
@login_required
def api_test_ntfy():
    _check_csrf()
    data = _json_body()
    url = str(data.get("ntfy_url", "")).strip().rstrip("/")
    topic = str(data.get("ntfy_topic", "")).strip()
    if not (url and topic):
        return jsonify(ok=False, error="URL and topic required"), 400
    try:
        resp = requests.post(f"{url}/{topic}", data=b"BPM Tagger test notification",
                             headers={"Title": "BPM Tagger", "Tags": "white_check_mark"}, timeout=10)
        resp.raise_for_status()
        return jsonify(ok=True, message="Test notification sent")
    except Exception as exc:
        return jsonify(ok=False, error=str(exc))


@settings_bp.route("/api/settings/sync-stars", methods=["POST"])
@login_required
def api_sync_stars():
    """One manual two-way star-sync pass against Navidrome (Part: star sync v1).
    Runs inline on this worker — one getStarred2 call plus a search3 per locally
    changed star, so it returns quickly even for large libraries."""
    _check_csrf()
    st = state()
    from ...integrations.star_sync import sync_stars
    with track_activity("sync", "Syncing with Navidrome"):
        result = sync_stars(st.db, st.config)
    status = 200 if result.get("ok") else 502
    return jsonify(**result), status


@settings_bp.route("/api/settings/sync-ratings", methods=["POST"])
@login_required
def api_sync_ratings():
    """Admin-only: one manual two-way rating-sync pass against Navidrome
    (docs/plans/ratings-weighted-picking.md § "Navidrome rating sync"). Shares
    the same full-library search3 walk as the play-count pull; runs inline on
    this worker."""
    _check_csrf()
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    st = state()
    from ...integrations.rating_sync import sync_ratings
    with track_activity("sync", "Syncing with Navidrome"):
        result = sync_ratings(st.db, st.config)
    status = 200 if result.get("ok") else 502
    return jsonify(**result), status


@settings_bp.route("/api/settings/sync-play-counts", methods=["POST"])
@login_required
def api_sync_play_counts():
    """One manual play-count pull from Navidrome. One-way (Navidrome is the
    source of truth for plays); pages the whole library via search3, so it can
    take a few seconds on a large library but stays a single request."""
    _check_csrf()
    st = state()
    from ...integrations.play_sync import pull_play_counts
    with track_activity("sync", "Syncing with Navidrome"):
        result = pull_play_counts(st.db, st.config)
    status = 200 if result.get("ok") else 502
    return jsonify(**result), status


@settings_bp.route("/api/settings/sync-interval", methods=["POST"])
@login_required
def api_settings_sync_interval():
    """Admin-only: minutes between automatic playlist/star/play-count sync passes.
    0 disables the background scheduler; otherwise clamped to 5–1440. Takes effect on
    the next restart (the scheduler is started once, in the watch-mode entry point)."""
    _check_csrf()
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    st = state()
    try:
        raw = int(_json_body().get("sync_interval_minutes", 0))
    except (ValueError, TypeError):
        return jsonify(ok=False, error="Enter a number of minutes (0 to disable)."), 400
    minutes = 0 if raw <= 0 else max(5, min(1440, raw))
    st.config["sync_interval_minutes"] = minutes
    save_settings(st.settings_path, {"sync_interval_minutes": minutes})
    return jsonify(ok=True, sync_interval_minutes=minutes)


@settings_bp.route("/api/settings/test-navidrome", methods=["POST"])
@login_required
def api_test_navidrome():
    _check_csrf()
    data = _json_body()
    ok, msg = ping_navidrome(str(data.get("navidrome_url", "")).strip(),
                             str(data.get("navidrome_user", "")).strip(),
                             str(data.get("navidrome_pass", "")))
    return jsonify(ok=ok, message=msg if ok else None, error=None if ok else msg)


@settings_bp.route("/api/settings/install-ping", methods=["POST"])
@login_required
def api_settings_install_ping():
    """Record the user's choice for the one-time anonymous install ping.

    Opting in fires the ping immediately (in the background); it only ever sends
    once. Opting out persists ``False`` so the prompt never returns. See
    install_ping.py for exactly what a ping contains."""
    _check_csrf()
    st = state()
    consent = bool(_json_body().get("consent"))
    st.config["install_ping_consent"] = consent
    save_settings(st.settings_path, {"install_ping_consent": consent})
    if consent:
        from ...install_ping import maybe_send_install_ping
        maybe_send_install_ping(st.config, st.settings_path)
    return jsonify(ok=True)


@settings_bp.route("/api/settings/run-password", methods=["POST"])
@login_required
def api_settings_run_password():
    """Admin-only: set, change, or disable the player-only ("Run-only") password.

    Send ``{new_password, confirm_password}`` to set/change it (min 8 chars), or
    ``{disable: true}`` to turn player access off. Changing it invalidates any
    existing player sessions; admin sessions are untouched."""
    _check_csrf()
    if session.get("role") != "admin":  # players can't reach settings anyway
        return jsonify(ok=False, error="Forbidden."), 403
    st = state()
    data = _json_body()

    if data.get("disable"):
        # Persist an empty string (not a removal) so it overrides any RUN_PASSWORD
        # env fallback on the next start; drop the hash entirely.
        _disable_guest(st)
        return jsonify(ok=True, enabled=False)

    new_pw = str(data.get("new_password", ""))
    confirm = str(data.get("confirm_password", ""))
    # The shared Guest login is being phased out: an existing one can still be
    # changed, disabled or converted, but a new one can't be switched on.
    if not (current_app.config.get("RUN_PASSWORD_HASH") or current_app.config.get("RUN_PASSWORD")):
        return jsonify(ok=False, error="The shared guest login is being retired. Add a named player "
                                       "(Settings → People) instead; it can have the whole library."), 400
    if len(new_pw) < 8:
        return jsonify(ok=False, error="Run password must be at least 8 characters."), 400
    if new_pw != confirm:
        return jsonify(ok=False, error="Passwords do not match."), 400
    if verify_ui_password(new_pw):
        return jsonify(ok=False,
                       error="Run password must differ from the admin password."), 400
    from werkzeug.security import generate_password_hash
    hashed = generate_password_hash(new_pw)
    current_app.config["RUN_PASSWORD"] = ""
    current_app.config["RUN_PASSWORD_HASH"] = hashed
    current_app.config["RUN_PW_STAMP"] = password_stamp(hashed, "")
    st.config["run_password"] = ""
    st.config["run_password_hash"] = hashed
    save_settings(st.settings_path, {"run_password_hash": hashed, "run_password": ""})
    return jsonify(ok=True, enabled=True)


def _disable_guest(st) -> None:
    current_app.config["RUN_PASSWORD"] = ""
    current_app.config["RUN_PASSWORD_HASH"] = ""
    current_app.config["RUN_PW_STAMP"] = None
    st.config["run_password"] = ""
    st.config["run_password_hash"] = ""
    save_settings(st.settings_path, {"run_password": "", "run_password_hash": None})


@settings_bp.route("/api/settings/run-password/convert", methods=["POST"])
@login_required
def api_settings_run_password_convert():
    """Admin-only: replace the shared Guest login with a named player.

    Creates a player (default name ``guest``) with the whole library and the
    guest's current password, so people sign in with that username and the same
    password, then turns the Guest login off (its open sessions end)."""
    _check_csrf()
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    st = state()
    hashed = current_app.config.get("RUN_PASSWORD_HASH") or ""
    plain = current_app.config.get("RUN_PASSWORD") or ""
    if not (hashed or plain):
        return jsonify(ok=False, error="The guest login is already off."), 400
    if not hashed:
        from werkzeug.security import generate_password_hash
        hashed = generate_password_hash(plain)
    data = _json_body()
    username = str(data.get("username") or "guest").strip().lower()
    from ..auth import is_admin_username
    if not username or is_admin_username(username):
        return jsonify(ok=False, error="Pick another username."), 400
    import sqlite3
    try:
        pid = st.db.add_player(username, hashed, True, [], None, "player")
    except sqlite3.IntegrityError:
        return jsonify(ok=False, error="That username is already taken."), 409
    _disable_guest(st)
    return jsonify(ok=True, player_id=pid, username=username)


@settings_bp.route("/api/settings/listen-mode", methods=["POST"])
@login_required
def api_settings_listen_mode():
    """Admin-only: what the kiosk (player role) gets besides Run mode.

    off = Run-only kiosk (the original behaviour); on = a Listen tab appears
    next to Run; default = Listen is also the kiosk's landing page; only = pure
    jukebox, Listen replaces Run. Admin/guest sessions always have Listen —
    this governs player-role sessions only. Takes effect on the kiosk's next
    /api/me refresh (usually its next page load), no restart needed."""
    _check_csrf()
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    st = state()
    mode = str(_json_body().get("player_listen_mode", "") or "").strip().lower()
    if mode not in ("off", "on", "default", "only"):
        return jsonify(ok=False, error="Mode must be off, on, default or only."), 400
    st.config["player_listen_mode"] = mode
    save_settings(st.settings_path, {"player_listen_mode": mode})
    return jsonify(ok=True, player_listen_mode=mode)


@settings_bp.route("/api/settings/run-session", methods=["POST"])
@login_required
def api_settings_run_session():
    """Admin-only: how many days a player login stays signed in (1–365)."""
    _check_csrf()
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    st = state()
    try:
        days = max(1, min(365, int(_json_body().get("run_session_days", 30))))
    except (ValueError, TypeError):
        return jsonify(ok=False, error="Enter a number of days (1–365)."), 400
    st.config["run_session_days"] = days
    current_app.config["RUN_SESSION_SECONDS"] = days * 86400
    save_settings(st.settings_path, {"run_session_days": days})
    return jsonify(ok=True, run_session_days=days)


@settings_bp.route("/api/settings/username", methods=["POST"])
@login_required
def api_settings_username():
    """Admin-only: set or clear the optional admin login username.

    Password managers dislike a password-only form, so an admin can name the
    account. It is an identifier, not a secret: the password (and 2FA) still do
    the authenticating, and a blank username keeps working at the login page —
    so setting one can't lock anybody out.
    """
    _check_csrf()
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Admins only."), 403
    st = state()
    name = str(_json_body().get("ui_username", "") or "").strip()
    if name:
        if len(name) > 64:
            return jsonify(ok=False, error="Username must be 64 characters or fewer."), 400
        if not _USERNAME_RE.match(name):
            return jsonify(ok=False, error="Use letters, digits, and . _ - @ only."), 400
        # A username that also names a player user would be ambiguous at login
        # (the admin would win and the player could never sign in).
        if st.db is not None and st.db.get_player_by_username(name):
            return jsonify(ok=False,
                           error="A player user already has that username."), 409
    st.config["ui_username"] = name
    current_app.config["UI_USERNAME"] = name
    # None removes the key, so a cleared username falls back to the UI_USERNAME
    # env var (empty by default = password-only login) on the next start.
    save_settings(st.settings_path, {"ui_username": name or None})
    return jsonify(ok=True, ui_username=name)


@settings_bp.route("/api/settings/password", methods=["POST"])
@login_required
def api_settings_password():
    _check_csrf()
    st = state()
    data = _json_body()
    current = str(data.get("current_password", ""))
    new_pw  = str(data.get("new_password", ""))
    confirm = str(data.get("confirm_password", ""))
    if not verify_ui_password(current):
        return jsonify(ok=False, error="Current password is incorrect."), 400
    if len(new_pw) < 8:
        return jsonify(ok=False, error="New password must be at least 8 characters."), 400
    if new_pw != confirm:
        return jsonify(ok=False, error="New passwords do not match."), 400
    from werkzeug.security import generate_password_hash
    hashed = generate_password_hash(new_pw)
    # Only the hash is kept; the plaintext (env fallback / legacy settings key)
    # stops mattering from here on.
    current_app.config["UI_PASSWORD"] = ""
    current_app.config["UI_PASSWORD_HASH"] = hashed
    st.config["ui_password"] = ""
    st.config["ui_password_hash"] = hashed
    save_settings(st.settings_path, {"ui_password_hash": hashed, "ui_password": None})
    # New stamp invalidates every other session; re-stamp this one so the
    # device that changed the password stays logged in.
    current_app.config["PW_STAMP"] = password_stamp(hashed, "")
    session["pw"] = current_app.config["PW_STAMP"]
    return jsonify(ok=True)


# ── Admin two-factor (TOTP) ───────────────────────────────────────────────────
# Enrolment is two steps so a mistyped/unscanned secret can't lock the admin out:
#   setup   → mint a candidate secret (held in the session, NOT yet active)
#   confirm → verify a live code against it, then enable + issue recovery codes
# Disable requires the current password (removing a security control is sensitive).

def _require_admin():
    """403 for a player session; None for admin. 2FA is an admin-only control."""
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Admins only."), 403
    return None


@settings_bp.route("/api/settings/totp/setup", methods=["POST"])
@login_required
def api_settings_totp_setup():
    """Begin enrolment: return a fresh secret + otpauth URI to scan/enter. The
    secret is stashed in the session (not persisted) until confirm proves it works."""
    if (deny := _require_admin()):
        return deny
    _check_csrf()
    from ..totp import generate_secret, provisioning_uri
    secret = generate_secret()
    session["totp_pending"] = secret
    return jsonify(ok=True, secret=secret,
                   otpauth_uri=provisioning_uri(secret, account="admin"))


@settings_bp.route("/api/settings/totp/confirm", methods=["POST"])
@login_required
def api_settings_totp_confirm():
    """Finish enrolment: verify a code against the pending secret, then enable 2FA
    and return one-time recovery codes (shown once; only their hashes are kept)."""
    if (deny := _require_admin()):
        return deny
    _check_csrf()
    st = state()
    secret = session.get("totp_pending", "")
    if not secret:
        return jsonify(ok=False, error="Start setup again."), 400
    code = str(_json_body().get("code", "") or "").strip()
    from ..totp import generate_recovery_codes, normalize_recovery_code
    from ..totp import verify as totp_verify
    if not totp_verify(secret, code):
        return jsonify(ok=False, error="That code didn't match — check your authenticator and try again."), 400
    from werkzeug.security import generate_password_hash
    codes = generate_recovery_codes()
    hashes = [generate_password_hash(normalize_recovery_code(c)) for c in codes]
    st.config["totp_enabled"] = True
    st.config["totp_secret"] = secret
    st.config["totp_recovery_hashes"] = hashes
    save_settings(st.settings_path, {"totp_enabled": True, "totp_secret": secret,
                                     "totp_recovery_hashes": hashes})
    session.pop("totp_pending", None)
    return jsonify(ok=True, recovery_codes=codes)


@settings_bp.route("/api/settings/totp/disable", methods=["POST"])
@login_required
def api_settings_totp_disable():
    """Turn 2FA off. Requires the current admin password — removing a second
    factor shouldn't be possible from a merely-open session."""
    if (deny := _require_admin()):
        return deny
    _check_csrf()
    st = state()
    if not verify_ui_password(str(_json_body().get("password", ""))):
        return jsonify(ok=False, error="Current password is incorrect."), 400
    st.config["totp_enabled"] = False
    st.config["totp_secret"] = ""
    st.config["totp_recovery_hashes"] = []
    save_settings(st.settings_path, {"totp_enabled": False, "totp_secret": None,
                                     "totp_recovery_hashes": None})
    session.pop("totp_pending", None)
    return jsonify(ok=True)


@settings_bp.route("/api/settings/reset-lockouts", methods=["POST"])
@login_required
def api_settings_reset_lockouts():
    """Admin-only: clear all active login lockouts and attempt counters. Useful
    when a household member trips the lockout and you're still signed in. Clears
    transient state only — it changes no threshold, so it can't weaken the policy."""
    if (deny := _require_admin()):
        return deny
    _check_csrf()
    state().clear_login_lockouts()
    return jsonify(ok=True)
