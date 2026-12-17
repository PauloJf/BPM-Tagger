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
