"""Actions on the tracks picked on the Library page (a selection, or everything a
filter shows).

* ``POST /api/tracks/bulk`` (admin): fill what the picked tracks are missing
  (covers, lyrics, ISRCs, loudness, waveforms), re-analyse their BPM, halve or
  double it, edit their tags, lock, unlock or move them to the trash. Everything
  that touches files runs in the background, one task of a kind at a time, and
  shows in the sidebar's activity list; a media-server rescan follows once.
* ``POST /api/tracks/bulk/mark``: rate, star or dislike them, as the caller (so a
  member can mark their own picks too).
* ``/api/covers/review``: albums the cover job could not settle, with the
  candidates, to apply one or skip.

Adding to a playlist or to someone's library reuses the existing endpoints
(``/api/playlists/<id>/tracks``, ``/api/library/items``), which take lists.
"""

import logging
import os
import threading
from typing import Optional

from flask import Blueprint, jsonify, request, session

from ...integrations import bulk_fill
from ...integrations.bulk_fill import FillJob
from ...trash import move_to_trash
from ...text import normalize_artist, normalize_title
from ..auth import _check_csrf, login_required, session_owner
from ..state import _assert_in_music_dir, state
from .images import _fetch_image
from .tracks import lock_bpm, write_tag_edit

log = logging.getLogger(__name__)

bulk_bp = Blueprint("api_bulk", __name__)

MAX_PATHS = 5000            # what /api/tracks/paths hands out at most
BPM_FLOOR, BPM_CEIL = 30.0, 300.0

# Action name → the fill job that does it (only the picked tracks still missing it).
FILL_ACTIONS = {"lyrics": "lyrics-fill", "isrc": "isrc-fill", "loudness": "loudness-fill",
                "waveforms": "waveform-fill", "covers": "cover-fill"}
# Tag fields a batch edit may set; anything else in the body is ignored.
TAG_FIELDS = ("artist", "album", "album_artist", "year", "genre")
EDITED = (("filled", "changed"), ("skipped", "skipped"), ("failed", "failed"))


# ── Background edit tasks ─────────────────────────────────────────────────────

def _rescan(st) -> None:
    from ...hooks import library_changed
    try:
        library_changed(st.config)
    except Exception as exc:
        log.debug("Rescan after a batch edit failed: %s", exc)


def _each(job: FillJob, one) -> str:
    """Run ``one(path) -> outcome`` over the picked paths."""
    job.set_total(len(job.paths))
    for path in job.paths:
        if job.cancelled:
            return "cancelled"
        try:
            outcome = one(path)
        except Exception as exc:
            log.warning("%s: %s: %s", job.label, path, exc)
            outcome = "failed"
        job.count(outcome)
    return "done"


def _edit_tags(job: FillJob, db, config, *_):
    st = state_holder["st"]
    fields = job.params["fields"]

    def one(path):
        track = db.get_track(path)
        if not track or track.get("status") == "deleted":
            return "skipped"
        tags = {k: track.get(k) for k in ("title", "artist", "album", "album_artist",
                                          "track_no", "disc_no", "year", "isrc")}
        tags.update(fields)
        if all(track.get(k) == v for k, v in fields.items()):
            return "skipped"
        tags["norm_title"] = normalize_title(tags["title"])
        tags["norm_artist"] = normalize_artist(tags["artist"])
        _, warning = write_tag_edit(st, path, tags)
        return "failed" if warning else "filled"

    status = _each(job, one)
    _rescan(st)
    return status


def _scale_bpm(job: FillJob, db, config, *_):
    st = state_holder["st"]
    factor = job.params["factor"]

    def one(path):
        track = db.get_track(path)
        bpm = (track or {}).get("bpm")
        if not bpm:
            return "skipped"
        new = round(bpm * factor, 1)
        if not BPM_FLOOR <= new <= BPM_CEIL:
            return "skipped"
        lock_bpm(st, path, new)
        return "filled"

    status = _each(job, one)
    _rescan(st)
    return status


def _trash(job: FillJob, db, config, *_):
    st = state_holder["st"]

    def one(path):
        track = db.get_track(path)
        if not track or track.get("status") == "deleted" or track.get("locked"):
            return "skipped"
        if os.path.exists(path):
            size = os.path.getsize(path)
            dest = move_to_trash(st.config, path)
            db.record_trash(db.track_id_for_path(path), path, dest, size, "manual")
        db.mark_deleted(path)
        return "filled"

    status = _each(job, one)
    _rescan(st)
    return status


# The tasks need the app state (config, write_tags…) from a background thread,
# where there is no request; the start handler leaves it here.
state_holder: dict = {}

TAG_EDIT = FillJob("tag-edit", "Edit tags", "Editing tags", _edit_tags, EDITED)
BPM_SCALE = FillJob("bpm-scale", "Fix tempo", "Fixing tempos", _scale_bpm, EDITED)
TRASH = FillJob("trash", "Move to trash", "Moving to trash", _trash,
                (("filled", "moved"), ("skipped", "skipped"), ("failed", "failed")))
bulk_fill.TASKS.update({j.name: j for j in (TAG_EDIT, BPM_SCALE, TRASH)})


# ── Requests ─────────────────────────────────────────────────────────────────

def _paths(data: dict):
    """The picked paths, checked: (paths, None) or (None, error response)."""
    raw = data.get("paths")
    if not isinstance(raw, list) or not all(isinstance(p, str) for p in raw):
        return None, (jsonify(ok=False, error="'paths' must be a list of track paths."), 400)
    paths = list(dict.fromkeys(p.strip() for p in raw if p.strip()))
    if not paths:
        return None, (jsonify(ok=False, error="No tracks picked."), 400)
    if len(paths) > MAX_PATHS:
        return None, (jsonify(ok=False, error=f"Too many tracks at once (max {MAX_PATHS})."), 400)
    for p in paths:
        _assert_in_music_dir(p)
    return paths, None


def _tag_fields(data: dict):
    """The fields a batch tag edit sets: (fields, None) or (None, error)."""
    raw = data.get("fields")
    if not isinstance(raw, dict):
        return None, "Choose at least one tag to set."
    fields: dict = {}
    for key in TAG_FIELDS:
        if key not in raw:
            continue
        value = str(raw[key] if raw[key] is not None else "").strip()
        if key == "year":
            if value and not (value.isdigit() and 1000 <= int(value) <= 2999):
                return None, "Year must be four digits."
            fields[key] = int(value) if value else None
        else:
            fields[key] = value or None
    if not fields:
        return None, "Choose at least one tag to set."
    return fields, None


def _start(job: FillJob, st, paths: list[str], params: Optional[dict] = None):
    state_holder["st"] = st
    if not job.start(st.db, st.config, paths=paths, params=params):
        return jsonify(ok=False, error=f"{job.label} is already running."), 409
    log.info("Bulk: %s on %d picked track(s)", job.label, len(paths))
    return jsonify(ok=True, started=job.name, count=len(paths)), 202


@bulk_bp.route("/api/tracks/bulk", methods=["POST"])
@login_required
def api_tracks_bulk():
    _check_csrf()
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    st = state()
    data = request.get_json(force=True, silent=True) or {}
    paths, bad = _paths(data)
    if bad:
        return bad
    action = str(data.get("action") or "")

    if action in FILL_ACTIONS:
        return _start(bulk_fill.JOBS[FILL_ACTIONS[action]], st, paths)
    if action == "reanalyze":
        if st.tagger is None:
            return jsonify(ok=False, error="The analyser is not available."), 409
        if st.progress and st.progress.is_scanning:
            return jsonify(ok=False, error="A scan is already running."), 409
        threading.Thread(target=st.tagger.reanalyze_paths, args=(paths,), daemon=True).start()
        return jsonify(ok=True, started="reanalyze", count=len(paths)), 202
    if action == "bpm_scale":
        factor = data.get("factor")
        if factor not in (0.5, 2, 2.0):
            return jsonify(ok=False, error="factor is 0.5 (halve) or 2 (double)."), 400
        return _start(BPM_SCALE, st, paths, {"factor": float(factor)})
    if action == "tags":
        fields, err = _tag_fields(data)
        if err:
            return jsonify(ok=False, error=err), 400
        return _start(TAG_EDIT, st, paths, {"fields": fields})
    if action == "trash":
        return _start(TRASH, st, paths)
    if action in ("lock", "unlock"):
        changed = 0
        for p in paths:
            track = st.db.get_track(p)
            if not track or track.get("status") == "deleted":
                continue
            if action == "unlock" and track.get("locked"):
                st.db.unlock_track(p)
                changed += 1
            elif action == "lock" and not track.get("locked") and track.get("bpm"):
                st.db.lock_track(p, track["bpm"])
                changed += 1
        return jsonify(ok=True, changed=changed)
    return jsonify(ok=False, error=f"Unknown action {action!r}."), 400


@bulk_bp.route("/api/tracks/bulk/mark", methods=["POST"])
@login_required
def api_tracks_bulk_mark():
    """{paths, rating: 1-5 | null} or {paths, disliked: bool}: the caller's own marks."""
    _check_csrf()
    st = state()
    data = request.get_json(force=True, silent=True) or {}
    paths, bad = _paths(data)
    if bad:
        return bad
    owner = session_owner()
    changed = 0
    try:
        for p in paths:
            if not st.db.get_track(p):
                continue
            if "rating" in data:
                st.db.set_rating(owner, p, data["rating"])
            elif "disliked" in data:
                st.db.set_owner_disliked(owner, p, bool(data["disliked"]))
            else:
                return jsonify(ok=False, error="Send rating or disliked."), 400
            changed += 1
    except (ValueError, TypeError):
        return jsonify(ok=False, error="rating must be 1-5 or null"), 400
    return jsonify(ok=True, changed=changed)


# ── Cover review ─────────────────────────────────────────────────────────────

@bulk_bp.route("/api/covers/review")
@login_required
def api_covers_review():
    """Albums with several possible covers, plus how many are waiting overall."""
    st = state()
    limit = max(1, min(100, request.args.get("limit", 20, type=int) or 20))
    return jsonify(albums=st.db.get_ambiguous_covers(limit), counts=st.db.cover_lookup_counts())


@bulk_bp.route("/api/covers/review/apply", methods=["POST"])
@login_required
def api_covers_review_apply():
    """{paths, url}: embed the chosen candidate in those tracks."""
    _check_csrf()
    st = state()
    data = request.get_json(force=True, silent=True) or {}
    paths, bad = _paths(data)
    if bad:
        return bad
    image = _fetch_image(str(data.get("url") or ""))
    if not image:
        return jsonify(ok=False, error="Could not download that image."), 400
    done, failed = bulk_fill.apply_cover(st.db, st.config, paths, image)
    _rescan(st)
    return jsonify(ok=done > 0, updated=done, failed=len(failed))


@bulk_bp.route("/api/covers/review/skip", methods=["POST"])
@login_required
def api_covers_review_skip():
    """{paths}: none of the candidates fit; count them as not found."""
    _check_csrf()
    st = state()
    paths, bad = _paths(request.get_json(force=True, silent=True) or {})
    if bad:
        return bad
    st.db.note_cover_lookup(paths, [])
    return jsonify(ok=True)

