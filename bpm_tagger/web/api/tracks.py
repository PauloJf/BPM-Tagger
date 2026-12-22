"""Track data + per-track mutation endpoints (save/unlock/approve/waveform)."""

import hashlib
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import quote

import requests
from flask import Blueprint, Response, abort, jsonify, request, session

from ...db.tracks import OWNER_FILTERS
from ...bpm.tags import get_file_hash, read_audio_quality, write_bpm_tag
from ...bpm.waveform import compute_waveform_peaks
from ...db import TRACK_SORTS
from ...db.constants import MIX_HI, MIX_LO
from ...matching import normalize_artist, normalize_title
from ...path_template import render, unique_path
from ...tagging import embed_cover, resize_cover, write_track_tags
from ...integrations import bulk_fill
from ...integrations.isrc import gather_candidates
from ...integrations.metadata import gather_metadata
from ...integrations.navidrome import _trigger_navidrome_rescan
from ...integrations.ratelimit import deezer_limiter
from ...trash import move_to_trash, purge_trash, trash_stats
from .. import covers
from ..auth import _check_csrf, login_required, session_owner
from ..state import _assert_in_music_dir, state
from .jobs import add_fill_routes

log = logging.getLogger(__name__)

# Library filters only the admin sees (the Tracks page hides them for members too).
# Library-health filters are admin tools; "never played" and "stale" are for everyone.
ADMIN_TRACK_FILTERS = frozenset({"review", "locked", "problems", "no_isrc", "unplaylisted", "deleted",
                                 "orphan", "no_art", "no_lyrics", "unsynced", "missing_tags", "no_bpm",
                                 "no_loudness", "low_conf", "odd_length", "disagree",
                                 "disliked_playlisted"})


def _filter_opts(args) -> dict:
    """?filter= (one, or several comma-separated that must all match; admin-only
    ones dropped for other roles), ?account= (admin: read the rating and listening
    filters as that account) and ?stale_days= (90, 180 or 365)."""
    from ...db.tracks import STALE_CHOICES, STALE_DAYS, split_filters, valid_owner
    admin = session.get("role") == "admin"
    filters = [f for f in split_filters(args.get("filter", ""))
               if admin or f not in ADMIN_TRACK_FILTERS]
    account = str(args.get("account", "")).strip()
    days = args.get("stale_days", type=int)
    return {"filter": ",".join(filters),
            "owner": account if admin and valid_owner(account) and account != "admin" else None,
            "stale_days": days if days in STALE_CHOICES else STALE_DAYS}


def _parse_facets(args) -> dict:
    """?genre= and ?decade= (e.g. 1990): the Library page's genre and decade filters."""
    genre = str(args.get("genre", "")).strip() or None
    raw = str(args.get("decade", "")).strip()
    decade = int(raw) // 10 * 10 if raw.isdigit() and 1000 <= int(raw) <= 2999 else None
    return {"genre": genre, "decade": decade}

tracks_bp = Blueprint("api_tracks", __name__)


_ISRC_RE = re.compile(r"^[A-Za-z]{2}[A-Za-z0-9]{3}\d{7}$")


def _normalize_isrc(code: str) -> str:
    return re.sub(r"[\s-]", "", code or "").upper()


def _isrc_error(code: str):
    """Return an error string if a (non-empty) ISRC is malformed, else None."""
    if code and not _ISRC_RE.match(code):
        return "Invalid ISRC — expected 12 chars: 2-letter country, 3 alphanumeric, 2-digit year, 5-digit code."
    return None


def _parse_sort(args) -> str:
    """The listing sort key from request args, normalized to one the DB knows.

    Anything unrecognized (a stale client, a hand-edited URL) collapses to "" —
    the long-standing newest-analyzed-first default — and the normalized value is
    echoed back so the client can tell which order it actually got."""
    sort = args.get("sort", "").strip()
    return sort if sort in TRACK_SORTS else ""


def _expose_decode_warnings(track: dict) -> dict:
    """Turn the raw decode_warnings JSON text (as stored by upsert_track) into
    a parsed list for the API response — [] when clean — so the SPA never has
    to know the column is JSON-encoded text.

    Must be applied at EVERY endpoint that serialises a full track row: the
    library list, track detail, and the artist/album pages all hand back
    `SELECT *` rows, and one of them skipping this would ship the raw JSON
    string under a field the SPA types as a list."""
    raw = track.get("decode_warnings")
    try:
        track["decode_warnings"] = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        track["decode_warnings"] = []
    return track


def _parse_bpm_filter(args) -> tuple:
    """Return (bpm_target, bpm_tol) from request args, or (None, 5)."""
    bpm_target = None
    bpm_tol = 5.0
    bpm_str = args.get("bpm", "").strip()
    if bpm_str:
        try:
            bpm_target = float(bpm_str)
            bpm_tol = max(0.0, float(args.get("bpm_tol", "5")))
        except (ValueError, TypeError):
            pass
    return bpm_target, bpm_tol


def lock_bpm(st, file_path: str, bpm: float) -> None:
    """Lock a track at a BPM and write the tag (when tag writing is on). Shared
    by the SPA's save and the MCP server's set_bpm."""
    st.db.lock_track(file_path, bpm)
    if st.write_tags:
        write_bpm_tag(file_path, bpm, st.preserve_mtime)


@tracks_bp.route("/api/save_bpm", methods=["POST"])
@login_required
def api_save_bpm():
    _check_csrf()
    st = state()
    data = request.get_json(force=True, silent=True) or {}
    file_path = data.get("file_path", "")
    try:
        bpm = float(data["bpm"])
    except (KeyError, ValueError, TypeError):
        return jsonify(ok=False, error="bpm must be a number")

    if not file_path:
        return jsonify(ok=False, error="file_path required")

    _assert_in_music_dir(file_path)

    try:
        lock_bpm(st, file_path, bpm)
        log.info("UI: locked %s at %.1f BPM", Path(file_path).name, bpm)
        return jsonify(ok=True)
    except Exception as exc:
        log.error("UI save_bpm error: %s", exc)
        return jsonify(ok=False, error=str(exc))


def _mark_target():
    """Shared prologue of the rating / dislike / star endpoints: CSRF, the
    caller's account (403 for the shared guest, which never rates — D6), and a
    validated, existing track path. Returns (state, owner, path, body)."""
    _check_csrf()
    owner = session_owner()
    if owner == "guest":
        abort(403)
    st = state()
    data = request.get_json(force=True, silent=True) or {}
    path = str(data.get("path", ""))
    if not path:
        abort(400)
    _assert_in_music_dir(path)
    if not st.db.get_track(path):
        abort(404)
    return st, owner, path, data


@tracks_bp.route("/api/track/rating", methods=["POST"])
@login_required
def api_track_rating():
    """Set (1-5) or clear (null / 0) the caller's own rating of a track."""
    st, owner, path, data = _mark_target()
    try:
        mark = st.db.set_rating(owner, path, data.get("rating"))
    except (ValueError, TypeError):
        return jsonify(ok=False, error="rating must be 1-5 or null"), 400
    return jsonify(ok=True, **mark)


@tracks_bp.route("/api/track/star", methods=["POST"])
@login_required
def api_track_star():
    """Compat shim from before ratings: star -> rating 4 (if below), unstar a
    >= 4 track -> 3. The caller's own rating."""
    st, owner, path, data = _mark_target()
    mark = st.db.set_owner_starred(owner, path, bool(data.get("starred")))
    return jsonify(ok=True, **mark)


@tracks_bp.route("/api/track/dislike", methods=["POST"])
@login_required
def api_track_dislike():
    """The caller's own dislike — a hard exclusion from their Run, radio,
    shuffle and similar picks, independent of the rating."""
    st, owner, path, data = _mark_target()
    mark = st.db.set_owner_disliked(owner, path, bool(data.get("disliked")))
    return jsonify(ok=True, **mark)


@tracks_bp.route("/api/unlock", methods=["POST"])
@login_required
def api_unlock():
    _check_csrf()
    st = state()
    data = request.get_json(force=True, silent=True) or {}
    file_path = data.get("file_path", "")
    if not file_path:
        return jsonify(ok=False, error="file_path required")

    _assert_in_music_dir(file_path)

    try:
        st.db.unlock_track(file_path)
        log.info("UI: unlocked %s", Path(file_path).name)
        return jsonify(ok=True)
    except Exception as exc:
        return jsonify(ok=False, error=str(exc))


@tracks_bp.route("/api/approve", methods=["POST"])
@login_required
def api_approve():
    _check_csrf()
    st = state()
    data = request.get_json(force=True, silent=True) or {}
    file_path = data.get("file_path", "")
    if not file_path:
        return jsonify(ok=False, error="file_path required")
    _assert_in_music_dir(file_path)
    try:
        st.db.approve_track(file_path)
        log.info("UI: approved %s", Path(file_path).name)
        return jsonify(ok=True, review_count=st.db.count_needs_review())
    except Exception as exc:
        return jsonify(ok=False, error=str(exc))


@tracks_bp.route("/api/waveform")
@login_required
def api_waveform():
    st = state()
    path = request.args.get("path", "")
    if not path:
        abort(400)
    _assert_in_music_dir(path)

    # 1. In-memory cache (fastest)
    cached = st.get_waveform(path)
    if cached is not None:
        return jsonify(cached)

    # 2. DB — populated during BPM analysis so no extra librosa call needed
    if st.db:
        track = st.db.get_track(path)
        if track and track.get("waveform_peaks"):
            try:
                result = json.loads(track["waveform_peaks"])
                st.cache_waveform(path, result)
                return jsonify(result)
            except Exception:
                pass  # corrupt value — fall through to recompute

    # 3. Deduplicated librosa fallback (old tracks not yet in DB)
    #    Only one thread computes per path; others wait on the Event.
    with st.waveform_inflight_lock:
        if path in st.waveform_inflight:
            ev = st.waveform_inflight[path]
            leader = False
        else:
            ev = threading.Event()
            st.waveform_inflight[path] = ev
            leader = True

    if not leader:
        ev.wait(timeout=30)
        result = st.get_waveform(path)
        if result:
            return jsonify(result)
        return jsonify(error="waveform not available"), 503

    try:
        raw = compute_waveform_peaks(path)
        if raw is None:
            return jsonify(error="waveform computation failed"), 500
        result = json.loads(raw)
        st.cache_waveform(path, result)
        if st.db:
            st.db.save_waveform_peaks(path, raw)
        return jsonify(result)
    except Exception as exc:
        log.warning("Waveform generation failed for %s: %s", Path(path).name, exc)
        return jsonify(error=str(exc)), 500
    finally:
        ev.set()
        with st.waveform_inflight_lock:
            st.waveform_inflight.pop(path, None)


@tracks_bp.route("/api/track")
@login_required
def api_track():
    """Single-track detail for the SPA TrackDetail page.

    Mirrors ``pages.track_detail``: detector values, confidence and lock state
    come straight from the row; prev/next are resolved within the review queue
    (``back=review``). Track-list navigation is handled client-side from the
    already-loaded page, matching the current Jinja UI.
    """
    st = state()
    path = request.args.get("path", "")
    if not path:
        abort(400)
    _assert_in_music_dir(path)
    track = st.db.get_track(path)
    if not track:
        abort(404)
    _expose_decode_warnings(track)
    track.pop("waveform_peaks", None)       # ~2 KB of JSON that /api/waveform serves
    # The caller's own rating / dislike / star, not the admin projection.
    track.update(st.db.get_mark(session_owner(), path))

    back = request.args.get("back", "tracks")
    if back not in ("tracks", "review"):
        back = "tracks"

    prev_path = next_path = None
    queue_pos = queue_total = None
    if back == "review":
        queue = [t["file_path"] for t in
                 st.db.get_suspicious(st.conf_threshold, 0, float("inf"))]
        queue_total = len(queue)
        try:
            idx = queue.index(path)
            queue_pos = idx + 1
            prev_path = queue[idx - 1] if idx > 0 else None
            next_path = queue[idx + 1] if idx < len(queue) - 1 else None
        except ValueError:
            # Reviewed (saved / approved) since it was opened, so it has left the
            # queue: its neighbours are found from the position it had (``pos``,
            # 1-based, sent by the client), so "Next" keeps walking the queue.
            try:
                at = max(0, int(request.args.get("pos", "1")) - 1)
            except ValueError:
                at = 0
            at = min(at, len(queue))
            prev_path = queue[at - 1] if at > 0 else None
            next_path = queue[at] if at < len(queue) else None

    quality = None
    try:
        quality = read_audio_quality(path)
    except Exception:  # never let a header read break the detail response
        pass

    return jsonify(track=track, back=back,
                   prev_path=prev_path, next_path=next_path,
                   queue_pos=queue_pos, queue_total=queue_total,
                   quality=quality,
                   playback_buffer=st.config.get("playback_buffer", 3))


@tracks_bp.route("/api/artists")
@login_required
def api_artists():
    """Artist index for the library browse view.

    Each artist carries a ``mix`` (track counts per tempo bin across
    ``mix_range``). With the library's tempo filter (``bpm``, ``bpm_tol``,
    ``bpm_cadence``) every artist also gets ``fit``, the tracks that match it."""
    bpm_target, bpm_tol = _parse_bpm_filter(request.args)
    cadence = request.args.get("bpm_cadence") in ("1", "true", "yes")
    artists = state().db.list_artists_tempo(bpm_target, bpm_tol, cadence)
    return jsonify(artists=artists, mix_range=[MIX_LO, MIX_HI])


@tracks_bp.route("/api/albums")
@login_required
def api_albums():
    """Album index for the library browse view.

    With the library's tempo filter (``bpm``, ``bpm_tol``, ``bpm_cadence``) each
    album also carries ``fit`` and ``fit_folded``: the tracks that match, and how
    many of those only match at half/double time."""
    bpm_target, bpm_tol = _parse_bpm_filter(request.args)
    cadence = request.args.get("bpm_cadence") in ("1", "true", "yes")
    return jsonify(albums=state().db.list_albums_tempo(bpm_target, bpm_tol, cadence))


@tracks_bp.route("/api/artist")
@login_required
def api_artist():
    """An artist's tracks (album-ordered) plus a small BPM summary."""
    name = request.args.get("name", "").strip()
    if not name:
        return jsonify(name="", tracks=[], stats={})
    rows = [_expose_decode_warnings(r) for r in state().db.get_artist_tracks(name)]
    bpms = [r["bpm"] for r in rows if r.get("bpm")]
    albums = sorted({(r.get("album") or "") for r in rows})
    stats = {
        "tracks": len(rows),
        "albums": len([a for a in albums if a]),
        "avg_bpm": round(sum(bpms) / len(bpms), 1) if bpms else None,
        "min_bpm": min(bpms) if bpms else None,
        "max_bpm": max(bpms) if bpms else None,
    }
    return jsonify(name=name, tracks=rows, stats=stats)


@tracks_bp.route("/api/album")
@login_required
def api_album():
    """An album's tracks (disc/track-ordered) + a small summary."""
    album = request.args.get("album", "").strip()
    album_artist = request.args.get("album_artist", "").strip()
    if not album:
        return jsonify(album="", album_artist="", tracks=[], stats={})
    rows = [_expose_decode_warnings(r) for r in state().db.get_album_tracks(album, album_artist or None)]
    bpms = [r["bpm"] for r in rows if r.get("bpm")]
    aa = album_artist or (rows[0].get("album_artist") if rows else "") or ""
    stats = {
        "tracks": len(rows),
        "avg_bpm": round(sum(bpms) / len(bpms), 1) if bpms else None,
        "year": (rows[0].get("year") if rows else None),
    }
    return jsonify(album=album, album_artist=aa, tracks=rows, stats=stats)


@tracks_bp.route("/api/duplicates")
@login_required
def api_duplicates():
    """Groups of library tracks sharing normalized artist+title (possible dupes)."""
    return jsonify(groups=state().db.get_duplicates())


@tracks_bp.route("/api/duplicates/dismiss", methods=["POST"])
@login_required
def api_duplicates_dismiss():
    """Mark a group as 'not a duplicate' so it stops appearing."""
    _check_csrf()
    paths = (request.get_json(force=True, silent=True) or {}).get("paths") or []
    if len(paths) < 2:
        return jsonify(ok=False, error="need at least two paths"), 400
    state().db.dismiss_duplicate(paths)
    return jsonify(ok=True)


@tracks_bp.route("/api/track/trash", methods=["POST"])
@login_required
def api_track_trash():
    """Soft-delete: move the file to the trash, mark the row deleted, and ask
    Navidrome to rescan so the removed track drops out of the library."""
    _check_csrf()
    st = state()
    file_path = (request.get_json(force=True, silent=True) or {}).get("file_path", "")
    if not file_path:
        return jsonify(ok=False, error="file_path required"), 400
    _assert_in_music_dir(file_path)
    row = st.db.get_track(file_path)
    if row and row.get("locked"):
        return jsonify(ok=False, error="Track is locked — unlock it before deleting."), 400
    try:
        if os.path.exists(file_path):
            size = os.path.getsize(file_path)
            dest = move_to_trash(st.config, file_path)
            # Recorded so the Duplicates page can put it back (step 7).
            st.db.record_trash(st.db.track_id_for_path(file_path), file_path, dest,
                               size, "manual")
        st.db.mark_deleted(file_path)
    except Exception as exc:
        log.error("UI trash error: %s", exc)
        return jsonify(ok=False, error=str(exc)), 500
    try:
        _trigger_navidrome_rescan(st.config)
    except Exception:
        pass
    return jsonify(ok=True)


@tracks_bp.route("/api/isrc/lookup")
@login_required
def api_isrc_lookup():
    """Find candidate ISRCs for an artist+title from Deezer and
    MusicBrainz — used by the 'Find ISRC' action in the compare view."""
    artist = request.args.get("artist", "").strip()
    title = request.args.get("title", "").strip()
    query = f"{artist} {title}".strip()
    spotify_search_url = f"https://open.spotify.com/search/{quote(query)}" if query else ""
    if not query:
        return jsonify(candidates=[], spotify_search_url=spotify_search_url)

    candidates = gather_candidates(artist, title)
    return jsonify(candidates=candidates, spotify_search_url=spotify_search_url)


@tracks_bp.route("/api/metadata/lookup")
@login_required
def api_metadata_lookup():
    """Full-tag candidates for the metadata editor's 'Find metadata' action.
    With ?isrc= Deezer resolves that exact recording; otherwise
    ?artist=/&title= (or free ?q=) run a text search."""
    isrc = _normalize_isrc(request.args.get("isrc", ""))
    if isrc and _isrc_error(isrc):
        return jsonify(candidates=[], error=_isrc_error(isrc)), 400
    artist = request.args.get("artist", "").strip()
    title = request.args.get("title", "").strip()
    q = request.args.get("q", "").strip()
    if not (isrc or artist or title or q):
        return jsonify(candidates=[])
    return jsonify(candidates=gather_metadata(artist=artist, title=title, isrc=isrc, q=q))


def _set_track_isrc(st, file_path: str, isrc: str) -> bool:
    return bulk_fill.write_isrc(st.db, st.config, file_path, isrc)


@tracks_bp.route("/api/track/isrc", methods=["POST"])
@login_required
def api_track_isrc():
    """Set a single track's ISRC (used by the track-detail 'Find ISRC' picker and
    the bulk-fill unresolved list)."""
    _check_csrf()
    st = state()
    data = request.get_json(force=True, silent=True) or {}
    path = data.get("file_path", "")
    if not path:
        return jsonify(ok=False, error="file_path required"), 400
    _assert_in_music_dir(path)
    isrc = _normalize_isrc(data.get("isrc") or "")
    err = _isrc_error(isrc)
    if err:
        return jsonify(ok=False, error=err), 400
    try:
        if not _set_track_isrc(st, path, isrc):
            return jsonify(ok=False, error="not found"), 404
    except Exception as exc:
        log.error("UI set-isrc error: %s", exc)
        return jsonify(ok=False, error=str(exc)), 500
    return jsonify(ok=True)


# ── Bulk ISRC fill (background job: integrations/bulk_fill.py) ───────────────

def _isrc_leftovers(db) -> dict:
    """What earlier runs left ``to_review`` (candidates to pick from) and
    ``known_misses`` (no source had them)."""
    kept = db.isrc_lookup_counts()
    return {"to_review": kept["ambiguous"], "known_misses": kept["not_found"]}


add_fill_routes(tracks_bp, "isrc", bulk_fill.ISRCS, _isrc_leftovers)


@tracks_bp.route("/api/isrc/review")
@login_required
def api_isrc_review():
    """A page of the tracks with several possible ISRCs, with their candidates."""
    limit = max(1, min(200, request.args.get("limit", 50, type=int) or 50))
    offset = max(0, request.args.get("offset", 0, type=int) or 0)
    return jsonify(tracks=state().db.get_ambiguous_isrcs(limit, offset))


@tracks_bp.route("/api/trash")
@login_required
def api_trash():
    """Current trash contents (count + bytes) for the Settings panel."""
    return jsonify(trash_stats(state().config))


@tracks_bp.route("/api/trash/purge", methods=["POST"])
@login_required
def api_trash_purge():
    """Permanently empty the trash."""
    _check_csrf()
    res = purge_trash(state().config)
    state().db.forget_trash_items()
    return jsonify(ok=True, **res)


@tracks_bp.route("/api/deleted")
@login_required
def api_deleted():
    """Count of tracks whose files are gone (status='deleted') — for Settings."""
    return jsonify(count=state().db.count_deleted())


@tracks_bp.route("/api/deleted/purge", methods=["POST"])
@login_required
def api_deleted_purge():
    """Permanently drop all deleted-status rows from the database. Unrecoverable;
    touches no files on disk (they are already removed) — clears stale records only."""
    _check_csrf()
    purged = state().db.purge_deleted()
    return jsonify(ok=True, purged=purged)


@tracks_bp.route("/api/review")
@login_required
def api_review():
    """Paginated review queue (suspicious tracks) for the SPA Review page."""
    st = state()
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (ValueError, TypeError):
        page = 1
    per_page = 50
    total = st.db.get_suspicious_count(st.conf_threshold, st.bpm_min, st.bpm_max)
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, pages)
    rows = st.db.get_suspicious_page(st.conf_threshold, st.bpm_min, st.bpm_max,
                                     per_page, (page - 1) * per_page)
    return jsonify(tracks=rows, conf_threshold=st.conf_threshold,
                   total=total, page=page, pages=pages, per_page=per_page)


def _int_or_none(v):
    try:
        return int(str(v).split("/")[0].strip()) if v not in (None, "") else None
    except (ValueError, TypeError):
        return None


def parse_tag_fields(data: dict) -> tuple[dict, str | None]:
    """The descriptive tags of a tag edit, cleaned the way the editor sends them:
    (tags, None), or (None, error) for a malformed ISRC. ``genre`` is included
    only when the body carries it, so an edit without it leaves the genre alone."""
    isrc = _normalize_isrc(data.get("isrc") or "")
    err = _isrc_error(isrc)
    if err:
        return None, err
    tags = {
        "title": (data.get("title") or "").strip() or None,
        "artist": (data.get("artist") or "").strip() or None,
        "album": (data.get("album") or "").strip() or None,
        "album_artist": (data.get("album_artist") or "").strip() or None,
        "track_no": _int_or_none(data.get("track_no")),
        "disc_no": _int_or_none(data.get("disc_no")),
        "year": _int_or_none(data.get("year")),
        "isrc": isrc or None,
    }
    if "genre" in data:
        tags["genre"] = str(data.get("genre") or "").strip() or None
    tags["norm_title"] = normalize_title(tags["title"])
    tags["norm_artist"] = normalize_artist(tags["artist"])
    return tags, None


def write_tag_edit(st, path: str, tags: dict, apply_template: bool = False,
                   clear=()) -> tuple[str, str | None]:
    """Write ``tags`` to the file, optionally rename it by the path template,
    then record it. The DB hash is refreshed AFTER all writes so the watcher
    won't re-analyze the file. Returns the (possibly new) path and the tag
    writer's warning, if the file's tags could not be written."""
    warning = write_track_tags(path, tags, st.preserve_mtime, clear=clear)
    new_path = path
    if apply_template:
        ext = os.path.splitext(path)[1].lstrip(".")
        template = st.config.get("path_template", "{AlbumArtist}/{Album}/{TrackNo:02d} - {Title}.{ext}")
        # The file stays in its own music folder (same filesystem).
        folder = st.db.folder_of_path(path)
        root = folder["path"] if folder else st.music_dir
        candidate = unique_path(root, render(template, tags, ext), own=path)
        if os.path.abspath(candidate) != os.path.abspath(path):
            os.makedirs(os.path.dirname(candidate), exist_ok=True)
            os.replace(path, candidate)
            new_path = candidate
    st.db.update_track_metadata(path, new_path, tags, get_file_hash(new_path))
    return new_path, warning


@tracks_bp.route("/api/track/tags", methods=["PUT"])
@login_required
def api_track_tags():
    """Rewrite descriptive tags; optionally rename to the path template. The DB
    hash is refreshed AFTER all writes so the watcher won't re-analyze the file."""
    _check_csrf()
    st = state()
    data = request.get_json(force=True, silent=True) or {}
    path = data.get("file_path", "")
    if not path:
        return jsonify(ok=False, error="file_path required"), 400
    _assert_in_music_dir(path)
    track = st.db.get_track(path)
    if not track:
        return jsonify(ok=False, error="not found"), 404

    tags, err = parse_tag_fields(data)
    if err:
        return jsonify(ok=False, error=err), 400

    try:
        new_path, _ = write_tag_edit(st, path, tags, bool(data.get("apply_template")))
        log.info("UI: edited tags for %s", Path(new_path).name)
        return jsonify(ok=True, file_path=new_path)
    except Exception as exc:
        log.error("Tag edit failed: %s", exc)
        return jsonify(ok=False, error=str(exc)), 500


@tracks_bp.route("/api/track/cover")
@login_required
def api_track_cover_get():
    path = request.args.get("path", "")
    if not path:
        abort(400)
    _assert_in_music_dir(path)
    # Cache on the file hash (size:mtime) so thumbnail grids don't re-extract
    # embedded art on every visit, while cover edits still bust the cache.
    size = _cover_size()
    try:
        file_hash = get_file_hash(path)
    except OSError:
        abort(404)
    etag = f'"{file_hash}:{size or "full"}"'
    if request.headers.get("If-None-Match") == etag:
        return Response(status=304, headers={"Cache-Control": _COVER_CACHE, "ETag": etag})
    # Embedded art, else a cover/folder/front image beside the file.
    return _cover_response(
        covers.cover_for(state().config, [{"file_path": path, "file_hash": file_hash}], size,
                         wait=True), etag)


_COVER_CACHE = "private, max-age=86400"
# The sizes covers are kept in: ?size= gets the next one up, so the disk cache
# holds a few versions of each image rather than one per pixel count.
_COVER_SIZES = (96, 192, 320, 640, 1200)


def _cover_size() -> int | None:
    """?size=<px, long edge>; without it the original image is served."""
    size = request.args.get("size", type=int)
    if size is None or size <= 0:
        return None
    return next((s for s in _COVER_SIZES if s >= size), _COVER_SIZES[-1])


def _cover_response(cover, etag: str) -> Response:
    if cover is None:
        abort(404)
    # Not the final rendering (see covers.Cover): make the browser ask again.
    headers = ({"Cache-Control": _COVER_CACHE, "ETag": etag} if cover.final
               else {"Cache-Control": "private, no-cache"})
    return Response(cover.data, mimetype=cover.mime, headers=headers)


_ARTIST_IMG_NAMES = ("artist.jpg", "artist.jpeg", "artist.png", "artist.webp")
_ARTIST_IMG_MISS_TTL = 86400  # retry failed online lookups daily


def _artist_image_cache(name: str) -> tuple[str, str, str, str]:
    """(cache_dir, custom_image_path, cached_image_path, miss_marker_path) for an
    artist name. ``custom`` holds an image the user explicitly chose in the UI;
    ``cached`` holds an automatic online-lookup result."""
    data_dir = os.path.dirname(state().config.get("db_path", "/data/bpm_tagger.db")) or "."
    cache_dir = os.path.join(data_dir, "artist_images")
    slug = hashlib.sha1(name.strip().lower().encode("utf-8")).hexdigest()[:16]
    return (cache_dir, os.path.join(cache_dir, slug + ".custom"),
            os.path.join(cache_dir, slug + ".img"), os.path.join(cache_dir, slug + ".miss"))


def _resolve_artist_dir(st, name: str) -> str | None:
    """The artist's own folder inside the library, or None when the layout
    doesn't have one. Only a directory that exclusively contains this artist's
    tracks qualifies, so flat or shared (compilation) layouts never get a stray
    artist.jpg written into them."""
    rows = st.db.get_artist_tracks(name)
    dirs = sorted({os.path.dirname(r["file_path"]) for r in rows if r.get("file_path")})
    if not dirs:
        return None
    try:
        common = os.path.commonpath(dirs)
    except ValueError:  # paths on different drives
        return None
    roots = [os.path.realpath(f["path"]) for f in st.db.enabled_folders()]         or [os.path.realpath(st.music_dir)]

    def inside_library(d: str) -> bool:
        rd = os.path.realpath(d)
        return any(rd != r and rd.startswith(r + os.sep) for r in roots)

    def exclusive(d: str) -> bool:
        for t in st.db.get_tracks_under(os.path.join(d, "")):
            owner = t.get("album_artist") or t.get("artist") or ""
            if owner != name and (t.get("artist") or "") != name:
                return False
        return True

    # For a single-album artist ({Artist}/{Album}/…) commonpath is the album
    # dir — prefer its parent (the artist dir) when that's still safe.
    for candidate in (os.path.dirname(common), common):
        if candidate and inside_library(candidate) and os.path.isdir(candidate) \
                and exclusive(candidate):
            return candidate
    return None


def _save_artist_image_to_library(st, name: str, image: bytes) -> str | None:
    """Write an artist image as artist.jpg in the artist's own folder
    (Navidrome's convention), when ``artist_images_to_library`` is on and the
    layout has a folder dedicated to the artist. Returns the saved path."""
    if not st.config.get("artist_images_to_library") or not image:
        return None
    target_dir = _resolve_artist_dir(st, name)
    if not target_dir:
        return None
    path = os.path.join(target_dir, "artist.jpg")
    try:
        with open(path, "wb") as f:
            f.write(image)
        log.info("Artist image saved to library: %s", path)
        return path
    except OSError as exc:
        log.warning("Could not save artist.jpg for %s: %s", name, exc)
        return None


def local_artist_photo(name: str) -> str | None:
    """The artist image already on disk, best first: the user's own pick, an
    ``artist.<ext>`` in a track's folder or its parent, an earlier download."""
    _dir, custom, cached, _miss = _artist_image_cache(name)
    if os.path.isfile(custom):
        return custom
    folders: dict[str, None] = {}
    for file_path in state().db.get_artist_paths(name):
        track_dir = os.path.dirname(file_path)
        folders.update({track_dir: None, os.path.dirname(track_dir): None})
    for folder in filter(None, folders):
        for fname in _ARTIST_IMG_NAMES:
            p = os.path.join(folder, fname)
            if os.path.isfile(p):
                return p
    return cached if os.path.isfile(cached) else None


def _send_artist_image(path: str) -> Response:
    size = _cover_size()
    etag = f'"{get_file_hash(path)}:{size or "full"}"'
    if request.headers.get("If-None-Match") == etag:
        return Response(status=304, headers={"Cache-Control": _COVER_CACHE, "ETag": etag})
    return _cover_response(covers.image_file(state().config, path, size, wait=True), etag)


@tracks_bp.route("/api/artist/image")
@login_required
def api_artist_image():
    """Artist image, resolved in privacy-preserving order: a user-chosen custom
    image (set via the image picker) → an ``artist.jpg`` beside the artist's
    files (Navidrome convention) → the on-disk cache → an online Deezer lookup
    (opt-in via ``fetch_artist_images``), cached to disk so each artist is
    fetched at most once a day. 404 lets the client fall back to album art."""
    st = state()
    name = request.args.get("name", "").strip()
    if not name:
        abort(400)

    photo = local_artist_photo(name)
    if photo:
        return _send_artist_image(photo)

    # Online lookup — only when the user opted in, and not re-tried while a
    # recent miss marker exists (protects Deezer and page loads alike).
    if not st.config.get("fetch_artist_images"):
        abort(404)
    cache_dir, _custom, cached, miss = _artist_image_cache(name)
    if os.path.isfile(miss) and time.time() - os.path.getmtime(miss) < _ARTIST_IMG_MISS_TTL:
        abort(404)
    os.makedirs(cache_dir, exist_ok=True)
    try:
        deezer_limiter.acquire()  # stay under Deezer's public 50 req / 5 s quota
        resp = requests.get("https://api.deezer.com/search/artist",
                            params={"q": name, "limit": 1}, timeout=8)
        resp.raise_for_status()
        hits = resp.json().get("data") or []
        hit = hits[0] if hits else {}
        url = hit.get("picture_xl") or hit.get("picture_big") or ""
        # Only accept an exact (caseless) name match — a wrong artist's photo
        # is worse than the album-art fallback. Deezer's placeholder images
        # live under /artist//, which also signals "no real picture".
        if url and "/artist//" not in url and hit.get("name", "").strip().lower() == name.lower():
            # Deezer CDN art is a direct static asset — never follow a redirect,
            # which could point off-CDN to a private/LAN address (SSRF hardening).
            img = requests.get(url, timeout=10, allow_redirects=False)
            img.raise_for_status()
            # Optionally file it as artist.jpg beside the artist's music
            # (Navidrome sees it too, and local_artist_photo finds it from then on).
            saved = _save_artist_image_to_library(st, name, img.content)
            if saved:
                return _send_artist_image(saved)
            with open(cached, "wb") as f:
                f.write(img.content)
            return _send_artist_image(cached)
    except Exception as exc:
        log.debug("Artist image lookup failed for %s: %s", name, exc)
    with open(miss, "wb"):
        pass
    abort(404)


@tracks_bp.route("/api/track/cover", methods=["PUT"])
@login_required
def api_track_cover_put():
    _check_csrf()
    st = state()
    path = request.args.get("path", "")
    if not path:
        return jsonify(ok=False, error="path required"), 400
    _assert_in_music_dir(path)
    if not st.db.get_track(path):
        return jsonify(ok=False, error="not found"), 404
    image = request.get_data()
    if not image:
        return jsonify(ok=False, error="empty body"), 400
    try:
        image = resize_cover(image)  # normalize to <=1200px (JPEG if re-encoded)
        # MIME sniffed from the actual bytes
        embed_cover(path, image, preserve_mtime=st.preserve_mtime)
        st.db.refresh_track_hash(path, get_file_hash(path))  # hash only; keep tags
        st.db.set_has_cover([path], 1)
        return jsonify(ok=True)
    except Exception as exc:
        return jsonify(ok=False, error=str(exc)), 500


def _library_filter(args, account=None):
    """?library=mine — only the session's own library (step 5), or with an
    account picked (admin), that account's. Everything else (or an account whose
    library is the whole pool) means no restriction."""
    if str(args.get("library", "")).lower() != "mine":
        return None
    if account:
        return state().db.library_scope(account)
    from ..state import request_scope
    return request_scope()


def _parse_folder(args):
    """?folder=<id> — the Library page's folder filter (step 3)."""
    raw = str(args.get("folder", "")).strip()
    return int(raw) if raw.isdigit() else None


@tracks_bp.route("/api/tracks")
@login_required
def api_tracks():
    st = state()
    q = request.args.get("q", "").strip()
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (ValueError, TypeError):
        page = 1
    try:
        per_page = int(request.args.get("per_page", 50))
        if per_page not in (10, 50, 100):
            per_page = 50
    except (ValueError, TypeError):
        per_page = 50
    # Curation filters (tagging review, locks, scan problems, ISRCs, deleted rows)
    # are admin tools; other roles get the plain library.
    opts = _filter_opts(request.args)
    filter_by = opts["filter"]
    sort = _parse_sort(request.args)
    bpm_target, bpm_tol = _parse_bpm_filter(request.args)
    cadence = request.args.get("bpm_cadence") in ("1", "true", "yes")
    rows, total = st.db.get_tracks_page(q, per_page, (page - 1) * per_page,
                                        bpm_target=bpm_target, bpm_tol=bpm_tol,
                                        bpm_cadence=cadence, sort=sort,
                                        folder_id=_parse_folder(request.args),
                                        scope=_library_filter(request.args, opts["owner"]),
                                        **opts, **_parse_facets(request.args))
    rows = [_expose_decode_warnings(r) for r in rows]
    if session.get("role") in ("member", "admin"):
        # Step 5: members and the admin browse the whole pool; mark what is in
        # their own library.
        from ..state import request_scope
        mine = st.db.visible_among(request_scope(), [r["file_path"] for r in rows])
        for r in rows:
            r["in_library"] = r["file_path"] in mine
    if session.get("role") == "member":
        # Step 8: play counts pulled from their own Navidrome user, when linked.
        counts = st.db.owner_play_counts(session_owner(), [r["file_path"] for r in rows])
        for r in rows:
            if r["file_path"] in counts:
                r["play_count"] = counts[r["file_path"]]
    pages = max(1, (total + per_page - 1) // per_page)
    stats = st.db.get_stats()
    return jsonify(tracks=rows, total=total, page=page, pages=pages, per_page=per_page,
                   filter=filter_by, sort=sort,
                   all_count=stats.get("total", 0),
                   review_count=stats.get("needs_review", 0),
                   locked_count=stats.get("locked", 0),
                   deleted_count=stats.get("deleted", 0),
                   no_isrc_count=stats.get("missing_isrc", 0),
                   starred_count=stats.get("starred", 0),
                   disliked_count=stats.get("disliked", 0),
                   unplaylisted_count=stats.get("unplaylisted", 0),
                   problems_count=stats.get("decode_problems", 0),
                   orphan_count=st.db.count_orphans() if session.get("role") == "admin" else 0,
                   # {no_art: n, no_lyrics: n, …}: the library-health filters' counts.
                   health_counts={k: v for k, v in stats.get("health", {}).items()
                                  if (session.get("role") == "admin" or k not in ADMIN_TRACK_FILTERS)
                                  # Counted for the admin's marks, not the account's.
                                  and not (opts["owner"] and k in OWNER_FILTERS)})


@tracks_bp.route("/api/library/facets")
@login_required
def api_library_facets():
    """Genres and decades in the library, for the Library page's filter menus."""
    st = state()
    return jsonify(genres=st.db.list_genres(), decades=st.db.list_decades())


@tracks_bp.route("/api/tracks/paths")
@login_required
def api_track_paths():
    """Ordered path list for the current filter — used by the player's Play All /
    Shuffle so the queue matches the library view (capped in the DB layer)."""
    st = state()
    q = request.args.get("q", "").strip()
    opts = _filter_opts(request.args)
    bpm_target, bpm_tol = _parse_bpm_filter(request.args)
    cadence = request.args.get("bpm_cadence") in ("1", "true", "yes")
    rows = st.db.get_track_paths(q, bpm_target=bpm_target, bpm_tol=bpm_tol,
                                 bpm_cadence=cadence, sort=_parse_sort(request.args),
                                 folder_id=_parse_folder(request.args),
                                 scope=_library_filter(request.args, opts["owner"]),
                                 **opts, **_parse_facets(request.args))
    return jsonify(tracks=rows, count=len(rows))
