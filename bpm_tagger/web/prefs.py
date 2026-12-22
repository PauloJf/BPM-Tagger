"""Per-account preferences (step 11 of docs/plans/users-and-libraries.md, D8).

Every config key is classified once, here:

* ``ACCOUNT_KEYS`` — a person's taste. An account may store its own value
  (``account_settings``); without one it inherits the install-wide value the
  admin sets in Settings. Read them through ``prefs(st, owner)``.
* ``PERMISSION_KEYS`` — per account too, but only the admin sets them.
* ``DEVICE_KEYS`` — depend on the phone's storage and network, not the
  person: install-wide defaults the browser may override for itself.
* everything else in the config is install-wide.

``tests/test_account_prefs.py`` checks every config key against these lists,
so a new key has to be classified before it ships.
"""

from typing import Any, Callable, Optional

from ..config import RUN_PRESET_DEFAULTS
from .weighting import parse_new_factor, parse_weights


def _num(v, lo, hi):
    f = float(v)
    if f != f:                    # NaN
        raise ValueError("not a number")
    return max(lo, min(hi, f))


def _presets(raw) -> list:
    if not isinstance(raw, list) or not raw:
        raise ValueError("run_presets must be a list")
    out = []
    for p in raw[:4]:
        dflt_name, dflt_bpm = RUN_PRESET_DEFAULTS[len(out)]
        if isinstance(p, dict):
            name = str(p.get("name", "")).strip()[:20] or dflt_name
            bpm = int(_num(p.get("bpm", dflt_bpm), 30, 300))
        else:
            name, bpm = dflt_name, int(_num(p, 30, 300))
        out.append({"name": name, "bpm": bpm})
    out += [{"name": n, "bpm": b} for n, b in RUN_PRESET_DEFAULTS[len(out):]]
    return out


def _theme(v):
    if v not in ("light", "dark"):
        raise ValueError("theme must be light or dark")
    return v


ACCOUNT_KEYS: dict[str, Callable[[Any], Any]] = {
    "run_presets":           _presets,
    "run_stretch_limit_pct": lambda v: _num(v, 1, 50),
    "run_octave_fold":       bool,
    "pick_use_ratings":      bool,
    "pick_weights":          lambda v: list(parse_weights(v)),
    "pick_new_factor":       parse_new_factor,
    "normalize_playback":    bool,
    "loudness_target_lufs":  lambda v: _num(v, -30, -5),
    "theme":                 _theme,    # not a config key: no install-wide default
}
PERMISSION_KEYS: dict[str, Callable[[Any], Any]] = {
    "can_request": bool,                # default: music_grabber_members_request
}
DEVICE_KEYS = ("playback_buffer", "preload_ahead", "preload_cache_mb", "run_preload_tracks")
# Describe the install or its files, which everyone shares. ``music_grabber_
# members_request`` is here as the default for the per-account ``can_request``.
INSTALL_WIDE = frozenset("""
    artist_images_to_library bpm_max bpm_min compute_waveforms cover_fill_schedule db_path ecosystem_secret enable_ui
    extensions
    fetch_artist_images fill_notify fill_retry_days fingerprint_enabled index_tags ingest_max_mb install_ping_consent
    install_ping_url install_ping_version isrc_fill_schedule listenbrainz_enabled listenbrainz_owners
    listenbrainz_token loudness_fill_schedule lyrics_fill_schedule lyrics_mode mcp_enabled measure_loudness multi_segment multi_segment_count music_dir
    music_grabber_api_key music_grabber_members_request music_grabber_public_url
    music_grabber_url navidrome_pass navidrome_scrobble navidrome_star_sync
    navidrome_sync_ratings navidrome_url navidrome_user ntfy_batch_size ntfy_min_interval
    ntfy_notify_review ntfy_topic ntfy_url octave_correction path_template player_listen_mode
    preserve_mtime report_path waveform_fill_schedule review_confidence_threshold review_disagree_threshold
    run_password run_password_hash run_queue_size run_session_days segment_duration
    server_mode stats_api_token subsonic_allow_plain_password subsonic_artist_info
    subsonic_enabled subsonic_fetch_lyrics subsonic_run_api subsonic_run_playlists subsonic_transcode
    subsonic_user_management
    sync_interval_minutes totp_enabled totp_recovery_hashes totp_secret
    ui_account_max_login_attempts ui_force_secure_cookie ui_global_lockout_seconds
    ui_global_max_login_attempts ui_lockout_seconds ui_max_login_attempts ui_password
    ui_password_hash ui_port ui_public_url ui_secret_key ui_session_hours ui_threads
    ui_trusted_proxies ui_username use_deeprhythm use_essentia workers write_tags
""".split())


def clean(key: str, value, *, admin: bool) -> Any:
    """The stored form of one value; ``None`` means inherit. Raises
    ``PermissionError`` for a permission key set by a non-admin and
    ``ValueError`` for an unknown key or a bad value."""
    if key in PERMISSION_KEYS:
        if not admin:
            raise PermissionError(key)
        check = PERMISSION_KEYS[key]
    elif key in ACCOUNT_KEYS:
        check = ACCOUNT_KEYS[key]
    else:
        raise ValueError(f"{key} is not a per-account preference")
    if value is None:
        return None
    try:
        return check(value)
    except (TypeError, ValueError) as e:
        raise ValueError(f"{key}: {e}") from e


def _stored(st, owner: Optional[str]) -> dict:
    if not owner or owner == "guest" or st.db is None or not hasattr(st.db, "account_settings"):
        return {}
    return st.db.account_settings(owner)


def prefs(st, owner: Optional[str]) -> dict:
    """The config as ``owner`` sees it: its own values over the install-wide
    ones. The admin's values *are* the install-wide ones (only a theme is kept
    for the admin), and the guest login has no account."""
    stored = _stored(st, owner)
    if not stored:
        return st.config
    own = {k: v for k, v in stored.items() if k in ACCOUNT_KEYS and k != "theme"}
    if owner == "admin" or not own:
        return st.config
    return {**st.config, **own}


def theme(st, owner: Optional[str]) -> Optional[str]:
    return _stored(st, owner).get("theme")


def can_request(st, owner: Optional[str]) -> bool:
    """Whether a member may ask Music Grabber for music: its own flag, else the
    install-wide default for members."""
    stored = _stored(st, owner)
    if "can_request" in stored:
        return bool(stored["can_request"])
    return bool(st.config.get("music_grabber_members_request", True))


def view(st, owner: str) -> dict:
    """What the preferences page shows: the stored values, the defaults they
    override, and the effective result."""
    stored = _stored(st, owner)
    cfg = st.config
    defaults = {k: cfg.get(k) for k in ACCOUNT_KEYS if k != "theme"}
    defaults["pick_weights"] = list(parse_weights(cfg.get("pick_weights")))
    defaults["pick_new_factor"] = parse_new_factor(cfg.get("pick_new_factor"))
    defaults["pick_use_ratings"] = bool(cfg.get("pick_use_ratings", True))
    defaults["theme"] = None
    defaults["can_request"] = bool(cfg.get("music_grabber_members_request", True))
    own = {k: v for k, v in stored.items() if k in ACCOUNT_KEYS or k in PERMISSION_KEYS}
    return {"owner": owner, "values": own, "defaults": defaults,
            "effective": {**defaults, **own},
            "device_keys": list(DEVICE_KEYS),
            "device_defaults": {k: cfg.get(k) for k in DEVICE_KEYS}}
