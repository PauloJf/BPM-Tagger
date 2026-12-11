"""Per-account libraries (docs/plans/users-and-libraries.md, step 5).

An account's library is **rules plus exceptions**::

    library_rules(owner, kind, ref)         kind: all | folder | playlist
    library_items(owner, track_id, state, added_at, via)
                                            state: added | removed

    visible(owner) = (rules ∪ added items) − removed items, canonical rows only

The admin is an account like the others here: their library starts as ``all``
(so nothing changes until they narrow it) and the Library page's "My library"
view, Run, Listen, Similar and Subsonic follow it. The admin's *tools* (the
Library page's default "All music" view, Duplicates, playlists' entries, stats)
still work on the whole pool. Existing accounts are migrated once so they see
exactly what they saw before: members and full-access players get ``all``, a
playlist-scoped player one ``playlist`` rule per assigned playlist.

``LibraryScope`` is the per-request object every scoped query takes; it renders
as one ``AND <col> IN (…)`` clause. ``library_scope(owner)`` returns ``None``
when the account sees the whole pool (an ``all`` rule and nothing removed), so
the common case costs nothing.

Plain SQL, stdlib only.
"""

from datetime import datetime, timezone
from typing import Iterable, Optional

KINDS = ("all", "folder", "playlist")
VIAS = ("manual", "request", "upload", "import", "dedup")
ADMIN = "admin"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def create_library_schema(conn) -> None:
    existed = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' "
                           "AND name = 'library_rules'").fetchone()
    conn.execute("""CREATE TABLE IF NOT EXISTS library_rules (
        owner TEXT NOT NULL, kind TEXT NOT NULL, ref INTEGER NOT NULL DEFAULT 0,
        created_at TEXT, PRIMARY KEY (owner, kind, ref))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS library_items (
        owner TEXT NOT NULL, track_id INTEGER NOT NULL, state TEXT NOT NULL,
        added_at TEXT, via TEXT NOT NULL DEFAULT 'manual',
        PRIMARY KEY (owner, track_id))""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_library_items_track ON library_items(track_id)")
    # Member playlists (step 6, D5): owner NULL = global; shared 0 = private.
    pcols = {r[1] for r in conn.execute("PRAGMA table_info(playlists)")}
    if pcols and "owner" not in pcols:
        conn.execute("ALTER TABLE playlists ADD COLUMN owner TEXT")
    if pcols and "shared" not in pcols:
        conn.execute("ALTER TABLE playlists ADD COLUMN shared INTEGER NOT NULL DEFAULT 0")
    if not existed:
        _migrate_accounts(conn)


def _migrate_accounts(conn) -> None:
    """Every existing account keeps exactly what it saw before."""
    now = _now()
    conn.execute("INSERT OR IGNORE INTO library_rules VALUES (?, 'all', 0, ?)", (ADMIN, now))
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' "
                        "AND name = 'players'").fetchone():
        return
    for p in conn.execute("SELECT id, full_access, role FROM players").fetchall():
        owner = f"player:{p[0]}"
        if p[1] or p[2] == "member":
            conn.execute("INSERT OR IGNORE INTO library_rules VALUES (?, 'all', 0, ?)", (owner, now))
            continue
        for (pid,) in conn.execute("SELECT playlist_id FROM player_playlists WHERE player_id = ?",
                                   (p[0],)).fetchall():
            conn.execute("INSERT OR IGNORE INTO library_rules VALUES (?, 'playlist', ?, ?)",
                         (owner, pid, now))


# A song is *orphaned* when no account (player or member) has it in its library:
# none of its rules reach it and none added it, or every account that would see it
# removed it. The admin's own library doesn't count: it starts as the whole pool,
# so counting it would leave nothing to find. Copies (rows with a
# canonical_id) are never listed: their song is. Written against ``tracks`` so it
# drops into the Tracks page's filter (``filter=orphan``).
ORPHAN_SQL = (
    "tracks.canonical_id IS NULL AND NOT EXISTS (SELECT 1 FROM players op WHERE "
    "NOT EXISTS (SELECT 1 FROM library_items li WHERE li.owner = 'player:' || op.id "
    "AND li.track_id = tracks.id AND li.state = 'removed') AND ("
    "EXISTS (SELECT 1 FROM library_rules lr WHERE lr.owner = 'player:' || op.id AND lr.kind = 'all')"
    " OR EXISTS (SELECT 1 FROM library_rules lr WHERE lr.owner = 'player:' || op.id "
    "AND lr.kind = 'folder' AND lr.ref = tracks.folder_id)"
    " OR EXISTS (SELECT 1 FROM library_rules lr JOIN playlist_tracks pt ON pt.playlist_id = lr.ref "
    "WHERE lr.owner = 'player:' || op.id AND lr.kind = 'playlist' AND pt.removed_at IS NULL "
    "AND pt.match_status = 'have' AND pt.matched_file_path = tracks.file_path)"
    " OR EXISTS (SELECT 1 FROM library_items li WHERE li.owner = 'player:' || op.id "
    "AND li.track_id = tracks.id AND li.state = 'added')))"
)


class LibraryScope:
    """What one account may see. ``sql(col)`` is ``AND col IN (visible ids)``."""

    __slots__ = ("owner",)

    def __init__(self, owner: str):
        self.owner = owner

    def __repr__(self) -> str:
        return f"LibraryScope({self.owner!r})"

    def __eq__(self, other) -> bool:
        return isinstance(other, LibraryScope) and other.owner == self.owner

    def __hash__(self) -> int:
        return hash(self.owner)

    def sql(self, col: str = "id") -> tuple[str, list]:
        o = self.owner
        return (f" AND {col} IN (SELECT lv.id FROM tracks lv WHERE lv.canonical_id IS NULL AND ("
                "EXISTS (SELECT 1 FROM library_rules lr WHERE lr.owner = ? AND lr.kind = 'all')"
                " OR lv.folder_id IN (SELECT lr.ref FROM library_rules lr "
                "WHERE lr.owner = ? AND lr.kind = 'folder')"
                " OR lv.file_path IN (SELECT pt.matched_file_path FROM playlist_tracks pt "
                "JOIN library_rules lr ON lr.kind = 'playlist' AND lr.ref = pt.playlist_id "
                "WHERE lr.owner = ? AND pt.removed_at IS NULL AND pt.match_status = 'have')"
                " OR lv.id IN (SELECT li.track_id FROM library_items li "
                "WHERE li.owner = ? AND li.state = 'added'))"
                " AND lv.id NOT IN (SELECT li.track_id FROM library_items li "
                "WHERE li.owner = ? AND li.state = 'removed'))"), [o, o, o, o, o]


class LibraryMixin:

    # ── reading ──────────────────────────────────────────────────────────────
    def library_rules(self, owner: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT kind, ref FROM library_rules WHERE owner = ? "
                                "ORDER BY kind, ref", (owner,)).fetchall()
        return [{"kind": r["kind"], "ref": r["ref"]} for r in rows]

    def library_scope(self, owner: Optional[str]) -> Optional[LibraryScope]:
        """None = the whole pool (an ``all`` rule with nothing removed, or the
        shared guest); else the account's ``LibraryScope``. The admin's own
        library follows the same rules as everyone else's."""
        if not owner or owner == "guest":
            return None
        with self._connect() as conn:
            has_all = conn.execute("SELECT 1 FROM library_rules WHERE owner = ? AND kind = 'all'",
                                   (owner,)).fetchone()
            removed = conn.execute("SELECT 1 FROM library_items WHERE owner = ? "
                                   "AND state = 'removed' LIMIT 1", (owner,)).fetchone()
        if has_all and not removed:
            return None
        return LibraryScope(owner)

    def visible_paths(self, scope: Optional[LibraryScope]) -> Optional[set]:
        """Live file paths the scope allows; None means no restriction."""
        if scope is None:
            return None
        where, params = scope.sql("id")
        with self._connect() as conn:
            rows = conn.execute(f"SELECT file_path FROM tracks WHERE status != 'deleted'{where}",
                                params).fetchall()
        return {r[0] for r in rows}

    def filter_visible(self, rows: Iterable[dict], scope: Optional[LibraryScope],
                       key: str = "file_path") -> list[dict]:
        rows = list(rows)
        allowed = self.visible_paths(scope)
        return rows if allowed is None else [r for r in rows if r.get(key) in allowed]

    def visible_among(self, scope: Optional[LibraryScope], paths: list) -> set:
        """Which of ``paths`` the scope allows (all of them when unscoped)."""
        paths = list(paths)
        if scope is None or not paths:
            return set(paths)
        where, params = scope.sql("id")
        out: set = set()
        with self._connect() as conn:
            for i in range(0, len(paths), 500):
                chunk = paths[i:i + 500]
                marks = ",".join("?" * len(chunk))
                out.update(r[0] for r in conn.execute(
                    f"SELECT file_path FROM tracks WHERE file_path IN ({marks}){where}",
                    [*chunk, *params]))
        return out

    def track_visible(self, scope: Optional[LibraryScope], file_path: str) -> bool:
        if scope is None:
            return True
        where, params = scope.sql("id")
        with self._connect() as conn:
            return conn.execute(f"SELECT 1 FROM tracks WHERE file_path = ?{where}",
                                [file_path, *params]).fetchone() is not None

    def library_summary(self, owner: str) -> dict:
        scope = self.library_scope(owner)
        where, params = scope.sql("id") if scope else ("", [])
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM tracks WHERE status != 'deleted' "
                                 f"AND canonical_id IS NULL{where}", params).fetchone()[0]
            items = {r[0]: r[1] for r in conn.execute(
                "SELECT state, COUNT(*) FROM library_items WHERE owner = ? GROUP BY state",
                (owner,)).fetchall()}
        return {"owner": owner, "rules": self.library_rules(owner),
                "whole_pool": scope is None, "tracks": count,
                "added": items.get("added", 0), "removed": items.get("removed", 0)}

    def count_orphans(self) -> int:
        """Live songs in no account's library (see ``ORPHAN_SQL``)."""
        with self._connect() as conn:
            return conn.execute(f"SELECT COUNT(*) FROM tracks WHERE status != 'deleted' "
                                f"AND {ORPHAN_SQL}").fetchone()[0]

    def library_item_state(self, owner: str, track_id: int) -> Optional[str]:
        """``added`` / ``removed`` when the account changed this song itself, else None."""
        with self._connect() as conn:
            row = conn.execute("SELECT state FROM library_items WHERE owner = ? AND track_id = ?",
                               (owner, int(track_id))).fetchone()
        return row[0] if row else None

    # ── editing ──────────────────────────────────────────────────────────────
    def set_library_rules(self, owner: str, rules: list[dict]) -> None:
        """Replace an account's rules. ``rules``: [{kind, ref}]; ``all`` ignores ref.
        A ``playlist`` rule may only point at a global or shared playlist (D5)."""
        clean = set()
        for r in rules:
            kind = str(r.get("kind") or "")
            if kind not in KINDS:
                raise ValueError(f"Unknown rule kind: {kind!r}")
            clean.add((kind, 0 if kind == "all" else int(r.get("ref") or 0)))
        with self._connect() as conn:
            for kind, ref in clean:
                if kind != "playlist":
                    continue
                row = conn.execute("SELECT owner, shared FROM playlists WHERE id = ?",
                                   (ref,)).fetchone()
                if row is not None and row[0] is not None and not row[1]:
                    raise ValueError("A library can't be built on someone's private playlist.")

            conn.execute("DELETE FROM library_rules WHERE owner = ?", (owner,))
            now = _now()
            conn.executemany("INSERT INTO library_rules VALUES (?, ?, ?, ?)",
                             [(owner, k, ref, now) for k, ref in sorted(clean)])
            conn.commit()

    def _mirror_player_rules(self, conn, player_id: int, *, full_access: Optional[bool] = None,
                             playlist_ids: Optional[list] = None) -> None:
        """Kiosk players are still edited through full access + assigned playlists;
        keep their ``all`` / ``playlist`` rules in step (folder rules and items stay)."""
        owner, now = f"player:{player_id}", _now()
        if full_access is not None:
            if full_access:
                conn.execute("INSERT OR IGNORE INTO library_rules VALUES (?, 'all', 0, ?)", (owner, now))
            else:
                conn.execute("DELETE FROM library_rules WHERE owner = ? AND kind = 'all'", (owner,))
        if playlist_ids is not None:
            conn.execute("DELETE FROM library_rules WHERE owner = ? AND kind = 'playlist'", (owner,))
            conn.executemany("INSERT OR IGNORE INTO library_rules VALUES (?, 'playlist', ?, ?)",
                             [(owner, int(p), now) for p in playlist_ids])

    def set_library_items(self, owner: str, track_ids: Iterable[int], state: Optional[str],
                          via: str = "manual") -> int:
        """Add (``added``), remove (``removed``) or reset (``None``: back to what the
        rules say) tracks in an account's library. Copies resolve to their song."""
        if state not in ("added", "removed", None):
            raise ValueError("state must be added, removed or None")
        if via not in VIAS:
            via = "manual"
        ids = sorted({i for i in self.resolve_track_ids(list(track_ids)).values() if i})
        if not ids:
            return 0
        with self._connect() as conn:
            if state is None:
                conn.executemany("DELETE FROM library_items WHERE owner = ? AND track_id = ?",
                                 [(owner, i) for i in ids])
            else:
                now = _now()
                conn.executemany(
                    "INSERT INTO library_items (owner, track_id, state, added_at, via) "
                    "VALUES (?, ?, ?, ?, ?) ON CONFLICT(owner, track_id) DO UPDATE SET "
                    "state = excluded.state, via = excluded.via, "
                    "added_at = COALESCE(library_items.added_at, excluded.added_at)",
                    [(owner, i, state, now, via) for i in ids])
            conn.commit()
        return len(ids)

    def delete_library(self, owner: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM library_rules WHERE owner = ?", (owner,))
            conn.execute("DELETE FROM library_items WHERE owner = ?", (owner,))
            conn.commit()
