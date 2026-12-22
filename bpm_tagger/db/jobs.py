"""What the bulk jobs (missing lyrics, missing ISRCs) remember between runs.

* ``job_state``: one row per job, its last run (when, who started it, how it
  ended, the counts). The schedules work from this, so a restart neither resets
  the clock nor loses a run that was cut short.
* ``isrc_lookups``: tracks an ISRC lookup could not settle: ``not_found`` (no
  source knew it) or ``ambiguous`` (candidates kept for the admin to pick from).
  A row holds the artist and title that were looked up and only counts while the
  track still carries them, so correcting the tags makes it a new lookup.
"""

import json
from datetime import datetime, timezone
from typing import Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_jobs_schema(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS job_state (
            job         TEXT PRIMARY KEY,
            started_at  TEXT,
            finished_at TEXT,
            started_by  TEXT,      -- manual | schedule | api
            status      TEXT,      -- running | done | cancelled | stopped | error
            result      TEXT       -- JSON counts
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS isrc_lookups (
            track_id   INTEGER PRIMARY KEY,
            status     TEXT NOT NULL,   -- not_found | ambiguous
            checked_at TEXT NOT NULL,
            artist     TEXT,
            title      TEXT,
            candidates TEXT             -- JSON list (ambiguous only)
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS cover_lookups (
            track_id   INTEGER PRIMARY KEY,
            status     TEXT NOT NULL,   -- not_found | ambiguous
            checked_at TEXT NOT NULL,
            album      TEXT,            -- what was looked up; a tag edit makes it a new lookup
            artist     TEXT,
            candidates TEXT             -- JSON list (ambiguous only)
        )""")
    # Undo for batch changes made from the Library page (tags, BPM, covers,
    # review flags): one batch per action, one entry per changed track holding
    # what it had before. Only the newest UNDO_KEEP batches are kept.
    conn.execute("""
        CREATE TABLE IF NOT EXISTS undo_batches (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            action     TEXT NOT NULL,
            label      TEXT NOT NULL,
            created_at TEXT NOT NULL,
            status     TEXT NOT NULL DEFAULT 'open'   -- open | done | undone
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS undo_entries (
            batch_id  INTEGER NOT NULL,
            file_path TEXT NOT NULL,
            kind      TEXT NOT NULL,     -- tags | bpm | cover | review
            before    TEXT NOT NULL      -- JSON
        )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_undo_entries ON undo_entries(batch_id)")


UNDO_KEEP = 30

# A track that still needs an ISRC and has something to look up.
_NEEDS_ISRC = ("t.status != 'deleted' AND COALESCE(t.isrc, '') = '' "
               "AND COALESCE(t.title, '') != '' AND COALESCE(t.artist, '') != ''")
# Its remembered lookup, if that was made with the tags it has now.
_LOOKUP_JOIN = ("isrc_lookups l ON l.track_id = t.id "
                "AND l.artist = t.artist AND l.title = t.title")


class JobsMixin:

    # ── last run of each job ─────────────────────────────────────────────────

    def job_started(self, job: str, started_by: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO job_state (job, started_at, finished_at, started_by, status, result) "
                "VALUES (?, ?, NULL, ?, 'running', NULL) "
                "ON CONFLICT(job) DO UPDATE SET started_at = excluded.started_at, finished_at = NULL, "
                "started_by = excluded.started_by, status = 'running', result = NULL",
                (job, _now(), started_by))
            conn.commit()

    def job_finished(self, job: str, status: str, result: dict) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE job_state SET finished_at = ?, status = ?, result = ? WHERE job = ?",
                         (_now(), status, json.dumps(result), job))
            conn.commit()

    def get_job_state(self, job: str) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM job_state WHERE job = ?", (job,)).fetchone()
        if row is None:
            return None
        return {**dict(row), "result": json.loads(row["result"]) if row["result"] else None}

    # ── ISRC lookups that found no sure answer ───────────────────────────────

    def get_tracks_missing_isrc(self, limit: Optional[int] = None, retry_not_found: bool = False,
                                retry_before: Optional[str] = None) -> list[dict]:
        """Tracks with no ISRC yet, never-looked-up ones first: the bulk fill's
        work list. Tracks an earlier run could not settle are left out, unless
        ``retry_not_found`` asks for all of them or they were last checked
        before ``retry_before`` (ISO time). No title or artist: nothing to look up."""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT t.file_path, t.title, t.artist, t.duration_ms FROM tracks t "
                f"LEFT JOIN {_LOOKUP_JOIN} "
                f"WHERE {_NEEDS_ISRC} AND (l.track_id IS NULL OR ? OR l.checked_at < ?) "
                f"ORDER BY l.track_id IS NOT NULL, t.analyzed_at DESC LIMIT ?",
                (int(retry_not_found), retry_before or "", -1 if limit is None else limit)).fetchall()
        return [dict(r) for r in rows]

    def note_isrc_lookup(self, file_path: str, candidates: list[dict]) -> None:
        """Remember that a lookup gave no sure answer (no candidates = not found)."""
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO isrc_lookups (track_id, status, checked_at, artist, title, candidates) "
                "SELECT id, ?, ?, artist, title, ? FROM tracks WHERE file_path = ?",
                ("ambiguous" if candidates else "not_found", _now(),
                 json.dumps(candidates) if candidates else None, file_path))
            conn.commit()

    def isrc_lookup_counts(self) -> dict:
        """{ambiguous, not_found}: tracks still waiting on each."""
        with self._connect() as conn:
            rows = conn.execute(f"SELECT l.status, COUNT(*) FROM tracks t JOIN {_LOOKUP_JOIN} "
                                f"WHERE {_NEEDS_ISRC} GROUP BY l.status").fetchall()
        return {"ambiguous": 0, "not_found": 0, **{r[0]: r[1] for r in rows}}

    def get_ambiguous_isrcs(self, limit: int = 50, offset: int = 0) -> list[dict]:
        """Tracks with several possible ISRCs, with the candidates to pick from."""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT t.file_path, t.title, t.artist, l.checked_at, l.candidates FROM tracks t "
                f"JOIN {_LOOKUP_JOIN} WHERE {_NEEDS_ISRC} AND l.status = 'ambiguous' "
                f"ORDER BY t.artist COLLATE NOCASE, t.title COLLATE NOCASE, t.id LIMIT ? OFFSET ?",
                (limit, offset)).fetchall()
        return [{**dict(r), "candidates": json.loads(r["candidates"] or "[]")} for r in rows]

    # ── Covers the fill could not settle ─────────────────────────────────────
    #
    # Same rules as the ISRC lookups: a row only counts while the track still has
    # the album and artist that were looked up, and no artwork.

    _COVER_JOIN = ("cover_lookups c ON c.track_id = t.id AND COALESCE(c.album, '') = COALESCE(t.album, '') "
                   "AND COALESCE(c.artist, '') = COALESCE(t.album_artist, t.artist, '')")
    _NEEDS_COVER = ("t.status != 'deleted' AND t.has_cover = 0 "
                    "AND COALESCE(t.album_artist, t.artist, '') != '' "
                    "AND (COALESCE(t.album, '') != '' OR COALESCE(t.title, '') != '')")

    def get_tracks_missing_cover(self, retry_not_found: bool = False,
                                 retry_before: Optional[str] = None) -> list[dict]:
        """Tracks with no artwork (embedded or folder) and something to search
        for, never-looked-up ones first, ordered so an album's tracks are together."""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT t.file_path, t.title, t.artist, t.album, t.album_artist FROM tracks t "
                f"LEFT JOIN {self._COVER_JOIN} "
                f"WHERE {self._NEEDS_COVER} AND (c.track_id IS NULL OR ? OR c.checked_at < ?) "
                f"ORDER BY c.track_id IS NOT NULL, COALESCE(t.album_artist, t.artist) COLLATE NOCASE, "
                f"t.album COLLATE NOCASE, t.disc_no, t.track_no, t.id",
                (int(retry_not_found), retry_before or "")).fetchall()
        return [dict(r) for r in rows]

    def note_cover_lookup(self, paths: list[str], candidates: list[dict]) -> None:
        """Remember that a search gave no sure cover (no candidates = not found)."""
        status = "ambiguous" if candidates else "not_found"
        blob = json.dumps(candidates) if candidates else None
        with self._connect() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO cover_lookups (track_id, status, checked_at, album, artist, candidates) "
                "SELECT id, ?, ?, album, COALESCE(album_artist, artist), ? FROM tracks WHERE file_path = ?",
                [(status, _now(), blob, p) for p in paths])
            conn.commit()

    def forget_cover_lookups(self, paths: list[str]) -> None:
        with self._connect() as conn:
            conn.executemany(
                "DELETE FROM cover_lookups WHERE track_id = (SELECT id FROM tracks WHERE file_path = ?)",
                [(p,) for p in paths])
            conn.commit()

    def cover_lookup_counts(self) -> dict:
        """{ambiguous, not_found}: tracks still waiting on each."""
        with self._connect() as conn:
            rows = conn.execute(f"SELECT c.status, COUNT(*) FROM tracks t JOIN {self._COVER_JOIN} "
                                f"WHERE {self._NEEDS_COVER} GROUP BY c.status").fetchall()
        return {"ambiguous": 0, "not_found": 0, **{r[0]: r[1] for r in rows}}

    def get_ambiguous_covers(self, limit: int = 20) -> list[dict]:
        """Albums (or loose tracks) with several possible covers to pick from:
        [{album, artist, paths, candidates}]."""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT t.file_path, t.title, c.album, c.artist, c.candidates FROM tracks t "
                f"JOIN {self._COVER_JOIN} WHERE {self._NEEDS_COVER} AND c.status = 'ambiguous' "
                f"ORDER BY c.artist COLLATE NOCASE, c.album COLLATE NOCASE, t.id").fetchall()
        groups: dict[tuple, dict] = {}
        for r in rows:
            key = (r["artist"] or "", r["album"] or "", "" if r["album"] else r["file_path"])
            g = groups.get(key)
            if g is None:
                if len(groups) >= limit:
                    continue
                g = groups[key] = {"album": r["album"] or "", "artist": r["artist"] or "",
                                   "title": "" if r["album"] else (r["title"] or ""),
                                   "paths": [], "candidates": json.loads(r["candidates"] or "[]")}
            g["paths"].append(r["file_path"])
        return list(groups.values())

    # ── undo for batch changes ───────────────────────────────────────────────

    def undo_open(self, action: str, label: str) -> int:
        """Start a batch; drops the oldest beyond UNDO_KEEP."""
        with self._connect() as conn:
            cur = conn.execute("INSERT INTO undo_batches (action, label, created_at) VALUES (?, ?, ?)",
                               (action, label, _now()))
            old = [r[0] for r in conn.execute(
                "SELECT id FROM undo_batches ORDER BY id DESC LIMIT -1 OFFSET ?", (UNDO_KEEP,))]
            if old:
                marks = ",".join("?" * len(old))
                conn.execute(f"DELETE FROM undo_entries WHERE batch_id IN ({marks})", old)
                conn.execute(f"DELETE FROM undo_batches WHERE id IN ({marks})", old)
            conn.commit()
            return cur.lastrowid

    def undo_note(self, batch_id: int, file_path: str, kind: str, before: dict) -> None:
        with self._connect() as conn:
            conn.execute("INSERT INTO undo_entries (batch_id, file_path, kind, before) "
                         "VALUES (?, ?, ?, ?)", (batch_id, file_path, kind, json.dumps(before)))
            conn.commit()

    def undo_set_status(self, batch_id: int, status: str) -> None:
        """A finished batch that changed nothing is dropped (a scheduled run that
        found no cover must not push older batches out)."""
        with self._connect() as conn:
            conn.execute("UPDATE undo_batches SET status = ? WHERE id = ?", (status, batch_id))
            if status == "done" and not conn.execute(
                    "SELECT 1 FROM undo_entries WHERE batch_id = ? LIMIT 1", (batch_id,)).fetchone():
                conn.execute("DELETE FROM undo_batches WHERE id = ?", (batch_id,))
            conn.commit()

    def undo_close_stale(self) -> None:
        """At startup: a batch still open was cut short by a restart. What it had
        changed by then can be undone; one that changed nothing is dropped."""
        with self._connect() as conn:
            conn.execute("UPDATE undo_batches SET status = 'done' WHERE status = 'open'")
            conn.execute("DELETE FROM undo_batches WHERE id NOT IN (SELECT batch_id FROM undo_entries)")
            conn.commit()

    def undo_batches(self, limit: int = 20) -> list[dict]:
        """Newest first, with how many tracks each changed; empty batches left out."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT b.*, COUNT(e.batch_id) AS tracks FROM undo_batches b "
                "JOIN undo_entries e ON e.batch_id = b.id GROUP BY b.id "
                "ORDER BY b.id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def undo_batch(self, batch_id: int) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM undo_batches WHERE id = ?", (batch_id,)).fetchone()
        return dict(row) if row else None

    def undo_entries(self, batch_id: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT file_path, kind, before FROM undo_entries "
                                "WHERE batch_id = ? ORDER BY rowid DESC", (batch_id,)).fetchall()
        return [{**dict(r), "before": json.loads(r["before"])} for r in rows]
