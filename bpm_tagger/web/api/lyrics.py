"""Lyrics endpoints: per-track get/fetch/save + a bulk LRCLIB fill job.

Embedded writes change the file size, so every write refreshes the DB hash
(watcher anti-loop), mirroring the cover-edit endpoints.
"""

import logging
from pathlib import Path

from flask import Blueprint, abort, jsonify, request

from ...bpm.lyrics import is_synced, read_lyrics, write_lyrics
from ...bpm.tags import get_file_hash
from ...integrations import bulk_fill
from ...integrations.lrclib import LookupFailed, fetch_lyrics
from ..auth import _check_csrf, login_required
from ..state import _assert_in_music_dir, state

log = logging.getLogger(__name__)

lyrics_bp = Blueprint("api_lyrics", __name__)


def _lyrics_result(text: str | None, source: str, status: str | None) -> dict:
    return {"lyrics": text or "", "synced": is_synced(text), "source": source,
            "status": status or ""}


@lyrics_bp.route("/api/track/lyrics")
@login_required
def api_track_lyrics_get():
    """Current lyrics for a track (embedded tag or .lrc sidecar)."""
    st = state()
    path = request.args.get("path", "")
    if not path:
        abort(400)
    _assert_in_music_dir(path)
    track = st.db.get_track(path)
    if not track:
        abort(404)
    found = read_lyrics(path)
    if found:
        text, source = found
        return jsonify(**_lyrics_result(text, source, track.get("lyrics_status")))
    return jsonify(**_lyrics_result(None, "none", track.get("lyrics_status")))


def _apply_fetched(st, path: str, result: dict) -> dict:
    """Write an LRCLIB result onto a track; returns the JSON payload for the response."""
    return bulk_fill.apply_lyrics(st.db, st.config, path, result)


@lyrics_bp.route("/api/track/lyrics/fetch", methods=["POST"])
@login_required
def api_track_lyrics_fetch():
    """Fetch lyrics for one track from LRCLIB and write them (mode from settings)."""
    _check_csrf()
    st = state()
    path = (request.get_json(force=True, silent=True) or {}).get("file_path", "")
    if not path:
        return jsonify(ok=False, error="file_path required"), 400
    _assert_in_music_dir(path)
    track = st.db.get_track(path)
    if not track:
        return jsonify(ok=False, error="not found"), 404
    if not (track.get("artist") and track.get("title")):
        return jsonify(ok=False, error="Track needs artist + title tags to look up lyrics.")
    try:
        result = fetch_lyrics(track["artist"], track["title"], track.get("album") or "",
                              track.get("duration_ms"))
    except LookupFailed:        # unknown, so the track isn't marked "not found"
        return jsonify(ok=False, error="LRCLIB didn't answer. Try again in a moment.")
    if not result:
        st.db.set_lyrics_state(path, "not_found", False)
        return jsonify(ok=False, error="No lyrics found on LRCLIB.", status="not_found")
    payload = _apply_fetched(st, path, result)
    code = 200 if payload.get("ok") else 500
    return jsonify(**payload), code


@lyrics_bp.route("/api/track/lyrics", methods=["PUT"])
@login_required
def api_track_lyrics_put():
    """Manually save (or, with empty text, remove) a track's lyrics."""
    _check_csrf()
    st = state()
    data = request.get_json(force=True, silent=True) or {}
    path = data.get("file_path", "")
    if not path:
        return jsonify(ok=False, error="file_path required"), 400
    _assert_in_music_dir(path)
    if not st.db.get_track(path):
        return jsonify(ok=False, error="not found"), 404
    text = str(data.get("lyrics") or "").strip()
    mode = st.config.get("lyrics_mode", "embed")
    if not write_lyrics(path, text, mode=mode, preserve_mtime=st.preserve_mtime):
        return jsonify(ok=False, error="lyrics write failed"), 500
    st.db.refresh_track_hash(path, get_file_hash(path))
    if text:
        st.db.set_lyrics_state(path, "embedded", is_synced(text))
    else:
        st.db.set_lyrics_state(path, None, False)
    log.info("UI: saved lyrics for %s", Path(path).name)
    return jsonify(ok=True, synced=is_synced(text))


# ── Bulk lyrics fill (background job: integrations/bulk_fill.py) ─────────────

@lyrics_bp.route("/api/lyrics/fill/start", methods=["POST"])
@login_required
def api_lyrics_fill_start():
    _check_csrf()
    st = state()
    retry = bool((request.get_json(force=True, silent=True) or {}).get("retry_not_found"))
    if not bulk_fill.LYRICS.start(st.db, st.config, retry_not_found=retry):
        return jsonify(ok=False, error="already_running"), 409
    return jsonify(ok=True)


@lyrics_bp.route("/api/lyrics/fill/cancel", methods=["POST"])
@login_required
def api_lyrics_fill_cancel():
    _check_csrf()
    bulk_fill.LYRICS.cancel()
    return jsonify(ok=True)


@lyrics_bp.route("/api/lyrics/fill/status")
@login_required
def api_lyrics_fill_status():
    s = bulk_fill.LYRICS.snapshot()
    return jsonify({k: s[k] for k in ("running", "total", "done", "filled", "not_found", "failed")})
