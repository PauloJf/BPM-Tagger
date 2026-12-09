"""Per-account Navidrome sync state (docs/plans/users-and-libraries.md, step 8, D4).

The admin's sync keeps its existing columns (``tracks.starred_base``,
``tracks.play_count``, the admin's ``track_ratings.rating_base``). Every other
account that links its own Navidrome login gets:

* ``track_ratings.star_base`` — the star baseline of the three-way star merge
  (a star is a rating of 4 or more, so the local side is read from the rating);
* ``track_ratings.rating_base`` — already per account;
* ``nd_play_counts(owner, track_id, play_count, last_played)`` — the play counts
  pulled from that account's Navidrome user. ``tracks.play_count`` stays the
  admin's value for every existing reader.

``nd_song_id`` stays on ``tracks``: a Navidrome song id is the same for every
Navidrome user.
"""

from datetime import datetime, timezone
from typing import Optional

ADMIN = "admin"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def create_nd_sync_schema(conn) -> None:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(track_ratings)")}
    if cols and "star_base" not in cols:
        conn.execute("ALTER TABLE track_ratings ADD COLUMN star_base INTEGER")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS nd_play_counts ("
        " owner TEXT NOT NULL, track_id INTEGER NOT NULL,"
        " play_count INTEGER NOT NULL DEFAULT 0, last_played TEXT, updated_at TEXT,"
        " PRIMARY KEY (owner, track_id))")


_MATCH_COLS = ("t.file_path, t.nd_song_id, t.title, t.artist, t.album, t.duration_ms, "
               "t.isrc, t.norm_title, t.norm_artist")


class NdSyncMixin:

    def star_rows_for_sync(self, owner: str) -> list[dict]:
        """The star-sync rows for one account: ``starred`` (rating >= 4) and
        ``starred_base``. The admin's come from ``tracks`` as before."""
        if owner == ADMIN:
            return self.all_tracks_for_star_sync()
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {_MATCH_COLS}, COALESCE(r.rating, 0) >= 4 AS starred, "
                "COALESCE(r.star_base, 0) AS starred_base FROM tracks t "
                "LEFT JOIN track_ratings r ON r.track_id = t.id AND r.owner = ? "
                "WHERE t.status != 'deleted'", (owner,)).fetchall()
        return [dict(r) for r in rows]

    def set_owner_star_synced(self, owner: str, file_path: str, starred: bool,
                              nd_song_id: Optional[str] = None) -> None:
        """Write one account's reconciled star (through its rating) and advance
        its baseline. The admin's goes through ``set_star_synced``."""
        if owner == ADMIN:
            self.set_star_synced(file_path, starred, nd_song_id=nd_song_id)
            return
        self.set_owner_starred(owner, file_path, starred)
        with self._connect() as conn:
            tid = self._track_id(conn, file_path)
            if tid is None:
                return
            conn.execute(
                "INSERT INTO track_ratings (owner, track_id, rating, disliked, star_base, "
                "updated_at) VALUES (?, ?, NULL, 0, ?, ?) ON CONFLICT(owner, track_id) "
                "DO UPDATE SET star_base = excluded.star_base",
                (owner, tid, int(bool(starred)), _now()))
            if nd_song_id:
                conn.execute("UPDATE tracks SET nd_song_id = ? WHERE id = ?", (nd_song_id, tid))
            conn.commit()

    def set_owner_play_counts(self, owner: str, updates: list[tuple]) -> int:
        """Pulled play data for one account: (file_path, play_count, last_played,
        nd_song_id). The admin's merge into ``tracks`` as before; anyone else's
        go to ``nd_play_counts`` (MAX with what was there)."""
        if owner == ADMIN:
            return self.set_play_counts(updates)
        if not updates:
            return 0
        n = 0
        with self._connect() as conn:
            for path, pc, lp, sid in updates:
                tid = self._track_id(conn, path)
                if tid is None:
                    continue
                conn.execute(
                    "INSERT INTO nd_play_counts (owner, track_id, play_count, last_played, "
                    "updated_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT(owner, track_id) DO UPDATE "
                    "SET play_count = MAX(play_count, excluded.play_count), "
                    "last_played = COALESCE(excluded.last_played, last_played), "
                    "updated_at = excluded.updated_at", (owner, tid, int(pc or 0), lp, _now()))
                if sid:
                    conn.execute("UPDATE tracks SET nd_song_id = COALESCE(nd_song_id, ?) "
                                 "WHERE id = ?", (sid, tid))
                n += 1
            conn.commit()
        return n

    def owner_play_counts(self, owner: str, paths: list) -> dict:
        """{file_path: play_count} pulled for this account (non-admin only)."""
        if owner == ADMIN or not paths:
            return {}
        out: dict = {}
        with self._connect() as conn:
            for i in range(0, len(paths), 500):
                chunk = list(paths[i:i + 500])
                marks = ",".join("?" * len(chunk))
                out.update((r[0], r[1]) for r in conn.execute(
                    "SELECT t.file_path, n.play_count FROM nd_play_counts n "
                    f"JOIN tracks t ON t.id = n.track_id WHERE n.owner = ? AND t.file_path IN ({marks})",
                    [owner, *chunk]))
        return out

    def nd_play_total(self, owner: str) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COALESCE(SUM(play_count), 0) FROM nd_play_counts "
                               "WHERE owner = ?", (owner,)).fetchone()
        return int(row[0] or 0)

    def delete_nd_sync(self, owner: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM nd_play_counts WHERE owner = ?", (owner,))
            conn.commit()
