"""Configuration: version discovery, env → config table, settings.json overrides."""

import json
import logging
import os
import subprocess
from pathlib import Path

log = logging.getLogger(__name__)

AUDIO_EXTENSIONS = {".mp3", ".flac", ".ogg", ".m4a", ".aac", ".wav", ".opus", ".wv"}

# ── Anonymous install ping ────────────────────────────────────────────────────
# A one-time, opt-in "courtesy ping" so the author can gauge roughly how many
# installs exist. It carries ONLY the app version — no identifier, no library
# data, no usage data, no cookies. See bpm_tagger/install_ping.py.
#
# Delivered to GoatCounter's public pixel endpoint (GET /count?p=…), which needs
# no credential — the right fit for a beacon fired from installs we don't control
# (embedding any token would only be extractable from the public image, and a
# self-reported counter is inherently spoofable either way). GoatCounter is
# privacy-first and does not store IP addresses. Set this empty to make the whole
# feature dormant (no first-run prompt, nothing ever sent); override with the
# INSTALL_PING_URL env var to point it elsewhere or disable it.
INSTALL_PING_URL_DEFAULT = "https://bpmtagger.goatcounter.com/count"


def _parse_install_consent() -> "bool | None":
    """Tri-state install-ping consent from the INSTALL_PING env var.

    ``true`` / ``false`` preset the choice for headless installs (no UI to ask
    in); anything else leaves it unset so the UI asks on first run. settings.json
    overrides this once the user has answered."""
    raw = os.environ.get("INSTALL_PING", "").strip().lower()
    if raw in ("true", "1", "yes", "on"):
        return True
    if raw in ("false", "0", "no", "off"):
        return False
    return None

WAVEFORM_MODES = ("auto", "true", "false")


def _parse_waveform_mode() -> str:
    """COMPUTE_WAVEFORMS: ``auto`` (default — follow ENABLE_UI), ``true`` or
    ``false``. Anything unrecognised falls back to ``auto``."""
    raw = os.environ.get("COMPUTE_WAVEFORMS", "auto").strip().lower()
    if raw in ("1", "yes", "on"):
        raw = "true"
    elif raw in ("0", "no", "off"):
        raw = "false"
    return raw if raw in WAVEFORM_MODES else "auto"


def waveforms_enabled(config: dict) -> bool:
    """Should a scan compute waveform peaks? They only feed the web UI's player
    and track views (which also recompute on demand), so ``auto`` skips the
    extra decode when the UI is off. See docs/plans/core-decoupling.md (A)."""
    mode = str(config.get("compute_waveforms", "auto")).lower()
    if mode == "true":
        return True
    if mode == "false":
        return False
    return bool(config.get("enable_ui"))


# Navidrome companion vs standalone (docs/plans/users-and-libraries.md, step 1).
# ``auto`` picks companion when Navidrome credentials are set, standalone
# otherwise. It is a configuration choice, not a health check: a Navidrome that
# is down in companion mode stays companion (its jobs just fail and retry).
SERVER_MODES = ("auto", "companion", "standalone")


def server_mode_setting(config: dict) -> str:
    raw = str(config.get("server_mode", "auto")).strip().lower()
    return raw if raw in SERVER_MODES else "auto"


def navidrome_credentials_set(config: dict) -> bool:
    return all(str(config.get(k, "")).strip()
               for k in ("navidrome_url", "navidrome_user", "navidrome_pass"))


def effective_server_mode(config: dict) -> str:
    """``companion`` or ``standalone``: what the app actually runs as."""
    mode = server_mode_setting(config)
    if mode == "auto":
        return "companion" if navidrome_credentials_set(config) else "standalone"
    return mode


def navidrome_active(config: dict) -> bool:
    """Should anything talk to Navidrome (rescans, syncs, scrobbles, playlist
    source)? Only in companion mode with credentials. Standalone ignores stored
    credentials, so switching modes never needs them cleared."""
    return effective_server_mode(config) == "companion" and navidrome_credentials_set(config)

# Settings whose UI control is locked when the matching env var is explicitly
# set (e.g. in docker-compose). Maps env var name → config key. A locked key is
# authoritative from the environment: settings.json cannot override it and the
# web UI cannot change it.
_ENV_LOCKABLE = {
    "PRESERVE_MTIME": "preserve_mtime",
}


def env_locked_keys() -> list:
    """Config keys whose env var is explicitly present — locked from UI edits."""
    return [cfg_key for env, cfg_key in _ENV_LOCKABLE.items() if env in os.environ]


# Settings dropped in a past release. A stale settings.json still carries them
# (save_settings only removes a key when handed an explicit None), and
# load_settings_override does a blind config.update — so sweep them out rather
# than let dead keys reappear in the config dict and the /api/settings payload.
# v2.10.0: max stretch became the single run-queue authority.
# v2.18: ratings-weighted picking replaced the two run preference toggles —
# translated once by _migrate_pick_settings before the sweep.
# The music grabber moved to its own project (Music Grabber): its keys are swept from
# the in-memory config but left in settings.json, so `music_grabber import-env` can
# still read the Deezer ARL and the rest from it.
_DEAD_SETTINGS = ("run_tolerance_pct", "run_force_tempo",
                  "run_prefer_starred", "run_prefer_familiar",
                  "grabber_enabled", "spotify_client_id", "spotify_client_secret",
                  "spotify_redirect_uri", "spotify_sync_minutes", "monochrome_base_url",
                  "monochrome_api_key", "monochrome_quality", "deezer_arl", "deezer_quality",
                  "provider_order", "output_format", "grab_workers", "grab_dry_run",
                  "auto_accept_threshold", "ask_threshold", "lyrics_enabled")


def _env_bool(name: str) -> "bool | None":
    raw = os.environ.get(name)
    return None if raw is None else raw.strip().lower() == "true"


def _pick_env_defaults() -> dict:
    """pick_* defaults from the environment. The retired RUN_PREFER_STARRED /
    RUN_PREFER_FAMILIAR still steer them for one release (with a warning):
    prefer_starred=false -> ratings off; prefer_familiar=true -> new songs
    'less' (0.5). The PICK_* vars win when both are set."""
    old_starred, old_familiar = _env_bool("RUN_PREFER_STARRED"), _env_bool("RUN_PREFER_FAMILIAR")
    for name, val in (("RUN_PREFER_STARRED", old_starred), ("RUN_PREFER_FAMILIAR", old_familiar)):
        if val is not None:
            log.warning("%s is deprecated (ratings-weighted picking replaced it) — "
                        "use PICK_USE_RATINGS / PICK_NEW_FACTOR; it will be removed.", name)
    use = _env_bool("PICK_USE_RATINGS")
    if use is None:
        use = True if old_starred is None else old_starred
    new_factor = os.environ.get("PICK_NEW_FACTOR")
    if new_factor is None:
        new_factor = "0.5" if old_familiar else "1"
    return {
        "pick_use_ratings": use,
        "pick_weights":     os.environ.get("PICK_WEIGHTS", "0.1,0.5,1,1,3,6"),
        "pick_new_factor":  new_factor,
    }


def _migrate_pick_settings(data: dict) -> None:
    """Translate a settings.json written before ratings (in place)."""
    if "run_prefer_starred" in data and "pick_use_ratings" not in data:
        data["pick_use_ratings"] = bool(data["run_prefer_starred"])
    if data.get("run_prefer_familiar") and "pick_new_factor" not in data:
        data["pick_new_factor"] = 0.5


def _read_version() -> str:
    # VERSION lives at the repository / image root, one directory above this package.
    root = Path(__file__).resolve().parent.parent
    vf = root / "VERSION"
    if vf.is_file():
        v = vf.read_text().strip()
        if v:
            return v.lstrip("v")
    # Fall back to git tag when running directly from a git checkout
    try:
        v = subprocess.check_output(
            ["git", "describe", "--tags", "--abbrev=0"],
            cwd=str(root),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        if v:
            return v.lstrip("v")
    except Exception:
        pass
    return "dev"


__version__ = _read_version()


def read_changelog() -> str:
    """Return the bundled CHANGELOG.md text (empty string if not present). Lives
    at the repository / image root alongside VERSION; served to the admin UI for
    the 'What's new' popup and the changelog view."""
    root = Path(__file__).resolve().parent.parent
    cf = root / "CHANGELOG.md"
    try:
        return cf.read_text(encoding="utf-8") if cf.is_file() else ""
    except Exception:
        return ""


RUN_PRESET_DEFAULTS = [("Warmup", 120), ("Easy", 155), ("Steady", 165), ("Tempo", 175)]


def _parse_run_presets(raw: str) -> list:
    """``"Name:bpm,Name:bpm,..."`` (bare ``bpm`` allowed) → exactly 4
    ``{name, bpm}`` presets, padded from the defaults."""
    out = []
    for part in str(raw).split(","):
        part = part.strip()
        if not part:
            continue
        name, _, val = part.rpartition(":")
        try:
            bpm = max(30, min(300, int(float(val or part))))
        except (ValueError, TypeError):
            continue
        dflt_name = RUN_PRESET_DEFAULTS[min(len(out), 3)][0]
        out.append({"name": (name.strip() or dflt_name)[:20], "bpm": bpm})
    out = out[:4]
    return out + [{"name": n, "bpm": b} for n, b in RUN_PRESET_DEFAULTS[len(out):]]


def settings_file_path(db_path: str) -> str:
    return str(Path(db_path).parent / "settings.json")


# Read from the environment only: a value for one of these in settings.json is ignored.
ENV_ONLY_SETTINGS = ("ecosystem_secret",)


def load_settings_override(config: dict) -> dict:
    """Merge persisted settings.json overrides into config (overwrites env-var values)."""
    path = settings_file_path(config["db_path"])
    if os.path.isfile(path):
        try:
            with open(path) as f:
                data = json.load(f)
            # Env-locked keys stay authoritative from the environment.
            for key in env_locked_keys():
                data.pop(key, None)
            for key in ENV_ONLY_SETTINGS:
                data.pop(key, None)
            _migrate_pick_settings(data)
            for key in _DEAD_SETTINGS:
                data.pop(key, None)
            config.update(data)
        except Exception as exc:
            log.warning("Could not load settings override: %s", exc)
    return config


def save_settings(settings_path: str, updates: dict) -> None:
    """Merge updates into settings.json at settings_path (creating it if absent).

    A value of ``None`` removes the key. The file is created/kept at 0600 —
    it holds secrets (Navidrome password, Deezer ARL, the session secret key).
    """
    existing = {}
    if os.path.isfile(settings_path):
        try:
            with open(settings_path) as f:
                existing = json.load(f)
        except Exception:
            pass
    for key, val in updates.items():
        if val is None:
            existing.pop(key, None)
        else:
            existing[key] = val
    fd = os.open(settings_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(existing, f, indent=2)
    try:  # pre-existing file keeps its old mode — tighten it too
        os.chmod(settings_path, 0o600)
    except OSError:
        pass


def migrate_plaintext_password(settings_path: str, config: dict) -> None:
    """One-time migration: settings.json used to store the UI password in clear.

    Replace it with a werkzeug hash (``ui_password_hash``) and drop the
    plaintext key. The UI_PASSWORD env var is untouched — it stays the
    plaintext fallback until the password is first changed from the UI.
    """
    if not os.path.isfile(settings_path):
        return
    try:
        with open(settings_path) as f:
            stored = json.load(f)
    except Exception:
        return
    plain = stored.get("ui_password")
    if not plain:
        return
    from werkzeug.security import generate_password_hash
    hashed = generate_password_hash(plain)
    save_settings(settings_path, {"ui_password_hash": hashed, "ui_password": None})
    config["ui_password_hash"] = hashed
    config["ui_password"] = ""
    log.info("Migrated UI password in settings.json to a hash")


def build_config() -> dict:
    """Build the config table from environment variables (env = defaults)."""
    raw_ext = os.environ.get("AUDIO_EXTENSIONS", ",".join(AUDIO_EXTENSIONS))
    extensions = {e.strip().lower() for e in raw_ext.split(",") if e.strip()}

    return {
        "music_dir":                  os.environ.get("MUSIC_DIR", "/music"),
        "db_path":                    os.environ.get("DB_PATH", "/data/bpm_tagger.db"),
        "ntfy_url":                   os.environ.get("NTFY_URL", ""),
        "ntfy_topic":                 os.environ.get("NTFY_TOPIC", ""),
        "ntfy_batch_size":            int(os.environ.get("NTFY_BATCH_SIZE", "10")),
        "ntfy_min_interval":          int(os.environ.get("NTFY_MIN_INTERVAL", "300")),
        "ntfy_notify_review":         os.environ.get("NTFY_NOTIFY_REVIEW", "true").lower() == "true",
        "write_tags":                 os.environ.get("WRITE_TAGS", "true").lower() == "true",
        "preserve_mtime":             os.environ.get("PRESERVE_MTIME", "true").lower() == "true",
        "extensions":                 extensions,
        "bpm_min":                    float(os.environ.get("BPM_MIN", "60")),
        "bpm_max":                    float(os.environ.get("BPM_MAX", "200")),
        "octave_correction":          os.environ.get("OCTAVE_CORRECTION", "true").lower() == "true",
        "multi_segment":              os.environ.get("MULTI_SEGMENT", "true").lower() == "true",
        "multi_segment_count":        int(os.environ.get("MULTI_SEGMENT_COUNT", "3")),
        "segment_duration":           float(os.environ.get("SEGMENT_DURATION", "45")),
        "review_confidence_threshold":float(os.environ.get("REVIEW_CONFIDENCE_THRESHOLD", "0.4")),
        "review_disagree_threshold":  float(os.environ.get("REVIEW_DISAGREE_THRESHOLD", "15")),
        "use_deeprhythm":             os.environ.get("USE_DEEPRHYTHM", "false").lower() == "true"
                                      and os.environ.get("WITH_DEEPRHYTHM", "false").lower() == "true",
        "use_essentia":               os.environ.get("USE_ESSENTIA", "true").lower() == "true",
        # ── Loudness normalization ────────────────────────────────────────────
        # Measure integrated loudness (LUFS) alongside BPM. Existing ReplayGain
        # tags are reused when present, so the extra decode only happens for
        # untagged files.
        "measure_loudness":           os.environ.get("MEASURE_LOUDNESS", "true").lower() == "true",
        # Playback target. Loud tracks are attenuated to meet it; quiet ones are
        # left alone (the player can only turn down — see bpm/loudness.py).
        "loudness_target_lufs":       float(os.environ.get("LOUDNESS_TARGET_LUFS", "-14")),
        # Whether the player actually applies the levelling.
        "normalize_playback":         os.environ.get("NORMALIZE_PLAYBACK", "true").lower() == "true",
        "report_path":                os.environ.get("REPORT_PATH", "/data/review_report.csv"),
        "enable_ui":                  os.environ.get("ENABLE_UI", "false").lower() == "true",
        # Waveform peaks for the UI's player/track views: auto = only when the UI
        # is on (see waveforms_enabled). A second decode per track otherwise.
        "compute_waveforms":          _parse_waveform_mode(),
        # ── Anonymous install ping (opt-in, one-time; see install_ping.py) ────
        "install_ping_url":           os.environ.get("INSTALL_PING_URL", INSTALL_PING_URL_DEFAULT),
        # None = not yet asked (UI prompts on first run); True/False = user's answer.
        "install_ping_consent":       _parse_install_consent(),
        # The app version last successfully pinged (persisted to settings.json).
        # A ping fires when this differs from the running version — i.e. on the
        # first opt-in and once more after each update.
        "install_ping_version":       "",
        "playback_buffer":            float(os.environ.get("PLAYBACK_BUFFER", "3")),
        # ── Offline preloading (service-worker audio cache) ───────────────────
        # How many upcoming queue tracks the player fully downloads ahead of the
        # playhead (0 disables the automatic look-ahead), and the cache cap in
        # MB (least-recently-used tracks are evicted past it).
        "preload_ahead":              int(os.environ.get("PRELOAD_AHEAD", "5")),
        "preload_cache_mb":           int(os.environ.get("PRELOAD_CACHE_MB", "500")),
        # ── Run mode (tempo-locked playback) — normally edited from the UI ────
        "run_presets":                _parse_run_presets(os.environ.get(
            "RUN_PRESETS", "Warmup:120,Easy:155,Steady:165,Tempo:175")),
        "run_octave_fold":            os.environ.get("RUN_OCTAVE_FOLD", "true").lower() == "true",
        "run_queue_size":             int(os.environ.get("RUN_QUEUE_SIZE", "20")),
        # ── Rating-weighted picking (Run, Listen shuffle/radio, similar, Subsonic)
        # Six weights in order 1★,2★,3★,unrated,4★,5★ and a multiplier on "new"
        # (unrated + unplayed by the account) tracks; see web/weighting.py.
        **_pick_env_defaults(),
        # The single authority over a run queue: how far (%) playbackRate may move
        # from 1 to land a track on the target cadence. Enforced at selection (a
        # track that can't reach the target within it isn't queued) and again at
        # playback (the client clamps to the same bound).
        "run_stretch_limit_pct":      float(os.environ.get("RUN_STRETCH_LIMIT_PCT", "15")),
        # How many tracks a per-preset "Prepare offline" download grabs.
        "run_preload_tracks":         int(os.environ.get("RUN_PRELOAD_TRACKS", "10")),
        "fetch_artist_images":        os.environ.get("FETCH_ARTIST_IMAGES", "false").lower() == "true",
        # Save fetched/picked artist images as artist.jpg in the artist's own
        # folder (Navidrome convention) instead of only the app cache. Only
        # writes when the layout has a folder exclusive to the artist.
        "artist_images_to_library":   os.environ.get("ARTIST_IMAGES_TO_LIBRARY", "false").lower() == "true",
        # Lyrics: manual per-track fetch/edit in the UI is always available.
        "lyrics_mode":                os.environ.get("LYRICS_MODE", "embed"),  # embed | sidecar
        # Bulk jobs on a schedule: off | daily | weekly | monthly, optionally at a time in
        # TZ: "daily 03:00", "weekly mon 03:00", "monthly 1 03:00" (integrations/job_schedule.py).
        # fill_retry_days: a scheduled run looks again at misses this old (0 = never).
        # fill_notify: an ntfy summary after each scheduled run.
        "lyrics_fill_schedule":       os.environ.get("LYRICS_FILL_SCHEDULE", "off").strip().lower(),
        "isrc_fill_schedule":         os.environ.get("ISRC_FILL_SCHEDULE", "off").strip().lower(),
        "loudness_fill_schedule":     os.environ.get("LOUDNESS_FILL_SCHEDULE", "off").strip().lower(),
        "waveform_fill_schedule":     os.environ.get("WAVEFORM_FILL_SCHEDULE", "off").strip().lower(),
        "cover_fill_schedule":        os.environ.get("COVER_FILL_SCHEDULE", "off").strip().lower(),
        "fill_retry_days":            int(os.environ.get("FILL_RETRY_DAYS", "30")),
        "fill_notify":                os.environ.get("FILL_NOTIFY", "false").lower() == "true",
        "ui_port":                    int(os.environ.get("UI_PORT", "5000")),
        "ui_password":                os.environ.get("UI_PASSWORD", ""),
        # Read-only dashboard feed (GET /api/stats/summary): its own bearer token, env only.
        # Empty = the route answers 404. Never written to settings.json.
        "stats_api_token":            os.environ.get("STATS_API_TOKEN", "").strip(),
        # Set (in settings.json) the first time the password is changed from the
        # UI; once present it is authoritative and ui_password is ignored.
        "ui_password_hash":           "",
        # Optional username for the admin login. Empty (the default) keeps the
        # historical password-only login: sign in with a blank username. Set it
        # and the admin signs in with username + password — which is what
        # password managers expect. A blank username still works either way, so
        # setting this can never lock an admin out.
        "ui_username":               os.environ.get("UI_USERNAME", "").strip(),
        # Admin two-factor (TOTP). All UI-managed, persisted to settings.json:
        #   totp_enabled          — whether the admin login requires a code.
        #   totp_secret           — the base32 shared secret (a secret at rest,
        #                           same trust level as the password hash).
        #   totp_recovery_hashes  — werkzeug hashes of the unused one-time codes.
        # A lost authenticator is recoverable via a code or `MODE=disable_2fa`.
        "totp_enabled":               False,
        "totp_secret":                "",
        "totp_recovery_hashes":       [],
        "ui_secret_key":              os.environ.get("UI_SECRET_KEY", ""),
        # ── Player-only ("Run-only") access ──────────────────────────────────
        # A second password that logs into a restricted role able to reach ONLY
        # the Run page (tempo player). Empty = feature off, no second login.
        # Env sets the initial value; once changed from the UI the hash below is
        # authoritative (mirrors ui_password / ui_password_hash).
        "run_password":               os.environ.get("RUN_PASSWORD", ""),
        "run_password_hash":          "",
        # How long a player ("Run-only") login stays signed in, in days (sliding
        # — each use extends it). It's a low-privilege kiosk opened repeatedly
        # for runs, so it defaults far longer than the admin session.
        "run_session_days":           int(os.environ.get("RUN_SESSION_DAYS", "30")),
        # What the kiosk (player role) gets besides Run mode:
        #   off     — Run + About only (the original kiosk)
        #   on      — a Listen tab (regular playlist player) appears next to Run
        #   default — Listen is also the kiosk's landing page
        #   only    — pure jukebox: Listen replaces Run entirely
        # Admin/guest sessions always have the Listen page regardless.
        "player_listen_mode":         os.environ.get("PLAYER_LISTEN_MODE", "off"),
        # Number of reverse proxies in front of the UI (X-Forwarded-For depth).
        # Leave 0 when port 5000 is reached directly; set 1 behind nginx/traefik
        # so the login brute-force lockout keys on the real client IP.
        "ui_trusted_proxies":         int(os.environ.get("UI_TRUSTED_PROXIES", "0")),
        # Waitress worker threads; 0 = auto (12, or 24 while the Subsonic API is on).
        "ui_threads":                 int(os.environ.get("UI_THREADS", "0") or 0),
        # Force the session cookie's Secure flag on even when UI_PUBLIC_URL isn't
        # an https origin — for a TLS-terminating reverse proxy that forwards
        # plain http. Leave off for direct http/local use, or login breaks there.
        "ui_force_secure_cookie":     os.environ.get("UI_FORCE_SECURE_COOKIE", "false").lower() == "true",
        "ui_session_hours":           int(os.environ.get("UI_SESSION_HOURS", "24")),
        "ui_max_login_attempts":      int(os.environ.get("UI_MAX_LOGIN_ATTEMPTS", "5")),
        "ui_lockout_seconds":         int(os.environ.get("UI_LOCKOUT_SECONDS", "300")),
        # Per-account (per-username, and the shared admin/guest key) backstop for
        # a distributed attack — higher than the per-IP cap so it doesn't let a
        # few hostile requests lock the single admin out from every IP.
        "ui_account_max_login_attempts": int(os.environ.get("UI_ACCOUNT_MAX_LOGIN_ATTEMPTS", "15")),
        # Global (all-IPs, all-accounts) brute-force backstop: a high threshold
        # with a short cooldown so a broad distributed sweep is slowed without a
        # legit crowd tripping it or an attacker cheaply DoSing the login.
        "ui_global_max_login_attempts": int(os.environ.get("UI_GLOBAL_MAX_LOGIN_ATTEMPTS", "50")),
        "ui_global_lockout_seconds":  int(os.environ.get("UI_GLOBAL_LOCKOUT_SECONDS", "60")),
        "workers":                    int(os.environ.get("WORKERS", "1")),
        # auto | companion | standalone — see effective_server_mode().
        "server_mode":                os.environ.get("SERVER_MODE", "auto").strip().lower(),
        "navidrome_url":              os.environ.get("NAVIDROME_URL", ""),
        "navidrome_user":             os.environ.get("NAVIDROME_USER", ""),
        "navidrome_pass":             os.environ.get("NAVIDROME_PASS", ""),
        # Two-way star sync (docs/plans/navidrome-star-sync.md): gates the
        # "Sync stars now" button in Settings. Manual trigger only in v1.
        "navidrome_star_sync":        os.environ.get("NAVIDROME_STAR_SYNC", "false").lower() == "true",
        # Two-way ADMIN rating sync (docs/plans/ratings-weighted-picking.md §
        # "Navidrome rating sync", D15/D16), opt-in and off by default. While
        # on, star sync becomes push-only for songs (ratings own the star).
        "navidrome_sync_ratings":     os.environ.get("NAVIDROME_SYNC_RATINGS", "false").lower() == "true",
        # Scrobble plays from the built-in player to Navidrome (which forwards
        # to Last.fm/ListenBrainz when configured there).
        "navidrome_scrobble":         os.environ.get("NAVIDROME_SCROBBLE", "false").lower() == "true",
        # Direct ListenBrainz scrobbling, independent of Navidrome. The token is
        # a secret (masked in /api/settings, never logged). ``owners`` picks whose
        # plays are submitted: "admin" (default) or "all".
        "listenbrainz_enabled":       os.environ.get("LISTENBRAINZ_ENABLED", "false").lower() == "true",
        "listenbrainz_token":         os.environ.get("LISTENBRAINZ_TOKEN", ""),
        "listenbrainz_owners":        "all" if os.environ.get("LISTENBRAINZ_OWNERS", "admin").lower() == "all" else "admin",
        # Background scheduler (Phase 5): minutes between automatic sync passes for
        # playlists (Spotify+Navidrome), stars, and play counts. 0 = off (manual only).
        # Floored to 5 min when non-zero. Runs only in the long-lived watch modes.
        "sync_interval_minutes":      int(os.environ.get("SYNC_INTERVAL_MINUTES", "0")),

        # ── Optional Music Grabber link (request missing tracks) ──────────────
        # A separate Music Grabber instance (its own project) does the fetching;
        # BPM Tagger only sends requests to its /api/v1 with an API key that has
        # the 'request' scope. Inert until both URL and key are set.
        "music_grabber_url":          os.environ.get("MUSIC_GRABBER_URL", ""),
        "music_grabber_public_url":   os.environ.get("MUSIC_GRABBER_PUBLIC_URL", ""),
        "music_grabber_api_key":      os.environ.get("MUSIC_GRABBER_API_KEY", ""),
        "music_grabber_members_request": os.environ.get("MUSIC_GRABBER_MEMBERS_REQUEST", "true").lower() == "true",
        # ── Optional ecosystem link (docs/plans/ecosystem/ADR-002-identity.md) ──
        # One secret shared with companion apps behind the same gateway. Lets a
        # signed-in admin or member be recognised there without a second login
        # (this app mints short-lived signed tokens). Env only: never read from
        # or written to settings.json. Off unless set (at least 32 characters).
        "ecosystem_secret":           os.environ.get("ECOSYSTEM_SECRET", ""),
        # ── Optional Subsonic API (docs/plans/subsonic-api.md) ────────────────
        # Serves /rest/* to Subsonic clients. Needs ENABLE_UI; takes effect on
        # restart (the blueprint is registered at startup, or not at all).
        "subsonic_enabled":           os.environ.get("SUBSONIC_ENABLED", "false").lower() == "true",
        # Accept plaintext p= passwords from any address. Off: only over https
        # or from a private network (token auth and API keys always work).
        "subsonic_allow_plain_password": os.environ.get("SUBSONIC_ALLOW_PLAIN_PASSWORD", "false").lower() == "true",
        # Re-encode on the fly (ffmpeg) when a client asks for a format/bitrate.
        # Off: files always stream as-is. Costs CPU per play; capped concurrency.
        "subsonic_transcode":         os.environ.get("SUBSONIC_TRANSCODE", "false").lower() == "true",
        # When an app asks for lyrics a file doesn't have, look them up on LRCLIB
        # and save them (LYRICS_MODE: embedded or .lrc sidecar). Writes files.
        "subsonic_fetch_lyrics":      os.environ.get("SUBSONIC_FETCH_LYRICS", "false").lower() == "true",
        # getArtistInfo2: biography (MusicBrainz/Wikipedia) + similar artists
        # (Deezer) for app artist pages. Network lookups, cached 24 h.
        "subsonic_artist_info":       os.environ.get("SUBSONIC_ARTIST_INFO", "true").lower() == "true",
        # Expose each Run preset as a read-only "Run · <name>" playlist.
        "subsonic_run_playlists":     os.environ.get("SUBSONIC_RUN_PLAYLISTS", "true").lower() == "true",
        # Let the admin's Subsonic credential create, change and delete accounts
        # (createUser / updateUser / deleteUser). Off: a leaked admin key can't.
        "subsonic_user_management":   os.environ.get("SUBSONIC_USER_MANAGEMENT", "false").lower() == "true",
        # OpenSubsonic extension bpmTaggerRun: Run mode (queues on a cadence,
        # run journal, dislikes) for apps such as BPM Run.
        "subsonic_run_api":           os.environ.get("SUBSONIC_RUN_API", "true").lower() == "true",
        "index_tags":                 os.environ.get("INDEX_TAGS", "true").lower() == "true",
        # Chromaprint fingerprints link copies of one song (step 4); needs fpcalc.
        "fingerprint_enabled":        os.environ.get("FINGERPRINT_ENABLED", "true").lower() == "true",
        "ui_public_url":              os.environ.get("UI_PUBLIC_URL", ""),
        "path_template":              os.environ.get(
            "PATH_TEMPLATE", "{AlbumArtist}/{Album}/{TrackNo:02d} - {Title}.{ext}"),
        # ── Optional MCP server (POST /api/mcp) ───────────────────────────────
        # Lets an AI assistant (Claude Code, Claude Desktop…) read and edit the
        # library through an API key with the mcp / mcp:write scope. Off by
        # default; the UI toggle takes effect without a restart.
        "mcp_enabled":                os.environ.get("MCP_ENABLED", "false").lower() == "true",
        # Step 10: the largest file POST /api/v1/ingest accepts.
        "ingest_max_mb":              int(os.environ.get("INGEST_MAX_MB", "300") or 300),
    }
