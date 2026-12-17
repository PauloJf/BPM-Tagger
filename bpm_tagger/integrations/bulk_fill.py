"""The bulk jobs that fill gaps in the library from the internet: missing lyrics
(LRCLIB) and missing ISRCs (Deezer + MusicBrainz).

Each is one background thread at a time, started from Settings, by an API key
(``/api/v1/jobs``) or by a schedule (``job_schedule.py``). No Flask here, so a
headless install can run them too.

A lookup that *failed* (timeout, server error, rate limit) is never recorded as
a miss: the track stays on the work list. After ``MAX_FAILURES`` tracks in a row
with no source answering, the run stops instead of walking the whole library
against a dead service.
"""

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from ..bpm.lyrics import is_synced, read_lyrics, write_lyrics
from ..bpm.tags import get_file_hash
from ..tagging import write_track_tags
from ..text import normalize_artist, normalize_title
from . import isrc as isrc_lookup
from . import lrclib

log = logging.getLogger(__name__)

MAX_FAILURES = 10
LYRICS_PAUSE_S = 0.25      # be polite to LRCLIB
ISRC_PAUSE_S = 0.2

_COUNTS = ("total", "done", "filled", "not_found", "ambiguous", "failed")


class FillJob:
    """One bulk job: its thread, its live counters, its cancel switch."""

    def __init__(self, name: str, label: str, activity: str, worker: Callable):
        self.name, self.label, self.activity = name, label, activity
        self._worker = worker
        self._lock = threading.Lock()
        self._cancel = False
        self._state = {"running": False, **dict.fromkeys(_COUNTS, 0)}

    # ── for callers ──────────────────────────────────────────────────────────

    def start(self, db, config: dict, started_by: str = "manual", retry_not_found: bool = False,
              retry_before: Optional[str] = None) -> bool:
        """Start in the background. False when it is already running."""
        with self._lock:
            if self._state["running"]:
                return False
            self._cancel = False
            self._state.update(running=True, **dict.fromkeys(_COUNTS, 0))
        threading.Thread(target=self._run, args=(db, config, started_by, retry_not_found, retry_before),
                         name=self.name, daemon=True).start()
        return True

    def cancel(self) -> None:
        with self._lock:
            self._cancel = True

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._state)

    @property
    def running(self) -> bool:
        with self._lock:
            return self._state["running"]

    # ── for the worker ───────────────────────────────────────────────────────

    @property
    def cancelled(self) -> bool:
        with self._lock:
            return self._cancel

    def set_total(self, n: int) -> None:
        with self._lock:
            self._state["total"] = n

    def count(self, outcome: str) -> None:
        """One track finished with ``outcome`` (filled / not_found / ambiguous / failed)."""
        with self._lock:
            self._state[outcome] += 1
            self._state["done"] += 1

    def _run(self, db, config, started_by, retry_not_found, retry_before) -> None:
        status = "error"
        try:
            db.job_started(self.name, started_by)
            status = self._worker(self, db, config, retry_not_found, retry_before)
        except Exception as exc:
            log.error("%s failed: %s", self.label, exc)
        result = {k: v for k, v in self.snapshot().items() if k in _COUNTS}
        try:
            db.job_finished(self.name, status, result)
        except Exception as exc:
            log.error("%s: could not record the run: %s", self.label, exc)
        finally:
            with self._lock:
                self._state["running"] = False
        log.info("%s (%s): %s, %s", self.label, started_by, status,
                 ", ".join(f"{v} {k}" for k, v in result.items()))
        if started_by == "schedule":
            _notify(config, self.label, status, result)


def _walk(job: FillJob, tracks: list[dict], one: Callable[[dict], tuple[str, bool]], pause: float) -> str:
    """Run ``one(track)`` -> (outcome, did every source fail) over the list.
    Returns how the run ended."""
    job.set_total(len(tracks))
    failures = 0
    for t in tracks:
        if job.cancelled:
            return "cancelled"
        try:
            outcome, unreachable = one(t)
        except Exception as exc:
            log.warning("%s: %s: %s", job.label, t["file_path"], exc)
            outcome, unreachable = "failed", False
        job.count(outcome)
        failures = failures + 1 if unreachable else 0
        if failures >= MAX_FAILURES:
            log.warning("%s: stopped after %d lookups in a row failed; the rest stay for the next run",
                        job.label, failures)
            return "stopped"
        time.sleep(pause)
    return "done"


def _notify(config: dict, label: str, status: str, result: dict) -> None:
    """The optional ntfy summary of a scheduled run; quiet when it had nothing to do."""
    if not (config.get("fill_notify") and config.get("ntfy_url") and config.get("ntfy_topic")):
        return
    if status == "done" and not result["total"]:
        return
    from ..notify.ntfy import NotificationManager
    parts = [f"{result['filled']} filled", f"{result['not_found']} not found"]
    if result["ambiguous"]:
        parts.append(f"{result['ambiguous']} to review")
    if result["failed"]:
        parts.append(f"{result['failed']} failed")
    how = {"done": "", "cancelled": " (cancelled)", "stopped": " (stopped: service not answering)"}
    NotificationManager(config["ntfy_url"], config["ntfy_topic"]).send_message(
        f"BPM Tagger: {label}{how.get(status, ' (failed)')}",
        f"{', '.join(parts)} ({result['done']} of {result['total']} checked)")


# ── Lyrics ───────────────────────────────────────────────────────────────────

def apply_lyrics(db, config: dict, path: str, result: dict) -> dict:
    """Write an LRCLIB result onto a track and record its state."""
    if result.get("instrumental"):
        db.set_lyrics_state(path, "instrumental", False)
        return {"ok": True, "status": "instrumental", "lyrics": "", "synced": False}
    text = result.get("synced") or result.get("plain") or ""
    if not write_lyrics(path, text, mode=config.get("lyrics_mode", "embed"),
                        preserve_mtime=config.get("preserve_mtime", True)):
        return {"ok": False, "error": "lyrics write failed"}
    db.refresh_track_hash(path, get_file_hash(path))
    db.set_lyrics_state(path, "fetched", is_synced(text))
    return {"ok": True, "status": "fetched", "lyrics": text, "synced": is_synced(text)}


def _fill_lyrics(job: FillJob, db, config: dict, retry_not_found: bool, retry_before: Optional[str]) -> str:
    def one(t):
        path = t["file_path"]
        found = read_lyrics(path)
        if found:       # already on disk (tag or sidecar): just index it
            db.set_lyrics_state(path, "embedded", is_synced(found[0]))
            return "filled", False
        try:
            result = lrclib.fetch_lyrics(t.get("artist") or "", t.get("title") or "",
                                         t.get("album") or "", t.get("duration_ms"))
        except lrclib.LookupFailed:
            return "failed", True
        if not result:
            db.set_lyrics_state(path, "not_found", False)
            return "not_found", False
        return ("filled" if apply_lyrics(db, config, path, result).get("ok") else "failed"), False

    tracks = db.get_tracks_missing_lyrics(limit=None, retry_not_found=retry_not_found, retry_before=retry_before)
    return _walk(job, tracks, one, LYRICS_PAUSE_S)


# ── ISRCs ────────────────────────────────────────────────────────────────────

def write_isrc(db, config: dict, file_path: str, isrc: str) -> bool:
    """Write an ISRC onto a track, preserving its other metadata, and refresh the
    DB hash so the watcher won't re-analyze the file. False if unknown."""
    track = db.get_track(file_path)
    if not track:
        return False
    tags = {k: track.get(k) for k in ("title", "artist", "album", "album_artist",
                                      "track_no", "disc_no", "year")}
    tags["isrc"] = (isrc or "").strip() or None
    tags["norm_title"] = normalize_title(tags["title"])
    tags["norm_artist"] = normalize_artist(tags["artist"])
    write_track_tags(file_path, tags, config.get("preserve_mtime", True))
    db.update_track_metadata(file_path, file_path, tags, get_file_hash(file_path))
    return True


def _fill_isrcs(job: FillJob, db, config: dict, retry_not_found: bool, retry_before: Optional[str]) -> str:
    """Write a confident (duration-matched, single) match; keep the candidates of
    an unclear one for the admin to choose from."""
    def one(t):
        path = t["file_path"]
        errors: list[str] = []
        candidates = isrc_lookup.gather_candidates(t["artist"], t["title"], errors)
        isrc = isrc_lookup.pick_confident(candidates, t.get("duration_ms"))
        if isrc:
            return ("filled" if write_isrc(db, config, path, isrc) else "failed"), False
        if errors:      # a source didn't answer, so this isn't a real miss
            return "failed", len(errors) >= isrc_lookup.SOURCES
        db.note_isrc_lookup(path, candidates)
        return ("ambiguous" if candidates else "not_found"), False

    tracks = db.get_tracks_missing_isrc(retry_not_found=retry_not_found, retry_before=retry_before)
    return _walk(job, tracks, one, ISRC_PAUSE_S)


LYRICS = FillJob("lyrics-fill", "Fetch missing lyrics", "Fetching lyrics", _fill_lyrics)
ISRCS = FillJob("isrc-fill", "Fill missing ISRCs", "Looking up ISRCs", _fill_isrcs)
JOBS: dict[str, FillJob] = {j.name: j for j in (LYRICS, ISRCS)}


def retry_cutoff(config: dict) -> Optional[str]:
    """Misses last checked before this are due again on a scheduled run
    (``fill_retry_days``; 0 = never)."""
    days = int(config.get("fill_retry_days", 0) or 0)
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat() if days > 0 else None
