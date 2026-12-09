"""Optional link to a separate Music Grabber instance: ask it for a missing track.

BPM Tagger never downloads anything itself. It sends Music Grabber a request over
its integration API (``/api/v1``, an API key with the ``request`` scope) and shows
the request's state. When Music Grabber files the track into the shared music
folder, the watcher picks it up like any other new file; once the file is in the
library, the playlist row that asked for it is linked to it.

Server to server only: the API key lives in the config (env or settings.json,
masked in the Settings API) and never reaches a browser.

A request is identified by a ``source_ref``: ``pt:<playlist_track_id>`` for a
playlist's missing row, ``dz:<deezer_track_id>`` for a catalogue track (Related
panel). Music Grabber treats the same ref as idempotent, and so does this store.
"""

import logging
import os
import time
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlsplit

import requests

log = logging.getLogger(__name__)

TIMEOUT = 10
REFRESH_AFTER_S = 15          # don't re-ask Music Grabber about one request more often
MAX_BATCH = 100               # one request call per track; keep a bulk click bounded
TERMINAL = {"done", "failed", "skipped", "cancelled", "in_library", "in_pool"}


class GrabberError(Exception):
    def __init__(self, code: str, message: str = "", http: int = 502):
        super().__init__(message or code)
        self.code, self.http = code, http


# ── config ────────────────────────────────────────────────────────────────────
def clean_url(raw) -> str:
    """An http(s) base URL without a trailing slash, or "" when it isn't one."""
    url = str(raw or "").strip().rstrip("/")
    if not url:
        return ""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    return url


def configured(config: dict) -> bool:
    return bool(clean_url(config.get("music_grabber_url")) and config.get("music_grabber_api_key"))


def public_url(config: dict) -> str:
    """Where a browser opens Music Grabber (links), which may differ from the
    internal address the server calls (e.g. a Docker service name)."""
    return clean_url(config.get("music_grabber_public_url")) or clean_url(config.get("music_grabber_url"))


# ── HTTP client ───────────────────────────────────────────────────────────────
class Client:
    def __init__(self, config: dict, session: Optional[requests.Session] = None):
        self.base = clean_url(config.get("music_grabber_url"))
        self.key = str(config.get("music_grabber_api_key") or "")
        if not (self.base and self.key):
            raise GrabberError("not_configured", "Music Grabber isn't set up", 400)
        self.http = session or requests.Session()

    def _call(self, method: str, path: str, **kw) -> dict:
        try:
            r = self.http.request(method, self.base + path, timeout=TIMEOUT,
                                  headers={"Authorization": f"Bearer {self.key}"}, **kw)
        except requests.RequestException as exc:
            log.warning("Music Grabber unreachable: %s", type(exc).__name__)
            raise GrabberError("unreachable", "Music Grabber didn't answer") from None
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code == 401:
            raise GrabberError("bad_key", "Music Grabber refused the API key", 502)
        if r.status_code == 403:
            raise GrabberError("missing_scope", "the API key needs the 'request' scope", 502)
        if r.status_code >= 400:
            raise GrabberError(str(body.get("error") or "grabber_error"),
                               str(body.get("message") or f"Music Grabber answered {r.status_code}"),
                               404 if r.status_code == 404 else 502)
        return body if isinstance(body, dict) else {}

    def request(self, payload: dict) -> dict:
        return self._call("POST", "/api/v1/requests", json=payload)

    def statuses(self, ids: list[int]) -> list[dict]:
        if not ids:
            return []
        return self._call("GET", "/api/v1/requests",
                          params={"ids": ",".join(str(i) for i in ids)}).get("requests") or []

    def check(self) -> dict:
        """Prove the URL, the key and its scope: an empty status query answers
        ``no_ids`` (400) only after the key and the 'request' scope passed."""
        try:
            self._call("GET", "/api/v1/requests")
        except GrabberError as e:
            if e.code == "no_ids":
                return {"ok": True}
            raise
        return {"ok": True}


# ── the request store (created on first use; not part of the core schema) ─────
_SCHEMA = """
CREATE TABLE IF NOT EXISTS grabber_requests (
    source_ref        TEXT PRIMARY KEY,
    request_id        INTEGER,
    status            TEXT,
    needs_choice      INTEGER DEFAULT 0,
    path              TEXT,
    error             TEXT,
    title             TEXT,
    artist            TEXT,
    playlist_track_id INTEGER,
    requested_by      TEXT,
    created_at        TEXT,
    updated_at        TEXT,
    checked_at        REAL
)"""
# Step 9 (docs/plans/users-and-libraries.md): every account that asked for a
# ref, so a finished file joins each requester's library once (``added``), even
# when a second account asked while the first request was in flight.
_REQUESTERS = """
CREATE TABLE IF NOT EXISTS grabber_requesters (
    source_ref TEXT NOT NULL,
    owner      TEXT NOT NULL,
    added      INTEGER NOT NULL DEFAULT 0,
    created_at TEXT,
    PRIMARY KEY (source_ref, owner)
)"""
_FIELDS = ("source_ref", "request_id", "status", "needs_choice", "path", "error", "title", "artist",
           "playlist_track_id", "requested_by", "created_at", "updated_at")


def _ensure(db) -> None:
    with db._connect() as conn:
        conn.execute(_SCHEMA)
        conn.execute(_REQUESTERS)
        conn.commit()


def _view(row: dict) -> dict:
    out = {k: row.get(k) for k in _FIELDS}
    out["needs_choice"] = bool(out["needs_choice"])
    out["active"] = (row.get("status") or "") not in TERMINAL
    return out


def _rows(db, refs: list[str]) -> dict:
    if not refs:
        return {}
    _ensure(db)
    with db._connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM grabber_requests WHERE source_ref IN ({','.join('?' * len(refs))})", refs).fetchall()
    return {r["source_ref"]: dict(r) for r in rows}


def _save(db, ref: str, **fields) -> None:
    now = datetime.now(timezone.utc).isoformat()
    _ensure(db)
    with db._connect() as conn:
        exists = conn.execute("SELECT 1 FROM grabber_requests WHERE source_ref=?", (ref,)).fetchone()
        fields["updated_at"] = now
        if exists:
            sets = ", ".join(f"{k}=?" for k in fields)
            conn.execute(f"UPDATE grabber_requests SET {sets} WHERE source_ref=?", (*fields.values(), ref))
        else:
            fields.setdefault("created_at", now)
            cols = ["source_ref", *fields]
            conn.execute(f"INSERT INTO grabber_requests ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                         (ref, *fields.values()))
        conn.commit()


def states(db, refs: list[str]) -> dict:
    return {ref: _view(row) for ref, row in _rows(db, refs).items()}


def _note_requester(db, ref: str, owner: Optional[str]) -> None:
    if not owner:
        return
    _ensure(db)
    with db._connect() as conn:
        conn.execute("INSERT OR IGNORE INTO grabber_requesters (source_ref, owner, created_at) VALUES (?, ?, ?)",
                     (ref, owner, datetime.now(timezone.utc).isoformat()))
        conn.commit()


def _add_for_requesters(db, ref: str, track_id: int) -> None:
    """Put a finished (or already present) song in the library of every account
    that asked for it, once: a later removal by that account sticks."""
    _ensure(db)
    with db._connect() as conn:
        owners = [r["owner"] for r in conn.execute(
            "SELECT owner FROM grabber_requesters WHERE source_ref = ? AND added = 0", (ref,)).fetchall()]
    for owner in owners:
        if owner not in ("admin", "guest") and hasattr(db, "set_library_items"):
            db.set_library_items(owner, [track_id], "added", via="request")
    if owners:
        with db._connect() as conn:
            conn.execute("UPDATE grabber_requesters SET added = 1 WHERE source_ref = ?", (ref,))
            conn.commit()


def find_in_pool(db, *, title: str = "", artist: str = "", isrc: str = "") -> Optional[dict]:
    """The song if the shared pool already holds it: same ISRC, else the same
    normalised artist and title. Hidden copies never count (their song does)."""
    if isrc:
        hits = db.find_by_isrc(isrc)
        if hits:
            return hits[0]
    if not (title and artist):
        return None
    from ..text import normalize_artist, normalize_title
    na, nt = normalize_artist(artist), normalize_title(title)
    if not (na and nt):
        return None
    for row in db.find_candidates_by_norm(na, nt):
        if row.get("norm_artist") == na and row.get("norm_title") == nt:
            return row
    return None


def take_from_pool(db, ref: str, track: dict, *, who: str, owner: Optional[str], title: str = "",
                   artist: str = "", playlist_track_id: Optional[int] = None) -> dict:
    """The pool has it: nothing is requested. The song joins the requester's
    library and a playlist row that asked for it reads as *have*."""
    _note_requester(db, ref, owner)
    _save(db, ref, request_id=None, status="in_pool", needs_choice=0, path=track["file_path"], error=None,
          title=title or track.get("title") or "", artist=artist or track.get("artist") or "",
          playlist_track_id=playlist_track_id, requested_by=who, checked_at=time.time())
    _add_for_requesters(db, ref, int(track["id"]))
    if playlist_track_id:
        db.set_playlist_track_match(int(playlist_track_id), "have", track["file_path"])
    return _view(_rows(db, [ref])[ref])


# ── operations ────────────────────────────────────────────────────────────────
def payload_for_playlist_track(pt: dict) -> dict:
    """What Music Grabber needs to find a playlist row: its ISRC when the row has
    one (exact), else title + artist (+ album, duration)."""
    out = {"title": pt.get("title") or "", "artist": pt.get("artist") or ""}
    if pt.get("album"):
        out["album"] = pt["album"]
    if isinstance(pt.get("duration_ms"), int):
        out["duration_ms"] = pt["duration_ms"]
    if pt.get("isrc"):
        out["isrc"] = pt["isrc"]
    return out


def request_track(db, config: dict, ref: str, payload: dict, *, who: str,
                  title: str = "", artist: str = "", playlist_track_id: Optional[int] = None,
                  client: Optional[Client] = None, owner: Optional[str] = None) -> dict:
    """Ask Music Grabber for one track and remember the answer under ``ref``.

    A ref that is already being fetched is not sent again; a failed one is.
    ``owner`` (``admin`` / ``player:<id>``) gets the finished song in its library."""
    _note_requester(db, ref, owner)
    prev = _rows(db, [ref]).get(ref)
    if prev and prev.get("status") in ("done", "in_pool") and prev.get("path"):
        _settle(db, config, prev)    # already here: just add it for this account
        return _view(_rows(db, [ref])[ref])
    if prev and prev.get("status") not in ("failed", "skipped", "cancelled"):
        return _view(prev)
    client = client or Client(config)
    answer = client.request({**payload, "source_ref": f"bpm-tagger:{ref}", "requested_for": who})
    result = answer.get("result")
    status = "in_library" if result == "in_library" else (answer.get("status") or "pending")
    _save(db, ref, request_id=answer.get("id"), status=status, needs_choice=0, path=None, error=None,
          title=title or payload.get("title") or "", artist=artist or payload.get("artist") or "",
          playlist_track_id=playlist_track_id, requested_by=who, checked_at=time.time())
    return _view(_rows(db, [ref])[ref])


def refresh(db, config: dict, refs: list[str], client: Optional[Client] = None, *, force: bool = False) -> dict:
    """Bring the active requests among ``refs`` up to date (one call to Music
    Grabber), link finished files to the playlist rows that asked for them, and
    return every known state."""
    rows = _rows(db, refs)
    now = time.time()
    due = {r["request_id"]: ref for ref, r in rows.items()
           if r.get("request_id") and (r.get("status") or "") not in TERMINAL
           and (force or now - float(r.get("checked_at") or 0) >= REFRESH_AFTER_S)}
    if due and configured(config):
        try:
            got = (client or Client(config)).statuses(sorted(due))
        except GrabberError as e:
            log.info("Music Grabber status refresh skipped: %s", e.code)
            got = None
        if got is not None:
            seen = set()
            for item in got:
                ref = due.get(item.get("id"))
                if not ref:
                    continue
                seen.add(ref)
                _save(db, ref, status=item.get("status") or "pending",
                      needs_choice=int(bool(item.get("needs_choice"))), path=item.get("path"),
                      error=item.get("error"), checked_at=now)
            for ref in set(due.values()) - seen:      # Music Grabber no longer has it (deleted there)
                _save(db, ref, status="failed", error="no longer in Music Grabber's queue", checked_at=now)
            rows = _rows(db, refs)
    for ref, row in rows.items():
        _settle(db, config, row)
    return states(db, refs)


def refresh_active(db, config: dict) -> int:
    """Background pass: refresh every request still in flight and settle the
    finished ones (playlist rows, requesters' libraries). Returns how many refs
    it looked at."""
    _ensure(db)
    term = sorted(TERMINAL)
    with db._connect() as conn:
        refs = [r["source_ref"] for r in conn.execute(
            "SELECT DISTINCT r.source_ref FROM grabber_requests r "
            "LEFT JOIN grabber_requesters q ON q.source_ref = r.source_ref "
            f"WHERE r.status NOT IN ({','.join('?' * len(term))}) "
            "OR (r.status = 'done' AND q.added = 0)", term).fetchall()]
    for i in range(0, len(refs), 200):
        refresh(db, config, refs[i:i + 200], force=True)
    return len(refs)


def _settle(db, config: dict, row: dict) -> None:
    """A finished request whose file the library already holds: point the
    playlist row at it (so it reads as *have* without waiting for the next
    sync) and add the song to every requester's library. A file that has since
    been linked as a copy resolves to its song."""
    if row.get("status") not in ("done", "in_pool") or not row.get("path"):
        return
    if row["status"] == "in_pool":
        full = row["path"]
    else:
        main = db.main_folder() if hasattr(db, "main_folder") else None
        root = os.path.realpath((main or {}).get("path") or config.get("music_dir") or "")
        full = os.path.realpath(os.path.join(root, row["path"]))
        if not root or os.path.commonpath([root, full]) != root:
            return
    track = db.get_track(full)
    if not track:
        return
    if track.get("status") == "deleted" and not track.get("canonical_id"):
        return                       # trashed, not a linked copy
    if row.get("playlist_track_id") and track.get("status") != "deleted":
        db.set_playlist_track_match(int(row["playlist_track_id"]), "have", full)
    _add_for_requesters(db, row["source_ref"], int(track["id"]))
