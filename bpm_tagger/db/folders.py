"""Music folders: several roots feed one pool (docs/plans/users-and-libraries.md,
step 3).

* ``music_folders`` holds the roots. Folder 1 mirrors ``MUSIC_DIR`` (named
  "Music", main unless another folder is), so a one-folder install behaves as
  before. Exactly one folder is *main*: new music (Music Grabber, uploads,
  consolidation) goes there.
* ``tracks.folder_id`` is kept by triggers (longest matching root), so no writer
  has to remember it.
* Folders are sources, never access boundaries. Roots must be disjoint.
* **Disabling a folder hides its tracks and keeps their history.** Their status
  becomes ``deleted`` (so every existing "live" filter drops them) with the old
  status kept in ``tracks.hidden_status``; enabling restores it, with no
  re-analysis. "Purge deleted" never touches them. *Forget* is the separate,
  final action: the folder goes and its tracks become ordinary deleted rows.
* **An offline mount is not a deletion.** A root that is missing or empty at scan
  time is marked offline and skipped; its tracks are left as they are.

Core: stdlib only.
"""

import os
from datetime import datetime, timezone
from typing import Optional

MAIN_NAME = "Music"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_path(path: str) -> str:
    p = str(path or "").strip()
    stripped = p.rstrip("/\\")
    return stripped or p


def _real(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def _inside(a: str, b: str) -> bool:
    """True when ``a`` is ``b`` or sits under it (both realpath'd)."""
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


# Longest root whose path is the track's path prefix, on either separator.
_FOLDER_OF = """(SELECT f.id FROM music_folders f
                 WHERE substr(NEW.file_path, 1, length(f.path) + 1) IN (f.path || '/', f.path || '\\')
                 ORDER BY length(f.path) DESC LIMIT 1)"""


def create_folders_schema(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS music_folders (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            name       TEXT NOT NULL,
            path       TEXT NOT NULL UNIQUE,
            is_main    INTEGER NOT NULL DEFAULT 0,
            enabled    INTEGER NOT NULL DEFAULT 1,
            online     INTEGER NOT NULL DEFAULT 1,
            created_at TEXT
        )
    """)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(tracks)")}
    if "folder_id" not in cols:
        conn.execute("ALTER TABLE tracks ADD COLUMN folder_id INTEGER")
    if "hidden_status" not in cols:
        conn.execute("ALTER TABLE tracks ADD COLUMN hidden_status TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tracks_folder ON tracks(folder_id)")
    conn.execute(f"""
        CREATE TRIGGER IF NOT EXISTS trg_tracks_folder_ins AFTER INSERT ON tracks
        BEGIN
            UPDATE tracks SET folder_id = {_FOLDER_OF} WHERE id = NEW.id;
        END
    """)
    conn.execute(f"""
        CREATE TRIGGER IF NOT EXISTS trg_tracks_folder_upd AFTER UPDATE OF file_path ON tracks
        BEGIN
            UPDATE tracks SET folder_id = {_FOLDER_OF} WHERE id = NEW.id;
        END
    """)


class FoldersMixin:

    # ── reading ──────────────────────────────────────────────────────────────
    def list_folders(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT f.*, (SELECT COUNT(*) FROM tracks t WHERE t.folder_id = f.id "
                "AND (t.status != 'deleted' OR t.hidden_status IS NOT NULL)) AS tracks "
                "FROM music_folders f ORDER BY f.id").fetchall()
        return [dict(r) for r in rows]

    def get_folder(self, folder_id: int) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM music_folders WHERE id = ?",
                               (int(folder_id),)).fetchone()
        return dict(row) if row else None

    def enabled_folders(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM music_folders WHERE enabled = 1 "
                                "ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def main_folder(self) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM music_folders WHERE is_main = 1").fetchone()
        return dict(row) if row else None

    def folder_of_path(self, path: str) -> Optional[dict]:
        """The enabled folder whose root holds ``path`` (realpath compare), or None."""
        real = _real(path)
        best = None
        for f in self.enabled_folders():
            root = _real(f["path"])
            if _inside(real, root) and (best is None or len(root) > len(_real(best["path"]))):
                best = f
        return best

    # ── the folder MUSIC_DIR names ───────────────────────────────────────────
    def ensure_main_folder(self, music_dir: str) -> dict:
        """Folder 1 follows MUSIC_DIR: created on first start (main, "Music"),
        its path updated if MUSIC_DIR changed. Unfiled tracks are assigned."""
        path = clean_path(music_dir)
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM music_folders WHERE id = 1").fetchone()
            if row is None:
                conn.execute("INSERT INTO music_folders (id, name, path, is_main, created_at) "
                             "VALUES (1, ?, ?, 1, ?)", (MAIN_NAME, path, _now()))
            elif row["path"] != path:
                clash = conn.execute("SELECT id FROM music_folders WHERE path = ? AND id != 1",
                                     (path,)).fetchone()
                if clash is None:
                    conn.execute("UPDATE music_folders SET path = ? WHERE id = 1", (path,))
            if conn.execute("SELECT COUNT(*) FROM music_folders WHERE is_main = 1").fetchone()[0] != 1:
                conn.execute("UPDATE music_folders SET is_main = CASE WHEN id = 1 THEN 1 ELSE 0 END")
            self._assign_folders(conn)
            conn.commit()
        return self.get_folder(1)

    def _assign_folders(self, conn) -> None:
        """Re-file every track (cheap; triggers keep it right afterwards)."""
        conn.execute(
            "UPDATE tracks SET folder_id = (SELECT f.id FROM music_folders f "
            "WHERE substr(tracks.file_path, 1, length(f.path) + 1) IN (f.path || '/', f.path || '\\') "
            "ORDER BY length(f.path) DESC LIMIT 1)")

    # ── editing ──────────────────────────────────────────────────────────────
    def _check_disjoint(self, conn, path: str, skip_id: Optional[int] = None) -> None:
        new = _real(path)
        for f in conn.execute("SELECT id, name, path FROM music_folders").fetchall():
            if f["id"] == skip_id:
                continue
            other = _real(f["path"])
            if _inside(new, other) or _inside(other, new):
                raise ValueError(f"Overlaps the folder “{f['name']}” ({f['path']}). "
                                 "Folders must not be inside one another.")

    def add_folder(self, name: str, path: str) -> dict:
        path = clean_path(path)
        name = str(name or "").strip() or os.path.basename(path) or path
        if not path or not os.path.isabs(path):
            raise ValueError("Give the folder's absolute path, as the server sees it.")
        if not os.path.isdir(path):
            raise ValueError("That folder does not exist on the server (is the volume mounted?).")
        with self._connect() as conn:
            self._check_disjoint(conn, path)
            cur = conn.execute("INSERT INTO music_folders (name, path, created_at) "
                               "VALUES (?, ?, ?)", (name, path, _now()))
            self._assign_folders(conn)
            conn.commit()
        return self.get_folder(cur.lastrowid)

    def rename_folder(self, folder_id: int, name: str) -> dict:
        name = str(name or "").strip()
        if not name:
            raise ValueError("A folder needs a name.")
        with self._connect() as conn:
            conn.execute("UPDATE music_folders SET name = ? WHERE id = ?", (name, int(folder_id)))
            conn.commit()
        return self.get_folder(folder_id)

    def set_main_folder(self, folder_id: int) -> dict:
        f = self.get_folder(folder_id)
        if f is None:
            raise LookupError("No such folder.")
        if not f["enabled"]:
            raise ValueError("Enable the folder before making it the main folder.")
        with self._connect() as conn:
            conn.execute("UPDATE music_folders SET is_main = CASE WHEN id = ? THEN 1 ELSE 0 END",
                         (int(folder_id),))
            conn.commit()
        return self.get_folder(folder_id)

    def set_folder_enabled(self, folder_id: int, enabled: bool) -> dict:
        f = self.get_folder(folder_id)
        if f is None:
            raise LookupError("No such folder.")
        if not enabled and f["is_main"]:
            raise ValueError("Make another folder the main folder before disabling this one.")
        fid = int(folder_id)
        with self._connect() as conn:
            conn.execute("UPDATE music_folders SET enabled = ? WHERE id = ?", (int(bool(enabled)), fid))
            if enabled:
                # Linked copies (step 4) stay hidden: they are hidden as copies.
                conn.execute("UPDATE tracks SET status = hidden_status, hidden_status = NULL "
                             "WHERE folder_id = ? AND hidden_status IS NOT NULL "
                             "AND canonical_id IS NULL", (fid,))
            else:
                conn.execute("UPDATE tracks SET hidden_status = status, status = 'deleted' "
                             "WHERE folder_id = ? AND hidden_status IS NULL "
                             "AND status != 'deleted'", (fid,))
            conn.commit()
        return self.get_folder(folder_id)

    def forget_folder(self, folder_id: int) -> int:
        """Drop a folder for good: its tracks become ordinary deleted rows (their
        plays stay in the history). Files are never touched. Returns the count."""
        f = self.get_folder(folder_id)
        if f is None:
            raise LookupError("No such folder.")
        if f["is_main"] or f["id"] == 1:
            raise ValueError("The main folder and the MUSIC_DIR folder can't be forgotten.")
        fid = int(folder_id)
        with self._connect() as conn:
            n = conn.execute("UPDATE tracks SET status = 'deleted', hidden_status = NULL "
                             "WHERE folder_id = ? AND (status != 'deleted' OR hidden_status IS NOT NULL)",
                             (fid,)).rowcount
            conn.execute("UPDATE tracks SET folder_id = NULL WHERE folder_id = ?", (fid,))
            conn.execute("DELETE FROM music_folders WHERE id = ?", (fid,))
            conn.commit()
        return n

    # ── scanning ─────────────────────────────────────────────────────────────
    def scan_roots(self, music_dir: Optional[str] = None) -> list[dict]:
        """Enabled folders to walk, each with ``online`` refreshed: a root that
        is missing or empty is offline and must be skipped (an unmounted drive
        is not a deletion)."""
        if music_dir:
            self.ensure_main_folder(music_dir)
        out = []
        with self._connect() as conn:
            for f in conn.execute("SELECT * FROM music_folders WHERE enabled = 1 ORDER BY id"):
                f = dict(f)
                try:
                    online = os.path.isdir(f["path"]) and any(os.scandir(f["path"]))
                except OSError:
                    online = False
                if bool(f["online"]) != online:
                    conn.execute("UPDATE music_folders SET online = ? WHERE id = ?",
                                 (int(online), f["id"]))
                f["online"] = int(online)
                out.append(f)
            conn.commit()
        return out
