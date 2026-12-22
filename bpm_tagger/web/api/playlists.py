"""Playlist endpoints (§3): list/add/patch/delete, tracks (have|missing|queued),
manual sync."""

import hashlib
import io
import logging
import os
import re
import threading
from datetime import datetime, timedelta, timezone

from flask import Blueprint, Response, abort, jsonify, request, send_file, session

from ...activity import track as track_activity
from ...tagging import read_cover
from .. import playlist_access as access
from ..auth import _check_csrf, login_required, session_owner
from ..prefs import prefs
from ..state import _assert_in_music_dir, playlist_scope, state
from .images import _image_from_request
from .run import _presets, _run_settings, preset_counts


log = logging.getLogger(__name__)

playlists_bp = Blueprint("api_playlists", __name__)

# Ceiling on a single bulk add. Comfortably above any run queue, low enough that
# one request can't be turned into an unbounded write.
_MAX_BULK_PATHS = 500

# Stats strip: BPM bucket width (matches the Stats page's library-wide histogram,
# BPMDatabase.get_bpm_distribution) and how many most-played tracks to name.
_BPM_BUCKET = 5
_TOP_PLAYED = 3


# ── who may see / edit (step 6, D5) ──────────────────────────────────────────
# Endpoints that change a playlist: the owner (or the admin) only. Every other
# endpoint with a <pid> needs the playlist to be visible to the session.
_WRITE = {"patch_playlist", "delete_playlist", "add_local_track", "import_into_local",
          "reorder_local_playlist", "remove_local_track", "set_playlist_cover",
          "delete_playlist_cover", "sync_playlist"}


def _allowed_playlists():
    """A playlist-scoped kiosk player's playlist ids, else None."""
    # Read from the session: this runs before login_required sets g.player.
    pid = session.get("player_id")
    if session.get("role") != "player" or pid is None:
        return None
    p = state().db.get_player(pid)
    if p is None or p.get("full_access"):
        return None
    return sorted(state().db.playlist_ids_for_player(pid))


@playlists_bp.before_request
def _playlist_access_guard():
    if session.get("role") == "admin":
        return None
    pid = (request.view_args or {}).get("pid")
    if pid is None:
        return None
    pl = state().db.get_playlist(pid)
    if pl is None:
        return None                       # the handler answers 404
    owner = session_owner()
    if not access.can_see(pl, owner, _allowed_playlists()):
        return jsonify(error="not_found"), 404
    if (request.endpoint or "").split(".")[-1] in _WRITE and not access.can_edit(pl, owner):
        return jsonify(error="Only the playlist's owner can change it."), 403
    return None


def _annotated(pl):
    """``mine`` / ``editable`` / ``owner_name`` / ``shared`` for this session."""
    if not pl:
        return pl
    return access.annotate(pl, session_owner(), access.owner_names(state().db))


def _viewer_rows(rows: list[dict], key: str) -> list[dict]:
    """Drop entries outside the viewer's library (a shared playlist never leaks
    tracks): rows without a library file (missing) stay."""
    # The admin curates every playlist, so sees every entry whatever their own
    # library holds.
    scope = playlist_scope()
    if scope is None:
        return rows
    mine = state().db.visible_among(scope, [r[key] for r in rows if r.get(key)])
    return [r for r in rows if not r.get(key) or r[key] in mine]


@playlists_bp.route("/api/playlists", methods=["GET"])
@login_required
def list_playlists():
    db = state().db
    owner = session_owner()
    names = access.owner_names(db)
    allowed = _allowed_playlists() if session.get("role") != "admin" else None
    return jsonify(playlists=[access.annotate(p, owner, names) for p in db.list_playlists()
                              if access.can_see(p, owner, allowed)])


@playlists_bp.route("/api/playlists", methods=["POST"])
@login_required
def add_playlist():
    _check_csrf()
    data = request.get_json(force=True, silent=True) or {}
    source = str(data.get("source") or "local").lower()
    if session.get("role") != "admin":
        # Members create their own Local and smart playlists (private until shared).
        if session.get("role") != "member" or source not in ("local", "smart"):
            return jsonify(error="Forbidden."), 403
    if source == "navidrome":
        return _add_navidrome_playlist(data)
    if source == "local":
        return _add_local_playlist(data)
    if source == "smart":
        return _add_smart_playlist(data)
    return jsonify(error="Unsupported playlist source."), 400


# ── Smart playlists (a saved Library filter; see db/playlists.py) ─────────────

SMART_FRESH = timedelta(minutes=5)      # opening one older than this refreshes it
SMART_EVERY_S = 15 * 60                 # and every one refreshes this often


def _smart_rule(raw) -> tuple[dict | None, str | None]:
    """The Library view a smart playlist keeps, checked: (rule, None) or (None, error).
    Admin-only filters are dropped for members, and only the admin may read as
    another account."""
    from ...db.tracks import STALE_CHOICES, split_filters, valid_owner
    from .tracks import ADMIN_TRACK_FILTERS
    if not isinstance(raw, dict):
        return None, "A smart playlist needs a rule."
    admin = session.get("role") == "admin"
    filters = [f for f in split_filters(raw.get("filter"))
               if admin or f not in ADMIN_TRACK_FILTERS]
    rule: dict = {"filter": ",".join(filters)}
    for key in ("q", "genre", "sort"):
        value = str(raw.get(key) or "").strip()[:200]
        if value:
            rule[key] = value
    if str(raw.get("decade") or "").isdigit():
        rule["decade"] = int(raw["decade"]) // 10 * 10
    try:
        if raw.get("bpm") not in (None, ""):
            rule["bpm"] = float(raw["bpm"])
            rule["tol"] = max(0.5, min(50.0, float(raw.get("tol") or 5)))
            rule["cadence"] = bool(raw.get("cadence"))
        if raw.get("limit") not in (None, ""):
            rule["limit"] = max(1, min(5000, int(raw["limit"])))
    except (TypeError, ValueError):
        return None, "BPM, tolerance and limit must be numbers."
    if raw.get("library") == "mine":
        rule["library"] = "mine"
    if int(raw.get("stale_days") or 0) in STALE_CHOICES:
        rule["stale_days"] = int(raw["stale_days"])
    account = raw.get("account")
    if admin and account and valid_owner(account):
        rule["account"] = account
    if not (rule["filter"] or len(rule) > 1):
        return None, "Pick at least one filter for a smart playlist."
    return rule, None


def _add_smart_playlist(data):
    name = str(data.get("name") or "").strip()
    if not name:
        return jsonify(error="A playlist name is required."), 400
    rule, err = _smart_rule(data.get("rule"))
    if err:
        return jsonify(error=err), 400
    db = state().db
    owner = session_owner()
    row_id = db.add_smart_playlist(name[:200], rule, owner=None if owner == "admin" else owner,
                                   shared=bool(data.get("shared")))
    return jsonify(ok=True, playlist=_annotated(db.get_playlist(row_id, with_counts=True)))


def _refresh_if_stale(db, pl: dict) -> None:
    if pl.get("source") != "smart":
        return
    try:
        last = datetime.fromisoformat(pl.get("last_synced_at") or "")
    except ValueError:
        last = None
    if last is None or datetime.now(timezone.utc) - last > SMART_FRESH:
        db.refresh_smart_playlist(pl["id"])


_refresher_started = threading.Event()


def start_smart_refresher(db) -> None:
    """Keep every smart playlist current, so Run, Listen and Subsonic apps (which
    read the stored tracks) follow new scans and marks without anyone opening it."""
    if _refresher_started.is_set():
        return
    _refresher_started.set()

    def loop():
        while True:
            for pid in db.smart_playlist_ids():
                try:
                    db.refresh_smart_playlist(pid)
                except Exception as exc:        # never let the loop die
                    log.warning("Smart playlist %s refresh failed: %s", pid, exc)
            threading.Event().wait(SMART_EVERY_S)

    threading.Thread(target=loop, daemon=True, name="SmartPlaylists").start()


def _add_local_playlist(data):
    """Create an empty Local playlist. Local is authored
    in-app by adding library tracks (see add_local_track), never synced from a source."""
    name = str(data.get("name") or "").strip()
    if not name:
        return jsonify(error="A playlist name is required."), 400
    db = state().db
    owner = session_owner()
    row_id = db.add_local_playlist(name, owner=None if owner == "admin" else owner,
                                   shared=bool(data.get("shared")))
    return jsonify(ok=True, playlist=db.get_playlist(row_id))


def _add_navidrome_playlist(data):
    from ...integrations.navidrome_playlists import navidrome_configured, sync_navidrome_playlist
    cfg = state().config
    if not navidrome_configured(cfg):
        return jsonify(error="navidrome_not_configured"), 400
    nid = str(data.get("navidrome_id") or data.get("id") or "").strip()
    if not nid:
        return jsonify(error="A Navidrome playlist id is required."), 400
    db = state().db
    row_id = db.add_navidrome_playlist(nid, str(data.get("name") or ""))
    try:
        sync_navidrome_playlist(db, cfg, row_id)
    except Exception as exc:
        log.warning("Navidrome playlist add/sync failed: %s", exc)
        return jsonify(error=str(exc)), 400
    return jsonify(ok=True, playlist=db.get_playlist(row_id))


@playlists_bp.route("/api/navidrome/playlists")
@login_required
def navidrome_my_playlists():
    """Importable Navidrome playlists (the configured user's own + public),
    flagged with watched state."""
    from ...integrations.navidrome_playlists import list_navidrome_playlists, navidrome_configured
    cfg = state().config
    if not navidrome_configured(cfg):
        return jsonify(error="navidrome_not_configured"), 400
    try:
        playlists = list_navidrome_playlists(cfg)
    except Exception as exc:
        log.warning("Navidrome playlist listing failed: %s", exc)
        return jsonify(error=str(exc)), 400
    watched = {p.get("navidrome_id") for p in state().db.list_playlists()
               if p.get("source") == "navidrome"}
    for p in playlists:
        p["watched"] = p["navidrome_id"] in watched
    return jsonify(playlists=playlists)


@playlists_bp.route("/api/playlists/<int:pid>", methods=["PATCH"])
@login_required
def patch_playlist(pid):
    """Update a playlist's user-editable fields. Any subset of enabled / name /
    description / pinned.

    Renaming is Local-only: a synced source rewrites `name` on every sync, so a
    renamed mirror would silently revert — better to refuse than to lie. The
    description and pinned flag are never touched by sync, so they're editable on
    any source."""
    _check_csrf()
    db = state().db
    pl = db.get_playlist(pid)
    if not pl:
        return jsonify(error="not_found"), 404
    data = request.get_json(force=True, silent=True) or {}

    meta = {}
    if "rule" in data:
        if pl.get("source") != "smart":
            return jsonify(error="Only smart playlists have a rule."), 400
        rule, err = _smart_rule(data["rule"])
        if err:
            return jsonify(error=err), 400
        db.set_playlist_rule(pid, rule)
    if "name" in data:
        if pl.get("source") not in ("local", "smart"):
            return jsonify(error="Only local playlists can be renamed — a synced "
                                 "playlist takes its name from its source."), 400
        name = str(data["name"] or "").strip()
        if not name:
            return jsonify(error="A playlist name is required."), 400
        if len(name) > 200:
            return jsonify(error="That name is too long (200 characters max)."), 400
        meta["name"] = name
    if "description" in data:
        description = str(data["description"] or "").strip()
        if len(description) > 1000:
            return jsonify(error="That description is too long (1000 characters max)."), 400
        meta["description"] = description
    if "pinned" in data:
        meta["pinned"] = bool(data["pinned"])
    if "shared" in data:
        if pl.get("owner") is None:
            return jsonify(error="Global playlists are visible to everyone already."), 400
        meta["shared"] = bool(data["shared"])

    if "enabled" in data:
        db.set_playlist_enabled(pid, bool(data["enabled"]))
    if meta:
        db.update_playlist_meta(pid, **meta)
    return jsonify(ok=True, playlist=_annotated(db.get_playlist(pid, with_counts=True)))


@playlists_bp.route("/api/playlists/<int:pid>", methods=["DELETE"])
@login_required
def delete_playlist(pid):
    _check_csrf()
    state().db.delete_playlist(pid)
    return jsonify(ok=True)


@playlists_bp.route("/api/playlists/<int:pid>/tracks")
@login_required
def playlist_tracks(pid):
    db = state().db
    if not db.get_playlist(pid):
        return jsonify(error="not_found"), 404
    _refresh_if_stale(db, db.get_playlist(pid))
    status = request.args.get("status", "")
    if status not in ("", "have", "missing", "queued", "removed"):
        status = ""
    tracks = _viewer_rows(db.get_playlist_tracks(pid, status), "local_file_path")
    if not status:
        # Full detail view acknowledges the "new" badges.
        db.mark_playlist_seen(pid)
    # Enrich with coverage counts here (get_playlist alone omits them) so the detail
    # page's chips, tab list, and have-dependent header actions render. Read after
    # mark_playlist_seen so new_count reflects the just-cleared badges.
    return jsonify(playlist=_annotated(db.get_playlist(pid, with_counts=True)), tracks=tracks)


def _matched_rollup(rows: list[dict]) -> dict:
    """Roll a playlist's matched rows up into the stats strip's numbers.

    BPM is bucketed the same 5-wide way BPMDatabase.get_bpm_distribution() does,
    so the playlist's mini histogram and the Stats page's library-wide one read on
    one scale. Only tracks that actually have a BPM are bucketed, and `analyzed`
    reports how many that was — a half-analyzed playlist can't pass its histogram
    off as the whole thing."""
    runtime_ms = plays_total = analyzed = 0
    buckets: dict[int, int] = {}
    for r in rows:
        runtime_ms += int(r.get("duration_ms") or 0)
        plays_total += int(r.get("play_count") or 0)
        bpm = r.get("bpm")
        if bpm:
            analyzed += 1
            b = int(float(bpm) / _BPM_BUCKET) * _BPM_BUCKET
            buckets[b] = buckets.get(b, 0) + 1
    # Deterministic ties (count, then title, then path) so the same three tracks
    # are named on every poll rather than shuffling under the reader.
    top = sorted((r for r in rows if int(r.get("play_count") or 0) > 0),
                 key=lambda r: (-int(r["play_count"]), str(r.get("title") or ""),
                                r["file_path"]))[:_TOP_PLAYED]
    return {
        "count": len(rows),
        "runtime_ms": runtime_ms,
        "analyzed": analyzed,
        "bpm_distribution": [{"bpm": b, "count": buckets[b]} for b in sorted(buckets)],
        "plays_total": plays_total,
        "top_played": [{"path": r["file_path"], "title": r.get("title"),
                        "artist": r.get("artist"), "play_count": int(r["play_count"])}
                       for r in top],
    }


@playlists_bp.route("/api/playlists/<int:pid>/stats")
@login_required
def playlist_stats(pid):
    """Rollup over this playlist's MATCHED (library-backed) tracks: runtime, a
    5-BPM histogram, plays, per-preset runnable counts, and when it last changed.

    Its own endpoint rather than more fields on /tracks. That payload is the
    page's hot path — the whole unpaginated track list, refetched on every tab
    switch (the tab is in its query key) — while these numbers are identical on
    every tab and cost an extra run-candidate pass folded against each preset.
    Split, the strip fetches once per playlist and tab switching stays as cheap as
    it is today.

    Runnable counts come from the shared preset_counts() helper, so they're the
    same numbers the playlist cards' badges show — the cadence rule lives in
    api/run.py and is not restated here.

    Admin/guest only: deliberately absent from _PLAYER_ALLOWED (default-deny)."""
    st = state()
    pl = st.db.get_playlist(pid)
    if not pl:
        return jsonify(error="not_found"), 404
    octave, limit = _run_settings(prefs(st, session_owner()))
    presets = _presets(prefs(st, session_owner()))
    return jsonify(
        matched=_matched_rollup(_viewer_rows(st.db.get_playlist_matched_rows(pid), "file_path")),
        presets=presets,
        runnable=preset_counts(_viewer_rows(st.db.get_run_candidates(pid, owner=session_owner()),
                                            "file_path"), presets, octave, limit),
        stretch_limit_pct=limit * 100,
        octave_fold=octave,
        source=pl.get("source") or "spotify",
        last_synced_at=pl.get("last_synced_at"),
        last_change_at=st.db.get_playlist_last_change(pid),
    )


@playlists_bp.route("/api/playlists/<int:pid>/tracks", methods=["POST"])
@login_required
def add_local_track(pid):
    """Add library tracks to a Local playlist (the "Add to playlist" action). Sets
    match_status='have' directly — a local track is by definition present. Local only:
    synced sources manage their own membership. Admin-only (not in _PLAYER_ALLOWED).

    Takes either {"path": "..."} for one track (unchanged response, so existing
    callers keep working) or {"paths": [...]} to append many in order, which
    answers with the same {added, already_present, skipped_missing} counts shape
    the bulk import uses."""
    _check_csrf()
    db = state().db
    pl = db.get_playlist(pid)
    if not pl:
        return jsonify(error="not_found"), 404
    if pl.get("source") != "local":
        return jsonify(error="Only local playlists accept manual track adds."), 400
    data = request.get_json(force=True, silent=True) or {}

    if "paths" in data:
        raw = data.get("paths")
        if not isinstance(raw, list) or not all(isinstance(p, str) for p in raw):
            return jsonify(error="'paths' must be a list of track paths."), 400
        if len(raw) > _MAX_BULK_PATHS:
            return jsonify(error=f"Too many tracks at once (max {_MAX_BULK_PATHS})."), 400
        paths = [p.strip() for p in raw if p.strip()]
        for p in paths:
            _assert_in_music_dir(p)
        counts = db.add_tracks_to_local_playlist(pid, paths)
        return jsonify(ok=True, counts=counts, playlist=db.get_playlist(pid))

    path = str(data.get("path") or "").strip()
    if not path:
        return jsonify(error="A track path is required."), 400
    _assert_in_music_dir(path)
    try:
        added = db.add_track_to_local_playlist(pid, path)
    except ValueError:
        return jsonify(error="track_not_found"), 404
    return jsonify(ok=True, added=added, playlist=db.get_playlist(pid))


@playlists_bp.route("/api/playlists/<int:pid>/import", methods=["POST"])
@login_required
def import_into_local(pid):
    """Bulk-copy every library-backed track from another playlist into this Local
    playlist, skipping duplicates. The source may be any playlist (Spotify /
    Navidrome / Local); the destination must be Local. Admin-only (not in
    _PLAYER_ALLOWED). Returns per-track counts for the client toast."""
    _check_csrf()
    db = state().db
    dest = db.get_playlist(pid)
    if not dest:
        return jsonify(error="not_found"), 404
    if dest.get("source") != "local":
        return jsonify(error="Only local playlists can be imported into."), 400
    data = request.get_json(force=True, silent=True) or {}
    try:
        src_id = int(data.get("from_playlist_id"))
    except (TypeError, ValueError):
        return jsonify(error="A source playlist id is required."), 400
    if src_id == pid:
        return jsonify(error="Can't import a playlist into itself."), 400
    src = db.get_playlist(src_id)
    if not src or not access.can_see(src, session_owner(), _allowed_playlists()):
        return jsonify(error="source_not_found"), 404
    counts = db.import_playlist_tracks(pid, src_id)
    return jsonify(ok=True, counts=counts, playlist=db.get_playlist(pid))


@playlists_bp.route("/api/playlists/<int:pid>/reorder", methods=["POST"])
@login_required
def reorder_local_playlist(pid):
    """Set a Local playlist's track order from a complete list of row ids.

    One full-order endpoint rather than a per-row move: the client already knows
    the whole list, and rewriting it in a single transaction can't leave a
    half-applied order behind. Local-only — every other source takes its order
    from its next sync, which would immediately undo this."""
    _check_csrf()
    db = state().db
    pl = db.get_playlist(pid)
    if not pl:
        return jsonify(error="not_found"), 404
    if pl.get("source") != "local":
        return jsonify(error="Only local playlists can be reordered — a synced "
                             "playlist takes its order from its source."), 400
    data = request.get_json(force=True, silent=True) or {}
    order = data.get("order")
    if not isinstance(order, list):
        return jsonify(error="An 'order' list of track row ids is required."), 400
    try:
        ordered_ids = [int(v) for v in order]
    except (TypeError, ValueError):
        return jsonify(error="An 'order' list of track row ids is required."), 400
    if not db.reorder_local_playlist(pid, ordered_ids):
        return jsonify(error="This playlist changed while you were reordering it — "
                             "refresh and try again."), 400
    return jsonify(ok=True)


@playlists_bp.route("/api/playlists/<int:pid>/tracks/<int:pt_id>", methods=["DELETE"])
@login_required
def remove_local_track(pid, pt_id):
    """Remove a track from a Local playlist (explicit hard-delete, with the client
    confirming). Local only — synced sources drop tracks via their next sync."""
    _check_csrf()
    db = state().db
    pl = db.get_playlist(pid)
    if not pl:
        return jsonify(error="not_found"), 404
    if pl.get("source") != "local":
        return jsonify(error="Only local playlists support removing individual tracks."), 400
    db.remove_playlist_track(pt_id)
    return jsonify(ok=True, playlist=db.get_playlist(pid))


@playlists_bp.route("/api/playlists/<int:pid>/export.m3u")
@login_required
def export_m3u(pid):
    db = state().db
    pl = db.get_playlist(pid)
    if not pl:
        return jsonify(error="not_found"), 404
    lines = ["#EXTM3U"]
    for r in _viewer_rows(db.get_playlist_track_rows(pid), "matched_file_path"):
        if r.get("matched_file_path"):
            dur = int((r.get("duration_ms") or 0) / 1000)
            lines.append(f"#EXTINF:{dur},{r.get('artist', '')} - {r.get('title', '')}")
            lines.append(r["matched_file_path"])
    body = "\n".join(lines) + "\n"
    fname = re.sub(r'[^\w.-]+', "_", pl.get("name") or "playlist") or "playlist"
    return Response(body, mimetype="audio/x-mpegurl",
                    headers={"Content-Disposition": f'attachment; filename="{fname}.m3u"'})


# ── Playlist cover art ────────────────────────────────────────────────────────
#
# Local playlists are created with image_url = '' and would otherwise show the ♪
# placeholder forever. Two layers, neither of which writes image_url — that column
# stays the synced sources' CDN URL, so a Spotify/Navidrome mirror keeps rendering
# its own art and a sync can never clobber a cover the user chose:
#
#   1. a custom cover the user set, stored as a file next to the DB, and
#   2. failing that, an auto-collage of the playlist's own tracks' embedded art.
#
# Both are Local-only for the same reason renaming is: sync owns a mirror's art.

# Composed collages, keyed by the identity of the source covers (see
# _collage_key). A membership or artwork change yields a new key, so there are no
# stale files to invalidate — the old entry is simply never looked up again.
_collage_cache: dict[tuple, bytes] = {}
_COLLAGE_PX = 600
_COLLAGE_TILES = 4


def _playlist_cover_path(pid: int) -> tuple[str, str]:
    """(directory, file) for a playlist's custom cover. Rooted next to the DB,
    the same way the artist-image cache is."""
    data_dir = os.path.dirname(state().config.get("db_path", "/data/bpm_tagger.db")) or "."
    cache_dir = os.path.join(data_dir, "playlist_covers")
    return cache_dir, os.path.join(cache_dir, f"{pid}.jpg")


def _collage_sources(pid: int) -> list[tuple[str, bytes]]:
    """Up to four (path, cover_bytes) for a playlist's matched tracks, in position
    order. Deduped by album so a single album can't fill the whole grid, and by
    the cover bytes themselves for libraries where albums aren't tagged."""
    out: list[tuple[str, bytes]] = []
    seen_albums: set[str] = set()
    seen_covers: set[bytes] = set()
    for r in state().db.get_playlist_tracks(pid):
        if len(out) >= _COLLAGE_TILES:
            break
        if r.get("derived_status") != "have":
            continue
        path = r.get("matched_file_path")
        if not path:
            continue
        album = (r.get("local_album") or r.get("album") or "").strip().lower()
        if album and album in seen_albums:
            continue
        cover = read_cover(path)
        if not cover or not cover[0]:
            continue
        digest = hashlib.sha1(cover[0]).digest()
        if digest in seen_covers:
            continue
        seen_covers.add(digest)
        if album:
            seen_albums.add(album)
        out.append((path, cover[0]))
    return out


def _collage_key(pid: int, sources: list[tuple[str, bytes]]) -> tuple:
    """Cache/ETag identity: the playlist plus each source file's path and
    size:mtime. The stat catches an artwork edit that leaves membership alone;
    a file we can't stat degrades to the path, which still tracks membership."""
    parts = []
    for path, _ in sources:
        try:
            st_ = os.stat(path)
            parts.append((path, st_.st_size, int(st_.st_mtime)))
        except OSError:
            parts.append((path, None, None))
    return (pid, tuple(parts))


def _compose_collage(sources: list[tuple[str, bytes]]) -> bytes | None:
    """A 2x2 grid of the four covers. Needs Pillow and exactly four tiles;
    anything else (including no Pillow at all) returns None and the caller serves
    the single first cover instead."""
    if len(sources) < _COLLAGE_TILES:
        return None
    try:
        from PIL import Image

        half = _COLLAGE_PX // 2
        grid = Image.new("RGB", (_COLLAGE_PX, _COLLAGE_PX))
        for i, (_, data) in enumerate(sources[:_COLLAGE_TILES]):
            tile = Image.open(io.BytesIO(data)).convert("RGB").resize((half, half))
            grid.paste(tile, ((i % 2) * half, (i // 2) * half))
        out = io.BytesIO()
        grid.save(out, format="JPEG", quality=85)
        return out.getvalue()
    except Exception as exc:
        log.debug("Playlist collage composition skipped: %s", exc)
        return None


@playlists_bp.route("/api/playlists/<int:pid>/cover", methods=["POST", "PUT"])
@login_required
def set_playlist_cover(pid):
    """Set a Local playlist's cover — JSON {url} (fetched server-side through the
    SSRF-guarded helper) or a raw body upload. Local-only: a synced playlist's art
    belongs to its source, same rationale as renaming."""
    _check_csrf()
    pl = state().db.get_playlist(pid)
    if not pl:
        return jsonify(ok=False, error="not_found"), 404
    if pl.get("source") != "local":
        return jsonify(ok=False, error="Only local playlists can have a custom cover — "
                                       "a synced playlist takes its art from its source."), 400
    data = request.get_json(silent=True) if request.is_json else None
    image, err = _image_from_request(data)
    if not image:
        return jsonify(ok=False, error=err), 400
    cache_dir, dest = _playlist_cover_path(pid)
    os.makedirs(cache_dir, exist_ok=True)
    with open(dest, "wb") as f:
        f.write(image)
    log.info("UI: set custom cover for playlist %s", pid)
    return jsonify(ok=True)


@playlists_bp.route("/api/playlists/<int:pid>/cover", methods=["DELETE"])
@login_required
def delete_playlist_cover(pid):
    """Drop the custom cover; the playlist falls back to its auto-collage."""
    _check_csrf()
    _, dest = _playlist_cover_path(pid)
    removed = False
    try:
        if os.path.isfile(dest):
            os.remove(dest)
            removed = True
    except OSError as exc:
        return jsonify(ok=False, error=str(exc)), 500
    return jsonify(ok=True, removed=removed)


@playlists_bp.route("/api/playlists/<int:pid>/cover")
@login_required
def get_playlist_cover(pid):
    """Serve the custom cover, else an auto-collage of the playlist's own tracks.

    Non-local playlists have no custom cover and no collage — they render their
    source's image_url on the client, so this 404s and the <img> onError falls
    back to the ♪ placeholder."""
    pl = state().db.get_playlist(pid)
    if not pl:
        abort(404)
    _, custom = _playlist_cover_path(pid)
    if os.path.isfile(custom):
        return send_file(custom, mimetype="image/jpeg", conditional=True, max_age=86400)
    if pl.get("source") != "local":
        abort(404)

    sources = _collage_sources(pid)
    if not sources:
        abort(404)
    key = _collage_key(pid, sources)
    etag = f'"{hashlib.sha1(repr(key).encode("utf-8")).hexdigest()}"'
    headers = {"Cache-Control": "private, max-age=86400", "ETag": etag}
    if request.headers.get("If-None-Match") == etag:
        return Response(status=304, headers=headers)
    body = _collage_cache.get(key)
    if body is None:
        # Fewer than four covers (or no Pillow) → the first cover alone, rather
        # than a lopsided grid or nothing at all.
        body = _compose_collage(sources) or sources[0][1]
        _collage_cache[key] = body
    return Response(body, mimetype="image/jpeg", headers=headers)


@playlists_bp.route("/api/playlists/<int:pid>/sync", methods=["POST"])
@login_required
def sync_playlist(pid):
    _check_csrf()
    db = state().db
    pl = db.get_playlist(pid)
    if not pl:
        return jsonify(error="not_found"), 404
    if pl.get("source") == "local":
        return jsonify(error="Local playlists don't sync."), 400
    if pl.get("source") == "smart":
        db.refresh_smart_playlist(pid)
        return jsonify(ok=True, playlist=_annotated(db.get_playlist(pid, with_counts=True)))
    if pl.get("source") == "navidrome":
        from ...integrations.navidrome_playlists import navidrome_configured, sync_navidrome_playlist
        cfg = state().config
        if not navidrome_configured(cfg):
            return jsonify(error="navidrome_not_configured"), 400
        try:
            with track_activity("sync", "Syncing with Navidrome"):
                pl = sync_navidrome_playlist(db, cfg, pid)
        except Exception as exc:
            log.warning("Navidrome playlist sync failed: %s", exc)
            return jsonify(error=str(exc)), 400
        return jsonify(ok=True, playlist=pl)
    return jsonify(error="This playlist source no longer syncs."), 400
