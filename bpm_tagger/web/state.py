"""Application state container.

Replaces the ~14 module-level globals that the monolithic web_ui carried. A
single AppState instance lives on ``app.extensions["state"]`` and is reached
through the ``state()`` accessor. This is the only behavioural-risk change of
the M0 refactor, so it is kept faithful to the original semantics.
"""

import math
import os
from dataclasses import dataclass, field
from threading import Lock

from flask import abort, current_app, g, has_request_context, session


@dataclass
class AppState:
    db: object = None
    music_dir: str = ""
    write_tags: bool = True
    preserve_mtime: bool = True
    conf_threshold: float = 0.4
    progress: object = None
    bpm_min: float = 60.0
    bpm_max: float = 200.0
    tagger: object = None
    config: dict = field(default_factory=dict)
    settings_path: str = ""
    restarting: bool = False

    # Waveform peak cache: path -> {peaks, duration}; insertion-ordered for eviction.
    waveform_cache: dict = field(default_factory=dict)
    waveform_cache_max: int = 500            # evict oldest 10% when exceeded
    waveform_cache_lock: Lock = field(default_factory=Lock)  # guards cache reads/eviction
    waveform_inflight: dict = field(default_factory=dict)  # path -> Event; dedupe compute
    waveform_inflight_lock: Lock = field(default_factory=Lock)

    # Brute-force login protection. Three independent layers, all guarded by
    # login_lock and evaluated per attempt (see login_locked):
    #   * per-IP     — the original layer; stops one host hammering the login.
    #   * per-account— stops a *distributed* attack on one identity (many IPs,
    #     one username/password), which the per-IP layer alone can't see. The
    #     "account" is the target the attempt names: a player username, or the
    #     shared "__shared__" key for a blank-username attempt (admin + guest).
    #   * global     — a coarse backstop against a broad sweep (many IPs, many
    #     accounts). Deliberately a HIGH threshold + a SHORT cooldown, so a
    #     legit crowd never trips it and an attacker can't cheaply DoS logins.
    # The keys come from whoever is knocking (an address, a typed username), so
    # these are plain dicts: looking one up never stores it, and
    # _prune_login_state drops what has expired.
    login_attempts: dict = field(default_factory=dict)
    login_lockout_until: dict = field(default_factory=dict)
    account_attempts: dict = field(default_factory=dict)
    account_lockout_until: dict = field(default_factory=dict)
    global_attempts: list = field(default_factory=list)
    global_lockout_until: float = 0.0
    login_lock: Lock = field(default_factory=Lock)
    # The newest admin 2FA time step already used to sign in (guarded by
    # login_lock): a code seen over a shoulder or in a log can't be used again.
    totp_last_step: int = 0
    # Sign-ins ended with Sign out -> when their cookie would have expired anyway.
    # Kept in the database too, so a restart doesn't bring them back.
    signed_out: dict = field(default_factory=dict)
    max_login_attempts: int = 5
    lockout_seconds: int = 300
    attempt_window: int = 60
    # Per-account uses a HIGHER threshold than per-IP on purpose. Its job is to
    # catch a *distributed* guessing attack (still far too few tries to crack a
    # decent password), not to hair-trigger on the shared admin/guest key — where
    # a low cap would let 5 fumbles (or 5 hostile requests) lock the single admin
    # out from every IP. Per-IP stays tight for the single-host case.
    account_max_login_attempts: int = 15
    global_max_login_attempts: int = 50
    global_lockout_seconds: int = 60

    def login_locked(self, ip: str, account: str, now: float) -> bool:
        """Whether this attempt should be refused (429) before checking the
        password. Call inside ``login_lock``. Checks the three active lockouts,
        then prunes each window and trips a fresh lockout if a threshold is
        already met by prior failures (mirrors the original per-IP semantics:
        the lockout trips on the attempt *after* the limit is reached)."""
        if now < self.global_lockout_until:
            return True
        layers = ((self.login_attempts, self.login_lockout_until, ip, self.max_login_attempts),
                  (self.account_attempts, self.account_lockout_until, account,
                   self.account_max_login_attempts))
        if any(now < until.get(key, 0.0) for _attempts, until, key, _limit in layers):
            return True
        for attempts, until, key, limit in layers:
            if len(self._recent(attempts.get(key, ()), now)) >= limit:
                until[key] = now + self.lockout_seconds
                attempts.pop(key, None)
                return True
        self.global_attempts = self._recent(self.global_attempts, now)
        if len(self.global_attempts) >= self.global_max_login_attempts:
            self.global_lockout_until = now + self.global_lockout_seconds
            self.global_attempts = []
            return True
        return False

    def login_retry_after(self, ip: str, account: str, now: float) -> int:
        """Whole seconds until ``login_locked`` stops refusing this attempt."""
        until = max(self.global_lockout_until, self.login_lockout_until.get(ip, 0.0),
                    self.account_lockout_until.get(account, 0.0))
        return max(1, math.ceil(until - now))

    def _recent(self, times, now: float) -> list:
        return [t for t in times if now - t < self.attempt_window]

    def _prune_login_state(self, now: float) -> None:
        """Forget expired attempts and lockouts. The global cap bounds how many
        can be live at once, so this keeps the maps small for good."""
        for attempts in (self.login_attempts, self.account_attempts):
            for key in [k for k, times in attempts.items() if not self._recent(times, now)]:
                del attempts[key]
        for until in (self.login_lockout_until, self.account_lockout_until):
            for key in [k for k, t in until.items() if t <= now]:
                del until[key]

    def login_succeeded(self, ip: str, account: str) -> None:
        """Clear the per-IP and per-account counters on a successful login. The
        global counter is left to age out of its window — one success amid a
        broad attack shouldn't erase the signal from every other host."""
        self.login_attempts.pop(ip, None)
        self.login_lockout_until.pop(ip, None)
        self.account_attempts.pop(account, None)
        self.account_lockout_until.pop(account, None)

    def login_failed(self, ip: str, account: str, now: float) -> None:
        """Record a failed attempt against all three layers. Call inside login_lock."""
        self._prune_login_state(now)
        for attempts, key in ((self.login_attempts, ip), (self.account_attempts, account)):
            attempts[key] = [*self._recent(attempts.get(key, ()), now), now]
        self.global_attempts.append(now)

    def clear_login_lockouts(self) -> None:
        """Drop all recorded attempts and active lockouts across every layer. For
        the admin "reset lockouts" action — clears transient state (e.g. a locked-
        out household member) WITHOUT changing any threshold, so it can't weaken
        the policy."""
        with self.login_lock:
            self.login_attempts.clear()
            self.login_lockout_until.clear()
            self.account_attempts.clear()
            self.account_lockout_until.clear()
            self.global_attempts.clear()
            self.global_lockout_until = 0.0

    def cache_waveform(self, path: str, result: dict) -> None:
        # Served by up to 12 Waitress threads: the insert + eviction-scan must be
        # atomic, or a concurrent write raises "dictionary changed size during
        # iteration" (and readers can observe torn state).
        with self.waveform_cache_lock:
            self.waveform_cache[path] = result
            if len(self.waveform_cache) > self.waveform_cache_max:
                evict = list(self.waveform_cache.keys())[:self.waveform_cache_max // 10]
                for k in evict:
                    self.waveform_cache.pop(k, None)

    def get_waveform(self, path: str):
        """Thread-safe cache read (avoids a check-then-get race with eviction)."""
        with self.waveform_cache_lock:
            return self.waveform_cache.get(path)


def state() -> AppState:
    """Return the AppState bound to the current Flask app."""
    return current_app.extensions["state"]


def request_scope():
    """This session's ``LibraryScope`` (None = the whole pool), once per request.
    Step 5 of docs/plans/users-and-libraries.md."""
    if not has_request_context():
        return None
    if "library_scope" not in g:
        from .auth import session_owner
        g.library_scope = state().db.library_scope(session_owner())
    return g.library_scope


def playlist_scope():
    """The scope a playlist's entries are filtered by: the session's library,
    except for the admin, who curates every playlist and plays what it shows
    whatever their own library holds."""
    if has_request_context() and session.get("role") == "admin":
        return None
    return request_scope()


def _assert_in_pool(file_path: str) -> str:
    """The real path, if it sits under an enabled music folder; else 403.
    (Step 3 of docs/plans/users-and-libraries.md: every enabled folder is part
    of the pool, not only MUSIC_DIR.)

    Step 5: a player (kiosk) account may only open tracks in its own library.
    Members browse the whole pool, so the folder check is all they get; files
    that aren't tracks (cover images) only need the folder check."""
    db = state().db
    real = os.path.realpath(file_path)
    if db.folder_of_path(real) is None:
        abort(403)
    if has_request_context() and session.get("role") == "player":
        scope = request_scope()
        if scope is not None:
            path = file_path if db.get_track(file_path) else real
            if db.get_track(path) and not db.track_visible(scope, path):
                abort(403)
    return real


# The old name, kept: the checks are the same everywhere a path comes in.
_assert_in_music_dir = _assert_in_pool
