"""Actions on the tracks picked on the Library page (a selection, or everything a
filter shows).

* ``POST /api/tracks/bulk`` (admin): fill what the picked tracks are missing
  (covers, lyrics, ISRCs, loudness, waveforms), re-analyse their BPM, halve or
  double it, edit their tags or read them from the file names, send them to
  Review, lock, unlock, take them out of every playlist or move them to the
  trash. Everything that touches files runs in the background, one task of a
  kind at a time, and shows in the sidebar's activity list; a media-server
  rescan follows once.
* ``POST /api/tracks/bulk/mark``: rate, star or dislike them, as the caller (so a
  member can mark their own picks too).
* ``POST /api/tracks/bulk/preview`` and ``/export``: what an action would touch,
  and the picked tracks as an m3u playlist.
* ``/api/tracks/bulk/undo``: the recent batch changes (tags, BPM, covers, review
  flags) with what each track had before, and putting one back.
* ``POST /api/tracks/bulk/cancel``: stop a running batch task or fill job.
* ``/api/covers/review``: albums the cover job could not settle, with the
  candidates, to apply one or skip.

Adding to a playlist or to someone's library reuses the existing endpoints
(``/api/playlists/<id>/tracks``, ``/api/library/items``), which take lists.
"""

import logging
import os
import re
import threading
from typing import Optional

from flask import Blueprint, Response, jsonify, request, session

from ... import name_tags
from ...bpm.tags import cover_state, get_file_hash, write_bpm_tag
from ...integrations import bulk_fill
from ...integrations.bulk_fill import FillJob
from ...tagging import remove_cover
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
PREVIEW_N = 8               # tracks a file-name preview shows

# Action name → the fill job that does it (only the picked tracks still missing it).
FILL_ACTIONS = {"lyrics": "lyrics-fill", "isrc": "isrc-fill", "loudness": "loudness-fill",
                "waveforms": "waveform-fill", "covers": "cover-fill"}
# Tag fields a batch edit may set; anything else in the body is ignored.
TAG_FIELDS = ("artist", "album", "album_artist", "year", "genre")
# What a tag write keeps from the track, besides the fields it changes.
_KEEP = ("title", "artist", "album", "album_artist", "track_no", "disc_no", "year", "isrc")
BPM_STATE = ("bpm", "locked", "needs_review", "reviewed")
REVIEW_STATE = ("needs_review", "reviewed")
EDITED = (("filled", "changed"), ("skipped", "skipped"), ("failed", "failed"))
UNDONE = (("filled", "put back"), ("skipped", "skipped"), ("failed", "failed"))


# ── Background edit tasks ─────────────────────────────────────────────────────

def _rescan(st) -> None:
    from ...hooks import library_changed
    try:
        library_changed(st.config)
    except Exception as exc:
        log.debug("Rescan after a batch edit failed: %s", exc)


def _each(job: FillJob, one) -> str:
    """Run ``one(path) -> outcome`` over the picked paths, then close the undo
    batch, if the task keeps one."""
    job.set_total(len(job.paths))
    try:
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
    finally:
        if job.params.get("undo"):
            state_holder["st"].db.undo_set_status(job.params["undo"], "done")


def _write_tags(st, job: FillJob, path: str, track: dict, fields: dict) -> str:
    """Write ``fields`` over the track's tags, noting the old values for undo."""
    if all(track.get(k) == v for k, v in fields.items()):
        return "skipped"
    tags = {k: track.get(k) for k in _KEEP}
    tags.update(fields)
    tags["norm_title"] = normalize_title(tags["title"])
    tags["norm_artist"] = normalize_artist(tags["artist"])
    _, warning = write_tag_edit(st, path, tags, clear=[k for k, v in fields.items() if not v])
    if warning:
        return "failed"
    if job.params.get("undo"):
        st.db.undo_note(job.params["undo"], path, "tags", {k: track.get(k) for k in fields})
    return "filled"


def _live(db, path: str) -> Optional[dict]:
    track = db.get_track(path)
    return track if track and track.get("status") != "deleted" else None


def _edit_tags(job: FillJob, db, config, *_):
    st = state_holder["st"]
    fields = job.params["fields"]

    def one(path):
        track = _live(db, path)
        return _write_tags(st, job, path, track, fields) if track else "skipped"

    status = _each(job, one)
    _rescan(st)
    return status


def _names_to_tags(job: FillJob, db, config, *_):
    st = state_holder["st"]
    regex = name_tags.compile_pattern(job.params["pattern"])

    def one(path):
        track = _live(db, path)
        fields = name_tags.parse(regex, path) if track else None
        return _write_tags(st, job, path, track, fields) if fields else "skipped"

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
        before = db.track_fields(path, BPM_STATE)
        lock_bpm(st, path, new)
        if job.params.get("undo"):
            db.undo_note(job.params["undo"], path, "bpm", before)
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


def _restore(st, entry: dict) -> str:
    """Put one track back as an undo entry recorded it."""
    db, path, before = st.db, entry["file_path"], entry["before"]
    track = _live(db, path)
    if not track:
        return "skipped"
    kind = entry["kind"]
    if kind == "tags":
        tags = {k: track.get(k) for k in _KEEP}
        tags.update(before)
        tags["norm_title"] = normalize_title(tags["title"])
        tags["norm_artist"] = normalize_artist(tags["artist"])
        _, warning = write_tag_edit(st, path, tags, clear=[k for k, v in before.items() if not v])
        return "failed" if warning else "filled"
    if kind in ("bpm", "review"):
        db.restore_track_fields(path, before)
        if kind == "bpm" and st.write_tags and before.get("bpm"):
            write_bpm_tag(path, before["bpm"], st.preserve_mtime)
            db.refresh_track_hash(path, get_file_hash(path))
        return "filled"
    if kind == "cover":
        if remove_cover(path, st.preserve_mtime):
            return "failed"
        db.set_has_cover([path], cover_state(path))
        db.refresh_track_hash(path, get_file_hash(path))
        return "filled"
    return "skipped"


def _undo(job: FillJob, db, config, *_):
    st = state_holder["st"]
    batch = job.params["batch"]
    entries = db.undo_entries(batch)
    job.set_total(len(entries))
    for entry in entries:
        if job.cancelled:
            return "cancelled"
        try:
            outcome = _restore(st, entry)
        except Exception as exc:
            log.warning("Undo: %s: %s", entry["file_path"], exc)
            outcome = "failed"
        job.count(outcome)
    db.undo_set_status(batch, "undone")
    _rescan(st)
    return "done"


# The tasks need the app state (config, write_tags…) from a background thread,
# where there is no request; the start handler leaves it here.
state_holder: dict = {}

TAG_EDIT = FillJob("tag-edit", "Edit tags", "Editing tags", _edit_tags, EDITED)
NAME_TAGS = FillJob("name-tags", "Tags from file names", "Reading tags from file names",
                    _names_to_tags, EDITED)
BPM_SCALE = FillJob("bpm-scale", "Fix tempo", "Fixing tempos", _scale_bpm, EDITED)
TRASH = FillJob("trash", "Move to trash", "Moving to trash", _trash,
                (("filled", "moved"), ("skipped", "skipped"), ("failed", "failed")))
UNDO = FillJob("undo", "Undo", "Undoing a batch change", _undo, UNDONE)
bulk_fill.TASKS.update({j.name: j for j in (TAG_EDIT, NAME_TAGS, BPM_SCALE, TRASH, UNDO)})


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


def _start(job: FillJob, st, paths: list[str], params: Optional[dict] = None,
           undo: Optional[str] = None):
    """Start a task on the picked paths. With ``undo`` (the batch's label), what
    it changes is recorded so it can be put back."""
    state_holder["st"] = st
    params = dict(params or {})
    if undo:
        params["undo"] = st.db.undo_open(job.name, undo)
    if not job.start(st.db, st.config, paths=paths, params=params):
        if undo:
            st.db.undo_set_status(params["undo"], "done")     # empty: dropped
        return jsonify(ok=False, error=f"{job.label} is already running."), 409
    log.info("Bulk: %s on %d picked track(s)", job.label, len(paths))
    return jsonify(ok=True, started=job.name, count=len(paths), undo_id=params.get("undo")), 202


def _mark_now(st, paths: list[str], label: str, kind: str, cols, change) -> tuple[int, int]:
    """Change tracks right away, noting each changed track for undo:
    (how many changed, the undo batch id)."""
    batch = st.db.undo_open(kind, label)
    changed = 0
    for p in paths:
        before = st.db.track_fields(p, cols)
        if before is not None and change(p):
            st.db.undo_note(batch, p, kind, before)
            changed += 1
    st.db.undo_set_status(batch, "done")
    return changed, batch if changed else None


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
        return _start(bulk_fill.JOBS[FILL_ACTIONS[action]], st, paths,
                      undo="Find covers" if action == "covers" else None)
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
        return _start(BPM_SCALE, st, paths, {"factor": float(factor)},
                      undo="Halve BPM" if factor == 0.5 else "Double BPM")
    if action == "tags":
        fields, err = _tag_fields(data)
        if err:
            return jsonify(ok=False, error=err), 400
        return _start(TAG_EDIT, st, paths, {"fields": fields}, undo="Edit tags")
    if action == "names":
        pattern = str(data.get("pattern") or "")
        try:
            name_tags.compile_pattern(pattern)
        except name_tags.PatternError as exc:
            return jsonify(ok=False, error=str(exc)), 400
        return _start(NAME_TAGS, st, paths, {"pattern": pattern}, undo="Tags from file names")
    if action == "trash":
        return _start(TRASH, st, paths)
    if action in ("review", "unreview"):
        on = action == "review"
        changed, batch = _mark_now(st, paths, "Send to review" if on else "Clear review",
                                   "review", REVIEW_STATE, lambda p: st.db.set_review([p], on))
        return jsonify(ok=True, changed=changed, undo_id=batch)
    if action == "remove_playlists":
        return jsonify(ok=True, changed=st.db.remove_paths_from_playlists(paths))
    if action in ("lock", "unlock"):
        def change(p):
            track = _live(st.db, p)
            if not track:
                return False
            if action == "unlock" and track.get("locked"):
                st.db.unlock_track(p)
                return True
            if action == "lock" and not track.get("locked") and track.get("bpm"):
                st.db.lock_track(p, track["bpm"])
                return True
            return False
        changed, batch = _mark_now(st, paths, "Lock BPM" if action == "lock" else "Unlock BPM",
                                   "bpm", BPM_STATE, change)
        return jsonify(ok=True, changed=changed, undo_id=batch)
    return jsonify(ok=False, error=f"Unknown action {action!r}."), 400


@bulk_bp.route("/api/tracks/bulk/preview", methods=["POST"])
@login_required
def api_tracks_bulk_preview():
    """{paths}: how many tracks, albums and locked tracks an action would touch."""
    _check_csrf()
    paths, bad = _paths(request.get_json(force=True, silent=True) or {})
    if bad:
        return bad
    return jsonify(ok=True, **state().db.bulk_preview(paths))


@bulk_bp.route("/api/tracks/bulk/names", methods=["POST"])
@login_required
def api_tracks_bulk_names():
    """{paths, pattern}: what the first few picked tracks would read from their
    file names, before any is written."""
    _check_csrf()
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    data = request.get_json(force=True, silent=True) or {}
    paths, bad = _paths(data)
    if bad:
        return bad
    try:
        regex = name_tags.compile_pattern(str(data.get("pattern") or ""))
    except name_tags.PatternError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    sample = [{"file_path": p, "tags": name_tags.parse(regex, p)} for p in paths[:PREVIEW_N]]
    fits = sum(1 for p in paths if name_tags.parse(regex, p))
    return jsonify(ok=True, sample=sample, fits=fits, total=len(paths))


@bulk_bp.route("/api/tracks/bulk/export", methods=["POST"])
@login_required
def api_tracks_bulk_export():
    """{paths, name?}: the picked tracks as an m3u playlist, in the order given."""
    _check_csrf()
    data = request.get_json(force=True, silent=True) or {}
    paths, bad = _paths(data)
    if bad:
        return bad
    db = state().db
    lines = ["#EXTM3U"]
    for p in paths:
        t = db.get_track(p)
        if not t or t.get("status") == "deleted":
            continue
        dur = int((t.get("duration_ms") or 0) / 1000)
        lines.append(f"#EXTINF:{dur},{t.get('artist') or ''} - {t.get('title') or ''}")
        lines.append(p)
    fname = re.sub(r"[^\w.-]+", "_", str(data.get("name") or "picked tracks")) or "tracks"
    return Response("\n".join(lines) + "\n", mimetype="audio/x-mpegurl",
                    headers={"Content-Disposition": f'attachment; filename="{fname}.m3u"'})


@bulk_bp.route("/api/tracks/bulk/cancel", methods=["POST"])
@login_required
def api_tracks_bulk_cancel():
    """{job}: stop a running batch task or fill job after the track it is on."""
    _check_csrf()
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    name = str((request.get_json(force=True, silent=True) or {}).get("job") or "")
    job = {**bulk_fill.JOBS, **bulk_fill.TASKS}.get(name)
    if job is None:
        return jsonify(ok=False, error="No such task."), 404
    if not job.running:
        return jsonify(ok=False, error=f"{job.label} is not running."), 409
    job.cancel()
    return jsonify(ok=True)


@bulk_bp.route("/api/tracks/bulk/undo")
@login_required
def api_tracks_bulk_history():
    """The recent batch changes that can be put back, newest first."""
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    return jsonify(batches=state().db.undo_batches(), running=UNDO.running)


@bulk_bp.route("/api/tracks/bulk/undo/<int:batch_id>", methods=["POST"])
@login_required
def api_tracks_bulk_undo(batch_id):
    """Put back what one batch change did (in the background)."""
    _check_csrf()
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    st = state()
    batch = st.db.undo_batch(batch_id)
    if batch is None:
        return jsonify(ok=False, error="That change is too old to undo."), 404
    if batch["status"] == "open":
        return jsonify(ok=False, error="That change is still running."), 409
    if batch["status"] == "undone":
        return jsonify(ok=False, error="That change was undone already."), 409
    state_holder["st"] = st
    if not UNDO.start(st.db, st.config, paths=[], params={"batch": batch_id}):
        return jsonify(ok=False, error="An undo is already running."), 409
    return jsonify(ok=True, started=UNDO.name), 202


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
    batch = st.db.undo_open("cover-review", "Cover picked in review")
    done, failed = bulk_fill.apply_cover(st.db, st.config, paths, image, batch)
    st.db.undo_set_status(batch, "done")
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
