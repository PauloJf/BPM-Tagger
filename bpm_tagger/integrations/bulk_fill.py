"""The bulk jobs that fill gaps in the library: missing lyrics (LRCLIB), missing
ISRCs (Deezer + MusicBrainz) and missing covers (Deezer) from the internet,
missing loudness values and waveforms by decoding the files here.

Each is one background thread at a time, started from Settings, by an API key
(``/api/v1/jobs``), by a schedule (``job_schedule.py``) or on the tracks picked
on the Library page (``paths``: only those, and earlier misses among them are
looked at again). No Flask here, so a headless install can run them too.

A lookup that *failed* (timeout, server error, rate limit) is never recorded as
a miss: the track stays on the work list. After ``MAX_FAILURES`` tracks in a row
with no source answering, the run stops instead of walking the whole library
against a dead service.
"""

import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from ..bpm.loudness import analyze_loudness
from ..bpm.lyrics import is_synced, read_lyrics, write_lyrics
from ..bpm.tags import COVER_EMBEDDED, folder_cover_path, get_file_hash, has_embedded_cover
from ..bpm.waveform import compute_waveform_peaks
from ..tagging import embed_cover, fetch_cover, resize_cover, write_track_tags
from ..text import normalize_artist, normalize_title
from . import cover_search
from . import isrc as isrc_lookup
from . import lrclib

log = logging.getLogger(__name__)

MAX_FAILURES = 10
LYRICS_PAUSE_S = 0.25      # be polite to LRCLIB
ISRC_PAUSE_S = 0.2
COVER_PAUSE_S = 0.2
# A media server should rescan after a run on picked tracks with these.
WRITES_FILES = ("lyrics-fill", "isrc-fill", "cover-fill")

# What a lookup job counts, and how a summary says it. The first two are always
# said; the others only when there are some.
LOOKUP_OUTCOMES = (("filled", "filled"), ("not_found", "not found"),
                   ("ambiguous", "to review"), ("failed", "failed"))


class FillJob:
    """One bulk job: its thread, its live counters, its cancel switch.

    ``outcomes`` lists what one track can end as, with the words a summary uses."""

    def __init__(self, name: str, label: str, activity: str, worker: Callable,
                 outcomes: tuple = LOOKUP_OUTCOMES):
        self.name, self.label, self.activity = name, label, activity
        self.outcomes = outcomes
        self._counts = ("total", "done", *(k for k, _ in outcomes))
        self._worker = worker
        self._lock = threading.Lock()
        self._cancel = False
        self._only: Optional[frozenset] = None      # a run on picked tracks
        self.paths: list[str] = []                  # …in the order they were picked
        self.params: dict = {}                      # what an edit task applies
        self._state = {"running": False, "selection": False, **dict.fromkeys(self._counts, 0)}

    # ── for callers ──────────────────────────────────────────────────────────

    def start(self, db, config: dict, started_by: str = "manual", retry_not_found: bool = False,
              retry_before: Optional[str] = None, paths: Optional[list[str]] = None,
              params: Optional[dict] = None) -> bool:
        """Start in the background. False when it is already running.

        With ``paths``, only those tracks (the ones among them still missing what
        the job fills), earlier misses included. Such a run is not the job's
        "last run": the schedule and Settings don't count it."""
        with self._lock:
            if self._state["running"]:
                return False
            self._cancel = False
            self._only = frozenset(paths) if paths is not None else None
            self.paths, self.params = list(paths or []), dict(params or {})
            if paths is not None:
                started_by, retry_not_found = "selection", True
            self._state.update(running=True, selection=paths is not None,
                               **dict.fromkeys(self._counts, 0))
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

    def only(self, tracks: list[dict]) -> list[dict]:
        """The work list cut down to the picked tracks, when this run has some."""
        if self._only is None:
            return tracks
        return [t for t in tracks if t["file_path"] in self._only]

    def count(self, outcome: str) -> None:
        """One track finished with ``outcome`` (one of ``outcomes``)."""
        with self._lock:
            self._state[outcome] += 1
            self._state["done"] += 1

    def _run(self, db, config, started_by, retry_not_found, retry_before) -> None:
        status = "error"
        record = started_by != "selection"
        try:
            if record:
                db.job_started(self.name, started_by)
            status = self._worker(self, db, config, retry_not_found, retry_before)
        except Exception as exc:
            log.error("%s failed: %s", self.label, exc)
        result = {k: v for k, v in self.snapshot().items() if k in self._counts}
        try:
            if record:
                db.job_finished(self.name, status, result)
        except Exception as exc:
            log.error("%s: could not record the run: %s", self.label, exc)
        finally:
            with self._lock:
                self._state["running"] = False
                self._only = None
        if started_by == "selection" and status != "error" and self.name in WRITES_FILES:
            _library_changed(config)
        log.info("%s (%s): %s, %s", self.label, started_by, status,
                 ", ".join(f"{v} {k}" for k, v in result.items()))
        if started_by == "schedule":
            _notify(config, self, status, result)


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


def summary(job: FillJob, result: dict) -> str:
    """"12 filled, 3 not found, 1 failed": the first two outcomes always, the rest
    only when there are some."""
    return ", ".join(f"{result.get(k, 0)} {words}" for i, (k, words) in enumerate(job.outcomes)
                     if i < 2 or result.get(k))


def _notify(config: dict, job: FillJob, status: str, result: dict) -> None:
    """The optional ntfy summary of a scheduled run; quiet when it had nothing to do."""
    if not (config.get("fill_notify") and config.get("ntfy_url") and config.get("ntfy_topic")):
        return
    if status == "done" and not result["total"]:
        return
    from ..notify.ntfy import NotificationManager
    how = {"done": "", "cancelled": " (cancelled)", "stopped": " (stopped: service not answering)"}
    NotificationManager(config["ntfy_url"], config["ntfy_topic"]).send_message(
        f"BPM Tagger: {job.label}{how.get(status, ' (failed)')}",
        f"{summary(job, result)} ({result['done']} of {result['total']} checked)")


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
    return _walk(job, job.only(tracks), one, LYRICS_PAUSE_S)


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
    return _walk(job, job.only(tracks), one, ISRC_PAUSE_S)


# ── Loudness and waveforms (decoded here, one track at a time) ──────────────
#
# CPU-bound, so one thread on purpose: this is back-fill, and starving a scan of
# workers would be a bad trade. A file that can't be read stays empty: it plays
# at full volume / draws its waveform on demand, and the next run tries again.

def _fill_loudness(job: FillJob, db, config: dict, retry_not_found: bool, retry_before: Optional[str]) -> str:
    def one(t):
        lufs, source = analyze_loudness(t["file_path"])
        if lufs is None:
            return "failed", False
        db.save_loudness(t["file_path"], lufs, source)
        return ("tagged" if source == "tag" else "measured"), False

    tracks = [{"file_path": p} for p in db.get_unmeasured_loudness_paths(limit=None)]
    return _walk(job, job.only(tracks), one, 0)


def _fill_waveforms(job: FillJob, db, config: dict, retry_not_found: bool, retry_before: Optional[str]) -> str:
    def one(t):
        raw = compute_waveform_peaks(t["file_path"])
        if raw is None:
            return "failed", False
        db.save_waveform_peaks(t["file_path"], raw)
        return "filled", False

    tracks = [{"file_path": p} for p in db.get_missing_waveform_paths(limit=None)]
    return _walk(job, job.only(tracks), one, 0)


# ── Covers ───────────────────────────────────────────────────────────────────

def apply_cover(db, config: dict, paths: list[str], image: bytes,
                undo_batch: Optional[int] = None) -> tuple[int, list[str]]:
    """Embed one image in each track; (how many took it, the paths that failed).
    Records the artwork and the new file hash, and forgets old misses. With an
    undo batch, each track that had no picture of its own is noted there, so
    the cover can be taken out again."""
    done, failed = [], []
    had = {p: has_embedded_cover(p) for p in paths} if undo_batch else {}
    for path in paths:
        try:
            warn = embed_cover(path, image, preserve_mtime=config.get("preserve_mtime", True))
        except Exception as exc:
            warn = str(exc)
        if warn:
            log.warning("Cover embed failed for %s: %s", path, warn)
            failed.append(path)
            continue
        db.refresh_track_hash(path, get_file_hash(path))
        done.append(path)
        if undo_batch and not had.get(path):
            db.undo_note(undo_batch, path, "cover", {"had": False})
    if done:
        db.set_has_cover(done, COVER_EMBEDDED)
        db.forget_cover_lookups(done)
    return len(done), failed


def _cover_groups(tracks: list[dict]) -> list[tuple[dict, list[dict]]]:
    """An album's tracks share one search and one cover; a track with no album
    is searched on its own. Keeps the order the list came in."""
    groups: dict[tuple, list[dict]] = {}
    for t in tracks:
        artist = t.get("album_artist") or t.get("artist") or ""
        key = (normalize_artist(artist), normalize_title(t["album"])) if t.get("album") \
            else ("", t["file_path"])
        groups.setdefault(key, []).append(t)
    return [({"artist": g[0].get("album_artist") or g[0].get("artist") or "",
              "album": g[0].get("album") or "", "title": g[0].get("title") or ""}, g)
            for g in groups.values()]


def _fill_covers(job: FillJob, db, config: dict, retry_not_found: bool, retry_before: Optional[str]) -> str:
    """Embed the album's folder image when it has one by now; else search Deezer
    and embed a clear match. Unclear ones are kept for the admin to pick."""
    batch = job.params.get("undo") or db.undo_open("covers", job.label)
    try:
        return _cover_run(job, db, config, retry_not_found, retry_before, batch)
    finally:
        db.undo_set_status(batch, "done")


def _cover_run(job: FillJob, db, config: dict, retry_not_found: bool, retry_before: Optional[str],
               batch: int) -> str:
    tracks = job.only(db.get_tracks_missing_cover(retry_not_found=retry_not_found,
                                                  retry_before=retry_before))
    job.set_total(len(tracks))
    failures = 0

    def count(n: int, outcome: str):
        for _ in range(n):
            job.count(outcome)

    for want, group in _cover_groups(tracks):
        if job.cancelled:
            return "cancelled"
        paths = [t["file_path"] for t in group]
        folder = folder_cover_path(os.path.dirname(paths[0]))
        if folder:
            with open(folder, "rb") as f:
                done, failed = apply_cover(db, config, paths, resize_cover(f.read()), batch)
            count(done, "filled")
            count(len(failed), "failed")
            continue
        try:
            candidates = cover_search.search(want["artist"], want["album"], want["title"])
        except cover_search.LookupFailed as exc:
            log.warning("%s: Deezer did not answer: %s", job.label, exc)
            count(len(paths), "failed")
            failures += 1
            if failures >= MAX_FAILURES:
                log.warning("%s: stopped after %d searches in a row failed", job.label, failures)
                return "stopped"
            continue
        failures = 0
        pick = cover_search.pick_confident(candidates, want["artist"], want["album"])
        image = fetch_cover(pick["image_url"]) if pick else None
        if image:
            done, failed = apply_cover(db, config, paths, image, batch)
            count(done, "filled")
            count(len(failed), "failed")
        elif pick:
            count(len(paths), "failed")         # the image itself would not download
        else:
            db.note_cover_lookup(paths, candidates)
            count(len(paths), "ambiguous" if candidates else "not_found")
        time.sleep(COVER_PAUSE_S)
    return "done"


def _library_changed(config: dict) -> None:
    """One media-server rescan after a run on picked tracks wrote files."""
    try:
        from ..hooks import library_changed
        library_changed(config)
    except Exception as exc:
        log.debug("library_changed hook failed: %s", exc)


LYRICS = FillJob("lyrics-fill", "Fetch missing lyrics", "Fetching lyrics", _fill_lyrics,
                 tuple(o for o in LOOKUP_OUTCOMES if o[0] != "ambiguous"))
ISRCS = FillJob("isrc-fill", "Fill missing ISRCs", "Looking up ISRCs", _fill_isrcs)
LOUDNESS = FillJob("loudness-fill", "Measure missing loudness", "Measuring loudness", _fill_loudness,
                   (("measured", "measured"), ("tagged", "read from tags"), ("failed", "failed")))
WAVEFORMS = FillJob("waveform-fill", "Fill missing waveforms", "Building waveforms", _fill_waveforms,
                    (("filled", "built"), ("failed", "failed")))
COVERS = FillJob("cover-fill", "Find missing covers", "Finding covers", _fill_covers)
JOBS: dict[str, FillJob] = {j.name: j for j in (LYRICS, ISRCS, LOUDNESS, WAVEFORMS, COVERS)}
# On-demand edits of picked tracks (web/api/bulk.py registers them): no schedule,
# never started by an API key, but shown in the activity list like the jobs.
TASKS: dict[str, FillJob] = {}


def retry_cutoff(config: dict) -> Optional[str]:
    """Misses last checked before this are due again on a scheduled run
    (``fill_retry_days``; 0 = never)."""
    days = int(config.get("fill_retry_days", 0) or 0)
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat() if days > 0 else None
