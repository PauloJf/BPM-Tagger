"""Entry point — builds config, applies overrides, and dispatches on MODE."""

import logging
import os
import sys
import threading
import time

from .bpm.pipeline import ScanProgress
from .bpm.tags import write_bpm_tag
from .config import build_config, effective_server_mode, load_settings_override, settings_file_path
from .scan.scanner import BPMTagger

log = logging.getLogger(__name__)


def _start_periodic_sync(config, tagger):
    """Launch the background sync scheduler (playlists + stars + play counts) in the
    long-lived watch modes. No-op when sync_interval_minutes <= 0."""
    if int(config.get("sync_interval_minutes", 0) or 0) <= 0:
        return
    from .integrations.periodic_sync import PeriodicSync
    PeriodicSync(config, tagger.db).start()


def _start_job_schedules(config, tagger):
    """Launch the bulk-job schedules (lyrics, ISRCs, loudness, waveforms), if any is
    set. Called once the first scan is done, so new tracks are indexed before a job looks."""
    if all(str(v or "off").strip().lower() == "off"
           for k, v in config.items() if k.endswith("_fill_schedule")):
        return
    from .integrations.job_schedule import ensure_started
    ensure_started(tagger.db, config)


def main():
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(level=getattr(logging, level, logging.INFO),
                        format="%(asctime)s %(levelname)-8s %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S")

    config = build_config()
    config = load_settings_override(config)

    # One-time anonymous install ping (opt-in; no-op unless the user consented,
    # e.g. via INSTALL_PING=true for headless installs). See install_ping.py.
    # Lazy: the ping needs `requests`, which a core-only install may not have.
    try:
        from .install_ping import maybe_send_install_ping
    except ImportError as exc:
        log.debug("Install ping unavailable (%s) — skipping", exc)
    else:
        maybe_send_install_ping(config, settings_file_path(config["db_path"]))

    if (os.environ.get("USE_DEEPRHYTHM", "false").lower() == "true"
            and os.environ.get("WITH_DEEPRHYTHM", "false").lower() != "true"):
        log.warning(
            "USE_DEEPRHYTHM=true has no effect: this is the slim image built without "
            "PyTorch. Use the ':full' image tag to enable the DeepRhythm detector."
        )

    mode = os.environ.get("MODE", "watch").lower()
    # settings file may override mode
    mode = config.get("mode", mode)

    log.info("BPM Tagger starting — mode=%s, music_dir=%s", mode, config["music_dir"])

    progress = ScanProgress()
    tagger = BPMTagger(config, progress)

    if os.environ.get("RUN_PASSWORD"):
        log.warning("RUN_PASSWORD (the shared guest login) is deprecated and will be removed in a "
                    "future release. In Settings → People & security, convert it to a named player "
                    "(same password, whole library), then remove RUN_PASSWORD from your environment.")
    if os.environ.get("GRABBER_ENABLED", "false").lower() == "true":
        log.warning("GRABBER_ENABLED=true has no effect: the music grabber now lives in its "
                    "own project (Music Grabber). See the README for how to move over.")

    if config.get("subsonic_enabled") and not config["enable_ui"]:
        log.warning("SUBSONIC_ENABLED=true has no effect: the Subsonic API rides the web "
                    "server, so it also needs ENABLE_UI=true.")

    server_mode = effective_server_mode(config)
    log.info("Server mode: %s%s", server_mode,
             "" if server_mode == "companion" else " (Navidrome not used)")
    if server_mode == "standalone" and config["enable_ui"] and not config.get("subsonic_enabled"):
        log.info("Standalone mode with the Subsonic API off: only the web UI can play music. "
                 "Enable it (Settings → Integrations, or SUBSONIC_ENABLED=true) for Subsonic apps.")

    if config["enable_ui"]:
        from .web.app import start as web_start
        threading.Thread(target=web_start, args=(config, progress, tagger), daemon=True).start()

    if os.environ.get("REFRESH_HASHES", "false").lower() == "true":
        log.info("REFRESH_HASHES: updating stored hashes for all done/locked tracks…")
        updated, missing = tagger.db.refresh_hashes()
        log.info("REFRESH_HASHES: %d updated, %d files not found on disk", updated, missing)

    if mode == "scan_all":
        tagger.scan_directory(force=True)

    elif mode == "scan_unscanned":
        tagger.scan_directory(force=False)

    elif mode == "watch":
        tagger.scan_directory(force=False)
        _start_periodic_sync(config, tagger)
        _start_job_schedules(config, tagger)
        tagger.watch()

    elif mode == "watch_all":
        tagger.scan_directory(force=True)
        _start_periodic_sync(config, tagger)
        _start_job_schedules(config, tagger)
        tagger.watch()

    elif mode == "report":
        result = tagger.report()
        log.info("Report complete — %d suspicious tracks → %s",
                 result["suspicious"], result["report_path"])

    elif mode == "lock":
        file_path = os.environ.get("LOCK_FILE", "").strip()
        if not file_path:
            log.error("LOCK_FILE env var is required for MODE=lock")
            sys.exit(1)
        lock_bpm_raw = os.environ.get("LOCK_BPM", "").strip()
        lock_bpm = float(lock_bpm_raw) if lock_bpm_raw else None
        tagger.db.lock_track(file_path, lock_bpm)
        if lock_bpm is not None and config["write_tags"]:
            write_bpm_tag(file_path, lock_bpm, config.get("preserve_mtime", True))
        bpm_msg = f" at {lock_bpm:.1f} BPM" if lock_bpm is not None else " (keeping existing BPM)"
        log.info("Locked %s%s", file_path, bpm_msg)

    elif mode == "unlock":
        file_path = os.environ.get("UNLOCK_FILE", "").strip()
        if not file_path:
            log.error("UNLOCK_FILE env var is required for MODE=unlock")
            sys.exit(1)
        tagger.db.unlock_track(file_path)
        log.info("Unlocked %s — will be re-analyzed on next scan", file_path)

    elif mode == "scan_review":
        tagger.scan_review()

    elif mode == "disable_2fa":
        # Escape hatch: a lost authenticator + lost recovery codes would otherwise
        # lock the admin out. Clears the TOTP state in settings.json so the next
        # admin login is password-only again.
        from .config import save_settings
        save_settings(settings_file_path(config["db_path"]),
                      {"totp_enabled": False, "totp_secret": None,
                       "totp_recovery_hashes": None})
        log.info("Admin two-factor (TOTP) disabled — next admin login is password-only.")

    else:
        log.error("Unknown MODE '%s'. Use: scan_all, scan_unscanned, scan_review, watch, watch_all, report, lock, unlock, disable_2fa", mode)
        sys.exit(1)

    # For non-blocking modes, keep the process alive so the UI thread stays up.
    if config["enable_ui"] and mode not in ("watch", "watch_all"):
        log.info("Work complete. UI still available — press Ctrl+C to stop.")
        _start_job_schedules(config, tagger)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            log.info("Shutting down.")
