"""Ingest: put an uploaded file into the shared pool (step 10 of
docs/plans/users-and-libraries.md).

The file lands in the main folder at the path the path template gives it
(``" (2)"`` on a clash), is analysed right away (BPM, tags, loudness,
fingerprint), goes through the identity check (a strong match makes it a copy
of the existing song, or the new song if it's the better file), and joins the
library of the account it was uploaded for. The upload is first written
outside the music folders, so the watcher never sees a half-written file.
"""

import logging
import os
import shutil
import threading
import uuid
from typing import Optional

from .. import hooks, path_template

log = logging.getLogger(__name__)

DEFAULT_TEMPLATE = "{AlbumArtist}/{Album}/{TrackNo:02d} - {Title}.{ext}"
META_FIELDS = ("title", "artist", "album", "album_artist", "track_no", "disc_no", "year", "isrc")
_CHUNK = 1 << 20
_LOCK = threading.Lock()          # one analysis at a time: it is CPU-heavy


class IngestError(Exception):
    def __init__(self, code: str, message: str, http: int = 400):
        super().__init__(message)
        self.code, self.http = code, http


def resolve_owner(db, for_owner: Optional[str]) -> Optional[str]:
    """``''``/None → nobody; ``admin``; ``player:<id>``; or an account's username."""
    raw = (for_owner or "").strip()
    if not raw:
        return None
    if raw == "admin":
        return "admin"
    if raw.startswith("player:"):
        try:
            pid = int(raw.split(":", 1)[1])
        except ValueError:
            pid = None
        if pid is not None and db.get_player(pid):
            return f"player:{pid}"
    else:
        row = db.get_player_by_username(raw)
        if row:
            return f"player:{row['id']}"
    raise IngestError("unknown_owner", f"No account called {raw!r}.")


def clean_meta(form) -> dict:
    out = {}
    for k in META_FIELDS:
        v = str(form.get(k) or "").strip()[:300]
        if not v:
            continue
        if k in ("track_no", "disc_no"):
            try:
                out[k] = int(v.split("/")[0])
            except ValueError:
                continue
        else:
            out[k] = v
    return out


def _save_upload(stream, dest: str, max_bytes: int) -> int:
    size = 0
    with open(dest, "wb") as fh:
        while True:
            chunk = stream.read(_CHUNK)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                raise IngestError("too_large", f"The file is larger than {max_bytes // (1 << 20)} MB.", 413)
            fh.write(chunk)
    if size == 0:
        raise IngestError("empty", "The file is empty.")
    return size


def ingest(st, stream, filename: str, meta: dict, for_owner: Optional[str]) -> dict:
    db, config = st.db, st.config
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in set(config.get("extensions") or ()):
        raise IngestError("unsupported", f"Files of type {ext or '(none)'} aren't supported.", 415)
    owner = resolve_owner(db, for_owner)
    if st.tagger is None:
        raise IngestError("unavailable", "The scanner isn't running.", 503)
    main = db.main_folder() if hasattr(db, "main_folder") else None
    root = (main or {}).get("path") or config.get("music_dir")
    if not root or not os.path.isdir(root):
        raise IngestError("no_main_folder", "The main folder isn't available.", 503)

    from ..bpm.tags import get_file_hash, read_tags
    from ..tagging import write_track_tags
    from ..text import normalize_artist, normalize_title

    tmp_dir = os.path.join(os.path.dirname(os.path.abspath(config.get("db_path") or "bpm.db")), "ingest-tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    tmp = os.path.join(tmp_dir, uuid.uuid4().hex + ext)
    max_bytes = int(config.get("ingest_max_mb") or 300) * (1 << 20)
    try:
        _save_upload(stream, tmp, max_bytes)
        tags = read_tags(tmp)
        if meta:                      # what the uploader says wins over the file's tags
            warn = write_track_tags(tmp, meta, preserve_mtime=False)
            if warn:
                log.info("Ingest: tags not written to %s: %s", filename, warn)
        merged = {**{k: v for k, v in tags.items() if v}, **meta}
        if not (merged.get("title") and merged.get("artist")):
            raise IngestError("no_metadata", "The file needs a title and an artist (in its tags or the form).")
        rel = path_template.render(config.get("path_template") or DEFAULT_TEMPLATE, merged, ext)
        with _LOCK:
            dest = path_template.unique_path(root, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.move(tmp, dest)
            result = st.tagger.process_file(dest, force=True)
            fresh = read_tags(dest)
            fresh = {**fresh, **{k: v for k, v in meta.items() if not fresh.get(k)}}
            fresh["norm_title"] = normalize_title(fresh.get("title"))
            fresh["norm_artist"] = normalize_artist(fresh.get("artist"))
            db.update_track_tags(dest, fresh, get_file_hash(dest))
            st.tagger.link_copies()
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)

    track = db.get_track(dest) or {}
    tid = track.get("id")
    canonical = track.get("canonical_id") or tid
    if owner and owner not in ("admin", "guest") and tid:
        db.set_library_items(owner, [tid], "added", via="upload")
    try:
        hooks.library_changed(config)
    except Exception as exc:          # a rescan is never worth failing the upload
        log.warning("Ingest: rescan hook failed: %s", exc)
    rel_out = os.path.relpath(dest, root).replace("\\", "/")
    log.info("Ingested %s → %s (track %s%s)", filename, rel_out, tid,
             f", copy of {canonical}" if canonical != tid else "")
    return {"track_id": tid, "canonical_id": canonical, "linked": canonical != tid,
            "path": rel_out, "bpm": track.get("bpm"), "status": result.get("status"),
            "for_owner": owner}
