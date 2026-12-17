"""The MCP server's tools: what an assistant can read and change.

Every write goes through the same helpers the SPA's endpoints use (path checks
against the enabled music folders, ISRC validation, tag writing with the
watcher's hash refresh, the per-account rating store), and every write tool
takes ``dry_run`` to report what it would change without touching anything.
Write tools are offered only to keys with the ``mcp:write`` scope.
"""

import json
import os
import unicodedata
from pathlib import Path

from werkzeug.exceptions import HTTPException

from ...db import TRACK_SORTS, BPMDatabase
from ...db.constants import _ADMIN_RATING_SORT
from ...text import normalize_genre

# The library listing filters the SPA's Tracks page offers the admin.
FILTERS = ("review", "locked", "no_isrc", "starred", "disliked", "unrated", "problems",
           "unplaylisted", "rated1", "rated2", "rated3", "rated4", "rated5")

# missing=… → the clause that finds the gap.
MISSING = {
    "bpm": "bpm IS NULL",
    "isrc": "(isrc IS NULL OR isrc = '')",
    "genre": "(genre IS NULL OR genre = '')",
    "year": "year IS NULL",
    "album": "(album IS NULL OR album = '')",
    "artist": "(artist IS NULL OR artist = '')",
    "title": "(title IS NULL OR title = '')",
    "lyrics": "(lyrics_status IS NULL OR lyrics_status = 'not_found')",
    "loudness": "loudness_lufs IS NULL",
}

# Columns a search row carries: enough to decide, small enough to list 200.
_ROW_COLS = ("id", "file_path", "title", "artist", "album", "album_artist", "year", "genre",
             "bpm", "bpm_confidence", "detector", "status", "needs_review", "reviewed", "locked",
             "isrc", "duration_ms", "play_count")

# Internal bookkeeping a track record need not show.
_HIDDEN_COLS = ("file_hash", "tags_indexed_hash", "starred_base", "waveform_peaks", "nd_song_id")

# The fields edit_tags accepts, as the SPA's tag editor sends them.
TAG_FIELDS = ("title", "artist", "album", "album_artist", "track_no", "disc_no", "year", "isrc", "genre")

MAX_PAGE = 200
MAX_BULK = 500


class ToolError(Exception):
    """A tool's refusal, shown to the assistant as an error result."""


class Tool:
    def __init__(self, name, fn, description, properties, required=(), write=False,
                 destructive=False, idempotent=True, open_world=False):
        self.name, self.fn, self.description = name, fn, description
        self.properties, self.required, self.write = properties, tuple(required), write
        self.destructive, self.idempotent, self.open_world = destructive, idempotent, open_world

    def schema(self) -> dict:
        props = dict(self.properties)
        if self.write:
            props["dry_run"] = {"type": "boolean", "default": False,
                                "description": "Report what would change without writing anything."}
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": {"type": "object", "properties": props,
                            "required": list(self.required), "additionalProperties": False},
            "annotations": {"readOnlyHint": not self.write, "destructiveHint": self.destructive,
                            "idempotentHint": self.idempotent, "openWorldHint": self.open_world},
        }


TOOLS: dict[str, Tool] = {}


def tool(description, properties=None, required=(), **kw):
    def deco(fn):
        TOOLS[fn.__name__] = Tool(fn.__name__, fn, description, properties or {}, required, **kw)
        return fn
    return deco


def call_tool(ctx, t: Tool, args: dict):
    unknown = set(args) - set(t.properties) - ({"dry_run"} if t.write else set())
    if unknown:
        raise ToolError(f"Unknown argument(s): {', '.join(sorted(unknown))}")
    missing = [r for r in t.required if args.get(r) in (None, "")]
    if missing:
        raise ToolError(f"Missing argument(s): {', '.join(missing)}")
    return t.fn(ctx, **args)


# ── argument helpers ─────────────────────────────────────────────────────────

def _int(v, name, lo=None, hi=None, default=None):
    if v is None:
        return default
    if isinstance(v, bool):
        raise ToolError(f"{name} must be a number")
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ToolError(f"{name} must be a whole number") from None
    if (lo is not None and n < lo) or (hi is not None and n > hi):
        raise ToolError(f"{name} must be between {lo} and {hi}")
    return n


def _float(v, name, lo=None, hi=None):
    if v is None:
        return None
    if isinstance(v, bool):
        raise ToolError(f"{name} must be a number")
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ToolError(f"{name} must be a number") from None
    if (lo is not None and x < lo) or (hi is not None and x > hi):
        raise ToolError(f"{name} must be between {lo} and {hi}")
    return x


def _paths(v, name="paths") -> list[str]:
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list) or not v or not all(isinstance(p, str) and p.strip() for p in v):
        raise ToolError(f"{name} must be a non-empty list of track paths")
    if len(v) > MAX_BULK:
        raise ToolError(f"At most {MAX_BULK} tracks at once")
    return [p.strip() for p in v]


def _track_by_normalized_path(db, path: str) -> dict | None:
    want = unicodedata.normalize("NFC", path)
    prefix = ""
    for ch in path:
        if ord(ch) > 127 or ch in "%_\\":
            break
        prefix += ch
    with db._connect() as conn:
        rows = conn.execute(
            "SELECT file_path FROM tracks WHERE file_path LIKE ? ESCAPE '\\'",
            (prefix + "%",)).fetchall()
    for (fp,) in rows:
        if unicodedata.normalize("NFC", fp) == want:
            return db.get_track(fp)
    return None


def _track(ctx, path, must_exist_on_disk=False) -> dict:
    """The track at ``path`` after the SPA's own check (inside an enabled music
    folder), else a ToolError."""
    from ..state import _assert_in_pool
    if not isinstance(path, str) or not path.strip():
        raise ToolError("path is required")
    path = path.strip()
    try:
        _assert_in_pool(path)
    except HTTPException:
        raise ToolError(f"Not inside an enabled music folder: {path}") from None
    track = ctx.st.db.get_track(path)
    if not track:
        # Accented names can be stored decomposed (NFD, as macOS and some
        # taggers write them) while the caller sends them composed, or the
        # other way round. Both spell the same file.
        for form in ("NFC", "NFD"):
            alt = unicodedata.normalize(form, path)
            if alt != path and (track := ctx.st.db.get_track(alt)):
                break
        else:
            # A path can also mix the two forms (a folder written by one
            # tool, the file by another): compare normalized paths among the
            # rows sharing the path's plain-ASCII start.
            track = _track_by_normalized_path(ctx.st.db, path)
    if not track:
        raise ToolError(f"No track at {path} (paths are exact: copy them from search_tracks)")
    path = track["file_path"]
    if must_exist_on_disk and not os.path.isfile(path):
        raise ToolError(f"The file is missing on disk: {path}")
    return track


def _row(r: dict) -> dict:
    return {k: r.get(k) for k in _ROW_COLS if k in r} | (
        {"rating": r["rating"]} if "rating" in r else {})


# ── read tools ───────────────────────────────────────────────────────────────

@tool("Library overview: track counts (analysed, needing review, locked, missing ISRC…), "
      "the BPM histogram, which detector decided how many tracks, the music folders, the "
      "most common genres and the review settings (confidence threshold, BPM range).")
def library_stats(ctx):
    st, db = ctx.st, ctx.st.db
    with db._connect() as conn:
        genres = [dict(r) for r in conn.execute(
            "SELECT MIN(name) AS genre, COUNT(*) AS tracks FROM track_genres "
            "GROUP BY norm_name ORDER BY tracks DESC, genre LIMIT 50").fetchall()]
        missing = {k: conn.execute(f"SELECT COUNT(*) FROM tracks WHERE status != 'deleted' AND {sql}")
                   .fetchone()[0] for k, sql in MISSING.items()}
    return {
        "summary": db.get_stats(),
        "missing": missing,
        "bpm_distribution": db.get_bpm_distribution(),
        "detector_distribution": db.get_detector_distribution(),
        "folders": [{k: f.get(k) for k in ("id", "path", "name", "enabled", "role") if k in f}
                    for f in db.list_folders()],
        "top_genres": genres,
        "review": {"confidence_threshold": st.conf_threshold, "bpm_min": st.bpm_min, "bpm_max": st.bpm_max},
    }


@tool("Search and list tracks, newest analysed first unless sorted. Combine any filters: free "
      "text, a library filter (review = BPM needs a human; locked; no_isrc; problems = decode "
      "warnings; unplaylisted; starred; disliked; unrated; ratedN = at least N stars), a gap "
      "(missing=bpm|isrc|genre|year|album|artist|title|lyrics|loudness), artist, album, genre, "
      "folder, playlist, a BPM window and a confidence ceiling. Returns compact rows with the "
      "file path that every other tool takes.",
      {
          "query": {"type": "string", "description": "Matches path, title, artist or album."},
          "filter": {"type": "string", "enum": list(FILTERS)},
          "missing": {"type": "string", "enum": list(MISSING)},
          "artist": {"type": "string", "description": "Artist or album artist contains this."},
          "album": {"type": "string", "description": "Album contains this."},
          "genre": {"type": "string", "description": "Has this genre (exact, case-insensitive)."},
          "folder_id": {"type": "integer"},
          "playlist_id": {"type": "integer"},
          "status": {"type": "string", "enum": ["done", "pending", "error"]},
          "bpm": {"type": "number", "description": "Target BPM."},
          "bpm_tolerance": {"type": "number", "default": 5},
          "cadence": {"type": "boolean", "description": "Also match half and double time."},
          "max_confidence": {"type": "number", "description": "Only tracks whose BPM confidence is below this (0-1)."},
          "sort": {"type": "string", "enum": [k for k in TRACK_SORTS if k]},
          "limit": {"type": "integer", "default": 50, "maximum": MAX_PAGE},
          "offset": {"type": "integer", "default": 0},
      })
def search_tracks(ctx, query="", filter="", missing="", artist="", album="", genre="",
                  folder_id=None, playlist_id=None, status="", bpm=None, bpm_tolerance=5,
                  cadence=False, max_confidence=None, sort="", limit=50, offset=0):
    if filter and filter not in FILTERS:
        raise ToolError(f"filter must be one of {', '.join(FILTERS)}")
    if missing and missing not in MISSING:
        raise ToolError(f"missing must be one of {', '.join(MISSING)}")
    if sort and sort not in TRACK_SORTS:
        raise ToolError(f"sort must be one of {', '.join(k for k in TRACK_SORTS if k)}")
    if status and status not in ("done", "pending", "error"):
        raise ToolError("status must be done, pending or error")
    limit = _int(limit, "limit", 1, MAX_PAGE, 50)
    offset = _int(offset, "offset", 0, None, 0)
    target = _float(bpm, "bpm", 1, 1000)
    tol = _float(bpm_tolerance, "bpm_tolerance", 0, 100) or 0.0
    where, params = BPMDatabase._tracks_filter(str(query or "").strip(), filter or "", target, tol,
                                               bool(cadence), _int(folder_id, "folder_id"), None)
    clauses = []
    if missing:
        clauses.append(MISSING[missing])
    if artist:
        clauses.append("(artist LIKE ? OR album_artist LIKE ?)")
        params += [f"%{artist}%", f"%{artist}%"]
    if album:
        clauses.append("album LIKE ?")
        params.append(f"%{album}%")
    if genre:
        clauses.append("EXISTS (SELECT 1 FROM track_genres g WHERE g.track_id = tracks.id AND g.norm_name = ?)")
        params.append(normalize_genre(genre))
    if playlist_id is not None:
        clauses.append("EXISTS (SELECT 1 FROM playlist_tracks pt WHERE pt.playlist_id = ? "
                       "AND pt.matched_file_path = tracks.file_path AND pt.removed_at IS NULL)")
        params.append(_int(playlist_id, "playlist_id"))
    if status:
        clauses.append("status = ?")
        params.append(status)
    if max_confidence is not None:
        clauses.append("bpm_confidence < ?")
        params.append(_float(max_confidence, "max_confidence", 0, 1))
    if clauses:
        where += " AND " + " AND ".join(clauses)
    cols = ", ".join(_ROW_COLS)
    with ctx.st.db._connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM tracks {where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT {cols}, {_ADMIN_RATING_SORT} AS rating FROM tracks {where} "
            f"ORDER BY {BPMDatabase._tracks_order(sort or '')} LIMIT ? OFFSET ?",
            params + [limit, offset]).fetchall()
    return {"total": total, "offset": offset, "count": len(rows),
            "has_more": offset + len(rows) < total, "tracks": [_row(dict(r)) for r in rows]}


@tool("Everything known about one track: BPM per detector (deeprhythm/essentia/librosa) with "
      "confidence and the review/lock state, all tags (title, artist, album, year, ISRC, "
      "genres), the admin's rating and dislike, play count, lyrics and loudness state, "
      "decode warnings, audio quality, the playlists it is in and its linked copies.",
      {"path": {"type": "string", "description": "The track's file path."}}, ["path"])
def get_track(ctx, path):
    from ...bpm.tags import read_audio_quality
    db = ctx.st.db
    t = _track(ctx, path)
    path = t["file_path"]
    out = {k: v for k, v in t.items() if k not in _HIDDEN_COLS}
    out["has_waveform"] = bool(t.get("waveform_peaks"))
    try:
        out["decode_warnings"] = json.loads(t["decode_warnings"]) if t.get("decode_warnings") else []
    except (TypeError, ValueError):
        out["decode_warnings"] = []
    out["mark"] = db.get_mark(ctx.owner, path)
    with db._connect() as conn:
        out["genres"] = [r[0] for r in conn.execute(
            "SELECT name FROM track_genres WHERE track_id = ? ORDER BY name", (t["id"],)).fetchall()]
        out["playlists"] = [dict(r) for r in conn.execute(
            "SELECT DISTINCT p.id, p.name, p.source FROM playlists p JOIN playlist_tracks pt "
            "ON pt.playlist_id = p.id WHERE pt.matched_file_path = ? AND pt.removed_at IS NULL "
            "ORDER BY p.name", (path,)).fetchall()]
    cluster = db.cluster_of(t["id"]) if hasattr(db, "cluster_of") else []
    out["copies"] = [{"id": c["id"], "file_path": c["file_path"], "canonical": not c.get("canonical_id")}
                     for c in cluster if c["id"] != t["id"]]
    try:
        out["quality"] = read_audio_quality(path)
    except Exception:
        out["quality"] = None
    out["file_exists"] = os.path.isfile(path)
    return out


@tool("The playlists: id, name, source (local / navidrome / spotify), owner and track counts. "
      "Only local playlists accept tracks through add_to_playlist.")
def list_playlists(ctx):
    keep = ("id", "name", "source", "description", "owner", "shared", "pinned", "enabled",
            "track_count", "have_count", "missing_count", "last_synced_at")
    return {"playlists": [{k: p.get(k) for k in keep if k in p} for p in ctx.st.db.list_playlists()]}


@tool("A playlist's tracks in order, with whether each is in the library.",
      {"playlist_id": {"type": "integer"},
       "limit": {"type": "integer", "default": 200, "maximum": 1000}}, ["playlist_id"])
def get_playlist_tracks(ctx, playlist_id, limit=200):
    db = ctx.st.db
    pid = _int(playlist_id, "playlist_id")
    pl = db.get_playlist(pid)
    if not pl:
        raise ToolError(f"No playlist {pid}")
    rows = db.get_playlist_tracks(pid)
    limit = _int(limit, "limit", 1, 1000, 200)
    keep = ("position", "title", "artist", "match_status", "local_file_path", "bpm", "removed_at")
    return {"playlist": {"id": pl["id"], "name": pl.get("name"), "source": pl.get("source")},
            "total": len(rows), "tracks": [{k: r.get(k) for k in keep if k in r} for r in rows[:limit]]}


@tool("Possible duplicates: groups of tracks sharing artist and title (not yet resolved), and "
      "the copies already linked to a canonical track (by ISRC, fingerprint or by hand).",
      {"limit": {"type": "integer", "default": 100, "maximum": 500}})
def find_duplicates(ctx, limit=100):
    limit = _int(limit, "limit", 1, 500, 100)
    groups = ctx.st.db.get_duplicates()
    return {"groups_total": len(groups), "groups": groups[:limit],
            "linked_copies": ctx.st.db.list_linked_copies(limit)}


@tool("Look up candidate ISRCs for a track (or an artist + title) on Deezer and MusicBrainz. "
      "Read-only; set one with edit_tags.",
      {"path": {"type": "string"}, "artist": {"type": "string"}, "title": {"type": "string"}},
      open_world=True)
def lookup_isrc(ctx, path="", artist="", title=""):
    from ...integrations.isrc import gather_candidates, pick_confident
    duration = None
    if path:
        t = _track(ctx, path)
        artist, title, duration = artist or t.get("artist") or "", title or t.get("title") or "", t.get("duration_ms")
    if not (artist or title):
        raise ToolError("Give a path, or an artist and title")
    cands = gather_candidates(artist, title)
    return {"artist": artist, "title": title, "candidates": cands,
            "confident_match": pick_confident(cands, duration) if duration else None}


@tool("Look up full metadata candidates (title, artist, album, year, track number, ISRC, cover) "
      "on Deezer/MusicBrainz, by ISRC or by artist + title (defaults to the track's own tags). "
      "Read-only; apply one with edit_tags.",
      {"path": {"type": "string"}, "isrc": {"type": "string"}, "artist": {"type": "string"},
       "title": {"type": "string"}, "query": {"type": "string"}},
      open_world=True)
def lookup_metadata(ctx, path="", isrc="", artist="", title="", query=""):
    from ...integrations.metadata import gather_metadata
    from ..api.tracks import _isrc_error, _normalize_isrc
    if path:
        t = _track(ctx, path)
        if not (isrc or artist or title or query):
            isrc = t.get("isrc") or ""
            artist, title = t.get("artist") or "", t.get("title") or ""
    isrc = _normalize_isrc(isrc)
    if isrc and _isrc_error(isrc):
        raise ToolError(_isrc_error(isrc))
    if not (isrc or artist or title or query):
        raise ToolError("Give a path, an ISRC, an artist/title or a query")
    return {"candidates": gather_metadata(artist=artist, title=title, isrc=isrc, q=query)}


# ── write tools ──────────────────────────────────────────────────────────────

@tool("Set a track's BPM by hand: locks it (scans never change it again), marks it reviewed and "
      "writes the BPM tag to the file. Use for octave errors (half/double time) or a known tempo.",
      {"path": {"type": "string"}, "bpm": {"type": "number", "minimum": 20, "maximum": 400}},
      ["path", "bpm"], write=True)
def set_bpm(ctx, path, bpm, dry_run=False):
    from ..api.tracks import lock_bpm
    t = _track(ctx, path, must_exist_on_disk=True)
    value = round(_float(bpm, "bpm", 20, 400), 2)
    change = {"path": t["file_path"], "bpm": [t.get("bpm"), value], "locked": [bool(t.get("locked")), True]}
    if dry_run:
        return {"dry_run": True, **change}
    lock_bpm(ctx.st, t["file_path"], value)
    return {"ok": True, **change}


@tool("Unlock a track's BPM so the next scan may change it again.",
      {"path": {"type": "string"}}, ["path"], write=True)
def unlock_bpm(ctx, path, dry_run=False):
    t = _track(ctx, path)
    if dry_run:
        return {"dry_run": True, "path": t["file_path"], "locked": [bool(t.get("locked")), False]}
    ctx.st.db.unlock_track(t["file_path"])
    return {"ok": True, "path": t["file_path"], "locked": False}


@tool("Accept the detected BPM of one or more tracks: clears them from the review queue without "
      "locking or changing the BPM.",
      {"paths": {"type": "array", "items": {"type": "string"}, "maxItems": MAX_BULK}},
      ["paths"], write=True)
def mark_reviewed(ctx, paths, dry_run=False):
    tracks = [_track(ctx, p) for p in _paths(paths)]
    listed = [{"path": t["file_path"], "bpm": t.get("bpm"), "needs_review": bool(t.get("needs_review"))}
              for t in tracks]
    if dry_run:
        return {"dry_run": True, "tracks": listed}
    for t in tracks:
        ctx.st.db.approve_track(t["file_path"])
    return {"ok": True, "tracks": listed, "review_count": ctx.st.db.get_stats().get("needs_review", 0)}


@tool("Edit a track's tags (written to the file and the library). Only the fields given change; "
      "values can be changed but not cleared. rename_to_template also moves the file to the "
      "library's path template. Takes the same checks as the tag editor (e.g. ISRC format).",
      {"path": {"type": "string"},
       "title": {"type": "string"}, "artist": {"type": "string"}, "album": {"type": "string"},
       "album_artist": {"type": "string"}, "track_no": {"type": "integer"},
       "disc_no": {"type": "integer"}, "year": {"type": "integer"},
       "isrc": {"type": "string", "description": "12 characters, e.g. GBAYE0601498."},
       "genre": {"type": "string", "description": "Several genres separated by '; '."},
       "rename_to_template": {"type": "boolean", "default": False}},
      ["path"], write=True, idempotent=True)
def edit_tags(ctx, path, dry_run=False, rename_to_template=False, **fields):
    from ...path_template import render, unique_path
    from ..api.tracks import parse_tag_fields, write_tag_edit
    t = _track(ctx, path, must_exist_on_disk=True)
    given = {k: v for k, v in fields.items() if k in TAG_FIELDS and v is not None}
    if not given and not rename_to_template:
        raise ToolError(f"Give at least one of: {', '.join(TAG_FIELDS)}")
    blank = [k for k, v in given.items() if str(v).strip() == ""]
    if blank:
        raise ToolError(f"Tags can't be cleared here: {', '.join(blank)}")
    body = {k: t.get(k) for k in TAG_FIELDS if k != "genre"} | given
    tags, err = parse_tag_fields(body)
    if err:
        raise ToolError(err)
    changes = {k: [t.get(k), tags.get(k)] for k in TAG_FIELDS if k in tags and tags.get(k) != t.get(k)}
    if dry_run:
        out = {"dry_run": True, "path": t["file_path"], "changes": changes}
        if rename_to_template:
            ext = os.path.splitext(t["file_path"])[1].lstrip(".")
            template = ctx.st.config.get("path_template", "{AlbumArtist}/{Album}/{TrackNo:02d} - {Title}.{ext}")
            folder = ctx.st.db.folder_of_path(t["file_path"])
            root = folder["path"] if folder else ctx.st.music_dir
            out["new_path"] = unique_path(root, render(template, tags, ext), own=t["file_path"])
        return out
    # Write the file even when the library already holds these values: a
    # previous write may have reached the library but not the file (the tag
    # writer failed), and asking again is how the file catches up.
    new_path, warning = write_tag_edit(ctx.st, t["file_path"], tags, bool(rename_to_template))
    if warning:
        raise ToolError(f"The file's tags could not be written ({warning}); the library was updated.")
    return {"ok": True, "path": new_path, "moved": new_path != t["file_path"], "changes": changes}


@tool("Rate a track (1-5 stars, 0 clears) and/or set its dislike, as the admin account. A "
      "disliked track is never picked for runs, radio or shuffle. Starred means 4+ stars.",
      {"path": {"type": "string"},
       "rating": {"type": "integer", "minimum": 0, "maximum": 5},
       "disliked": {"type": "boolean"}},
      ["path"], write=True)
def rate_track(ctx, path, rating=None, disliked=None, dry_run=False):
    from ...db.ratings import normalize_rating
    t = _track(ctx, path)
    if rating is None and disliked is None:
        raise ToolError("Give a rating, disliked, or both")
    before = ctx.st.db.get_mark(ctx.owner, t["file_path"])
    new_rating = before["rating"]
    if rating is not None:
        try:
            new_rating = normalize_rating(_int(rating, "rating", 0, 5))
        except ValueError as e:
            raise ToolError(str(e)) from None
    new_disliked = before["disliked"] if disliked is None else bool(disliked)
    if dry_run:
        return {"dry_run": True, "path": t["file_path"], "before": before,
                "after": {"rating": new_rating, "disliked": new_disliked}}
    mark = before
    if rating is not None:
        mark = ctx.st.db.set_rating(ctx.owner, t["file_path"], new_rating)
    if disliked is not None:
        mark = ctx.st.db.set_owner_disliked(ctx.owner, t["file_path"], new_disliked)
    return {"ok": True, "path": t["file_path"], "before": before, "after": mark}


@tool("Add tracks to a local playlist (by id), or create a new local playlist with them "
      "(new_playlist_name). Tracks already in it are skipped.",
      {"paths": {"type": "array", "items": {"type": "string"}, "maxItems": MAX_BULK},
       "playlist_id": {"type": "integer"},
       "new_playlist_name": {"type": "string"}},
      ["paths"], write=True, idempotent=False)
def add_to_playlist(ctx, paths, playlist_id=None, new_playlist_name="", dry_run=False):
    db = ctx.st.db
    tracks = [_track(ctx, p) for p in _paths(paths)]
    name = str(new_playlist_name or "").strip()
    if (playlist_id is None) == (not name):
        raise ToolError("Give either playlist_id or new_playlist_name")
    if playlist_id is not None:
        pl = db.get_playlist(_int(playlist_id, "playlist_id"))
        if not pl:
            raise ToolError(f"No playlist {playlist_id}")
        if pl.get("source") != "local":
            raise ToolError("Only local playlists accept tracks; synced ones follow their source")
        target = {"id": pl["id"], "name": pl.get("name")}
    else:
        target = {"id": None, "name": name[:200]}
    file_paths = [t["file_path"] for t in tracks]
    if dry_run:
        return {"dry_run": True, "playlist": target, "tracks": file_paths}
    if target["id"] is None:
        target["id"] = db.add_local_playlist(target["name"], owner=None)
    counts = db.add_tracks_to_local_playlist(target["id"], file_paths)
    return {"ok": True, "playlist": target, "counts": counts}


@tool("Re-run BPM detection on one track now (all detectors), replacing its unlocked BPM. "
      "Takes a few seconds to a minute; refused while a library scan runs.",
      {"path": {"type": "string"}}, ["path"], write=True, idempotent=True)
def reanalyze_track(ctx, path, dry_run=False):
    from ...activity import track as track_activity
    st = ctx.st
    t = _track(ctx, path, must_exist_on_disk=True)
    if st.tagger is None:
        raise ToolError("Analysis is not available in this process")
    if st.progress and st.progress.is_scanning:
        raise ToolError("A library scan is running; try again when it finishes")
    if dry_run:
        return {"dry_run": True, "path": t["file_path"], "bpm": t.get("bpm"), "locked": bool(t.get("locked"))}
    with track_activity(f"reanalyze:{t['file_path']}", f"Re-analysing {Path(t['file_path']).name}"):
        result = st.tagger.process_file(t["file_path"], force=True)
    after = st.db.get_track(t["file_path"]) or {}
    return {"ok": result.get("status") != "error", "result": result, "bpm_before": t.get("bpm"),
            **{k: after.get(k) for k in ("bpm", "bpm_dr", "bpm_es", "bpm_lb", "bpm_confidence",
                                          "detector", "needs_review")}}


@tool("Fetch a track's lyrics from LRCLIB (synced when available) and save them the way the "
      "settings say (embedded or .lrc file). dry_run shows what was found without saving.",
      {"path": {"type": "string"}}, ["path"], write=True, open_world=True)
def fetch_lyrics(ctx, path, dry_run=False):
    from ...integrations.lrclib import LookupFailed
    from ...integrations.lrclib import fetch_lyrics as lrclib_fetch
    from ..api.lyrics import _apply_fetched
    st = ctx.st
    t = _track(ctx, path, must_exist_on_disk=True)
    if not (t.get("artist") and t.get("title")):
        raise ToolError("The track needs artist and title tags to look up lyrics")
    try:
        result = lrclib_fetch(t["artist"], t["title"], t.get("album") or "", t.get("duration_ms"))
    except LookupFailed as e:
        raise ToolError(f"LRCLIB didn't answer, try again later ({e})") from e
    if not result:
        if not dry_run:
            st.db.set_lyrics_state(t["file_path"], "not_found", False)
        return {"ok": False, "status": "not_found", "path": t["file_path"]}
    if dry_run:
        text = result.get("synced") or result.get("plain") or ""
        return {"dry_run": True, "path": t["file_path"], "instrumental": bool(result.get("instrumental")),
                "synced": bool(result.get("synced")), "preview": text[:400]}
    payload = _apply_fetched(st, t["file_path"], result)
    payload.pop("lyrics", None)
    return {"path": t["file_path"], **payload}
