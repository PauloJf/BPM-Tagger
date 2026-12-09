"""PeriodicSync — one background scheduler for the otherwise manual-only syncs
(Phase 5, docs/plans/phase5-player-users.md §6).

Owned by ``main.py``. A single interval thread runs whichever jobs are enabled each
tick:

  * **playlists** — enabled Navidrome playlists (needs creds); **Local never syncs**,
    and Spotify playlists left over from the old grabber are static. A failure on one
    playlist doesn't abort the tick.
  * **ratings** — when ``navidrome_sync_ratings`` is on (opt-in, admin only —
    docs/plans/ratings-weighted-picking.md § "Navidrome rating sync"). Runs
    BEFORE stars each tick so a pulled rating's star projection is already in
    place when the (then push-only) star sync runs.
  * **stars** — when ``navidrome_star_sync`` is on.
  * **play counts** — when Navidrome is configured.
  * **Music Grabber requests** — when the link is set up: refresh the ones in
    flight and add finished songs to their requesters' libraries.

``sync_interval_minutes = 0`` disables it (the thread is never started). Manual Sync
buttons are unaffected. This unifies the STATUS.md "periodic star/play-count sync"
follow-up with playlist sync so there is one loop, not three.
"""

import logging
import threading

from ..activity import track as track_activity

log = logging.getLogger(__name__)

MIN_INTERVAL_MINUTES = 5   # floor — nothing here needs to run more often


class PeriodicSync(threading.Thread):
    def __init__(self, config, db):
        super().__init__(daemon=True, name="PeriodicSync")
        self.config = config
        self.db = db
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def run(self):
        minutes = int(self.config.get("sync_interval_minutes", 0) or 0)
        if minutes <= 0:
            return
        interval = max(MIN_INTERVAL_MINUTES, minutes) * 60
        log.info("PeriodicSync started (every %d min)", interval // 60)
        # First tick after one interval, so the app settles before the periodic pass.
        while not self._stop.wait(interval):
            try:
                self._tick()
            except Exception as exc:  # never let the loop die
                log.exception("PeriodicSync tick failed: %s", exc)

    def _tick(self):
        from .navidrome_accounts import linked_owners
        with track_activity("sync", "Syncing with Navidrome"):
            self._sync_playlists()
            # Step 8 (D4): each linked account syncs with its own Navidrome user,
            # one at a time; a failing link never blocks the others.
            for owner in linked_owners(self.db, self.config):
                if self._stop.is_set():
                    return
                self._sync_account(owner)
        self._settle_grabber()

    def _settle_grabber(self):
        """Step 9: finished Music Grabber requests join their requesters'
        libraries even when nobody has the page open."""
        from . import music_grabber as mg
        if not mg.configured(self.config):
            return
        try:
            mg.refresh_active(self.db, self.config)
        except Exception as exc:
            log.warning("Music Grabber refresh failed: %s", exc)

    def _sync_account(self, owner: str):
        errors = []
        for job in (self._sync_ratings, self._sync_stars, self._pull_play_counts):
            err = job(owner)
            if err:
                errors.append(err)
        if owner != "admin":
            from .navidrome_accounts import scrub
            self.db.note_link_result(owner, "navidrome", scrub("; ".join(errors)) or None)

    def _sync_playlists(self):
        from .navidrome_playlists import navidrome_configured, sync_navidrome_playlist
        for pl in self.db.get_enabled_playlists():
            if self._stop.is_set():
                return
            if pl.get("source") != "navidrome":
                continue
            try:
                if navidrome_configured(self.config):
                    sync_navidrome_playlist(self.db, self.config, pl["id"])
            except Exception as exc:
                log.warning("PeriodicSync: playlist '%s' sync failed: %s", pl.get("name"), exc)

    def _run(self, name: str, fn, owner: str):
        from .navidrome_accounts import creds
        if creds(self.db, self.config, owner) is None:
            return None
        try:
            res = fn(self.db, self.config, owner)
        except Exception as exc:
            log.warning("PeriodicSync: %s for %s failed: %s", name, owner, exc)
            return f"{name}: {exc}"
        if isinstance(res, dict) and not res.get("ok", True):
            return f"{name}: {res.get('error')}"
        return None

    def _sync_ratings(self, owner: str = "admin"):
        if not self.config.get("navidrome_sync_ratings"):
            return None
        from .rating_sync import sync_ratings
        return self._run("ratings", sync_ratings, owner)

    def _sync_stars(self, owner: str = "admin"):
        if not self.config.get("navidrome_star_sync"):
            return None
        from .star_sync import sync_stars
        return self._run("stars", sync_stars, owner)

    def _pull_play_counts(self, owner: str = "admin"):
        from .play_sync import pull_play_counts
        return self._run("play counts", pull_play_counts, owner)
