"""Song identity (docs/plans/users-and-libraries.md, step 2).

* ``play_events.track_id`` ties a play to the track row, not to a path, so a
  play survives its file being renamed or moved. ``file_path`` stays as the
  history of where the file was.
* ``track_aliases(old_id -> track_id)`` keeps an id that stopped being a live
  track (a copy folded into another in step 4, a move the watcher could only see
  as delete + create) resolving to the row that replaced it. Clients keep old
  ``tr-`` ids in queues, playlists and caches.
* ``move_track_path`` is the one place an app-made move rewrites a path: the
  track row keeps its id, and the playlist matches follow it.

Core: no optional-layer imports.
"""

from datetime import datetime, timezone
from typing import Iterable, Optional

_MAX_HOPS = 16


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def create_identity_schema(conn) -> None:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(play_events)")}
    if "track_id" not in cols:
        conn.execute("ALTER TABLE play_events ADD COLUMN track_id INTEGER")
        conn.execute(
            "UPDATE play_events SET track_id = "
            "(SELECT t.id FROM tracks t WHERE t.file_path = play_events.file_path)")
    # Any writer that leaves track_id out gets it filled from the path.
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS trg_pe_track_id AFTER INSERT ON play_events
        WHEN NEW.track_id IS NULL
        BEGIN
            UPDATE play_events SET track_id =
                (SELECT t.id FROM tracks t WHERE t.file_path = NEW.file_path)
            WHERE id = NEW.id;
        END
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pe_owner_track ON play_events(owner, track_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pe_track ON play_events(track_id)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS track_aliases (
            old_id     INTEGER PRIMARY KEY,
            track_id   INTEGER NOT NULL,
            reason     TEXT,
            created_at TEXT
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_alias_target ON track_aliases(track_id)")


class IdentityMixin:

    # ── aliases ──────────────────────────────────────────────────────────────
    def add_track_alias(self, old_id: int, track_id: int, reason: str = "") -> None:
        """Make ``old_id`` resolve to ``track_id``. Aliases stay flat: anything
        that pointed at ``old_id`` now points at ``track_id`` too, and an alias
        that would point at itself is dropped."""
        old_id, track_id = int(old_id), int(track_id)
        if old_id == track_id:
            return
        with self._connect() as conn:
            conn.execute("DELETE FROM track_aliases WHERE old_id = ?", (track_id,))
            conn.execute("UPDATE track_aliases SET track_id = ? WHERE track_id = ?",
                         (track_id, old_id))
            conn.execute("INSERT OR REPLACE INTO track_aliases (old_id, track_id, reason, "
                         "created_at) VALUES (?, ?, ?, ?)", (old_id, track_id, reason, _now()))
            conn.commit()

    def remove_track_alias(self, old_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM track_aliases WHERE old_id = ?", (int(old_id),))
            conn.commit()

    def resolve_track_ids(self, ids: Iterable[int]) -> dict:
        """{requested id: current id}. Ids without an alias map to themselves."""
        out = {int(i): int(i) for i in ids}
        if not out:
            return out
        with self._connect() as conn:
            for _ in range(_MAX_HOPS):
                cur = sorted(set(out.values()))
                hop: dict = {}
                for i in range(0, len(cur), 500):
                    chunk = cur[i:i + 500]
                    hop.update(conn.execute(
                        "SELECT old_id, track_id FROM track_aliases "
                        f"WHERE old_id IN ({','.join('?' * len(chunk))})", chunk).fetchall())
                if not hop:
                    break
                out = {req: hop.get(v, v) for req, v in out.items()}
        return out

    def resolve_track_id(self, track_id: int) -> int:
        return self.resolve_track_ids([track_id])[int(track_id)]

    # ── moves ────────────────────────────────────────────────────────────────
    def move_track_path(self, old_path: str, new_path: str) -> Optional[int]:
        """Rewrite a track's path in place (same id), with its playlist matches.
        If a row already exists at ``new_path`` (the watcher saw the new file
        first), the old row is retired and aliased to it instead. Returns the
        live track id, or None when there was no row at ``old_path``."""
        with self._connect() as conn:
            live = self._move_track_path(conn, old_path, new_path)
            conn.commit()
        return live

    def _move_track_path(self, conn, old_path: str, new_path: str) -> Optional[int]:
        src = conn.execute("SELECT id FROM tracks WHERE file_path = ?", (old_path,)).fetchone()
        if src is None:
            return None
        dst = conn.execute("SELECT id FROM tracks WHERE file_path = ?", (new_path,)).fetchone()
        if dst is None:
            conn.execute("UPDATE tracks SET file_path = ? WHERE id = ?", (new_path, src[0]))
            live = src[0]
        else:
            live = dst[0]
            conn.execute("UPDATE tracks SET status = 'deleted' WHERE id = ?", (src[0],))
            conn.execute("UPDATE play_events SET track_id = ? WHERE track_id = ?", (live, src[0]))
            # Ratings follow the file; where the new row already has one, it wins.
            conn.execute("UPDATE OR IGNORE track_ratings SET track_id = ? WHERE track_id = ?",
                         (live, src[0]))
            conn.execute("DELETE FROM track_ratings WHERE track_id = ?", (src[0],))
            conn.execute("UPDATE track_aliases SET track_id = ? WHERE track_id = ?",
                         (live, src[0]))
            conn.execute("INSERT OR REPLACE INTO track_aliases (old_id, track_id, reason, "
                         "created_at) VALUES (?, ?, 'moved', ?)", (src[0], live, _now()))
        conn.execute("UPDATE playlist_tracks SET matched_file_path = ? "
                     "WHERE matched_file_path = ?", (new_path, old_path))
        return live

    def track_id_for_path(self, file_path: str) -> Optional[int]:
        with self._connect() as conn:
            row = conn.execute("SELECT id FROM tracks WHERE file_path = ?", (file_path,)).fetchone()
        return row[0] if row else None
