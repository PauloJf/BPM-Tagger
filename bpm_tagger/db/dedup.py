"""Logical dedup: copies of one song are linked, not collapsed
(docs/plans/users-and-libraries.md, step 4).

* ``tracks.canonical_id`` — NULL: this row is the song; else the row it is a copy
  of. A copy keeps its row (BPM, tags, waveform are per file, and the scanner must
  not rediscover it) but is hidden exactly like a disabled folder's tracks:
  ``status = 'deleted'`` with the real status in ``hidden_status``. Every
  existing "live" filter therefore drops copies with no query changes, and a scan
  leaves them alone.
* Linking a copy **repoints** its references to the canonical row (ratings,
  plays, playlist matches) and records ``copy -> canonical`` in
  ``track_aliases``, so old ids keep working.
* Automatic links need strong evidence: the same ISRC with durations within 2 s,
  or Chromaprint fingerprints that match (bit-error rate under
  ``fingerprint.MATCH_BER``) with durations within 2 s. Artist + title alone is
  never enough. A fingerprint match with very different durations (a radio edit,
  an extended mix) is only counted for review.
* The canonical copy is the best one: lossless before lossy, then bitrate, then a
  locked or reviewed BPM, then the main folder, then fuller tags. A copy chosen
  by hand (``canonical_pinned``) keeps the role.

Core: stdlib + the core fingerprint module.
"""

import os
from datetime import datetime, timezone
from typing import Optional

from ..bpm import fingerprint as fpmod

LINK_MS = 2000                       # durations within this many ms
LOSSLESS = {".flac", ".wav", ".aiff", ".aif", ".ape", ".wv", ".dsf", ".dff"}
_MAX_GROUP = 25                      # pairs inside one candidate group, at most this many rows

_HIDE = ("hidden_status = CASE WHEN hidden_status IS NULL AND status != 'deleted' "
         "THEN status ELSE hidden_status END, "
         "status = CASE WHEN hidden_status IS NULL AND status != 'deleted' "
         "THEN 'deleted' ELSE status END")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def create_dedup_schema(conn) -> None:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(tracks)")}
    for col, decl in (("fingerprint", "TEXT"), ("fingerprint_hash", "TEXT"),
                      ("canonical_id", "INTEGER"), ("linked_reason", "TEXT"),
                      ("linked_at", "TEXT"), ("canonical_pinned", "INTEGER NOT NULL DEFAULT 0")):
        if col not in cols:
            conn.execute(f"ALTER TABLE tracks ADD COLUMN {col} {decl}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tracks_canonical ON tracks(canonical_id)")
    # Step 7: every file the app moves to the trash, so it can be put back.
    conn.execute(
        "CREATE TABLE IF NOT EXISTS trash_items ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT, track_id INTEGER,"
        " original_path TEXT NOT NULL, trash_path TEXT NOT NULL, size INTEGER,"
        " prev_status TEXT, reason TEXT, trashed_at TEXT NOT NULL, restored_at TEXT)")


def _score(row: dict, main_folder: Optional[int]) -> tuple:
    path = row["file_path"]
    ext = os.path.splitext(path)[1].lower()
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    dur = row.get("duration_ms") or 0
    bitrate = (size * 8000 / dur) if dur else 0
    fullness = sum(1 for k in ("title", "artist", "album", "album_artist", "year",
                               "track_no", "isrc") if row.get(k))
    return (ext in LOSSLESS, round(bitrate / 8000), bool(row.get("locked") or row.get("reviewed")),
            row.get("folder_id") == main_folder and main_folder is not None, fullness, -row["id"])


class _UF:
    def __init__(self):
        self.p: dict = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[ra] = rb


class DedupMixin:

    # ── fingerprints ─────────────────────────────────────────────────────────
    def set_fingerprint(self, file_path: str, fingerprint: Optional[str], file_hash: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE tracks SET fingerprint = ?, fingerprint_hash = ? WHERE file_path = ?",
                         (fingerprint, file_hash, file_path))
            conn.commit()

    _NEEDS_FP = ("status = 'done' AND canonical_id IS NULL AND file_hash IS NOT NULL "
                 "AND (fingerprint_hash IS NULL OR fingerprint_hash != file_hash)")

    def tracks_needing_fingerprint(self, limit: int = 50) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(f"SELECT file_path, file_hash FROM tracks WHERE {self._NEEDS_FP} "
                                "ORDER BY id LIMIT ?", (int(limit),)).fetchall()
        return [dict(r) for r in rows]

    def fingerprint_counts(self) -> dict:
        with self._connect() as conn:
            left = conn.execute(f"SELECT COUNT(*) FROM tracks WHERE {self._NEEDS_FP}").fetchone()[0]
            done = conn.execute("SELECT COUNT(*) FROM tracks WHERE fingerprint IS NOT NULL "
                                "AND fingerprint_hash = file_hash AND status != 'deleted'").fetchone()[0]
        return {"done": done, "left": left}

    # ── repointing ───────────────────────────────────────────────────────────
    def _repoint(self, conn, old_id: int, new_id: int, reason: str) -> None:
        """Move everything that refers to ``old_id`` onto ``new_id`` (one
        transaction, the caller commits)."""
        if old_id == new_id:
            return
        new_path = conn.execute("SELECT file_path FROM tracks WHERE id = ?", (new_id,)).fetchone()[0]
        old_path = conn.execute("SELECT file_path FROM tracks WHERE id = ?", (old_id,)).fetchone()[0]
        # Ratings: per account keep the higher rating, and disliked if either was.
        for r in conn.execute("SELECT * FROM track_ratings WHERE track_id = ?", (old_id,)).fetchall():
            cur = conn.execute("SELECT rating, disliked FROM track_ratings WHERE owner = ? "
                               "AND track_id = ?", (r["owner"], new_id)).fetchone()
            if cur is None:
                conn.execute("UPDATE track_ratings SET track_id = ? WHERE owner = ? AND track_id = ?",
                             (new_id, r["owner"], old_id))
            else:
                ratings = [x for x in (cur["rating"], r["rating"]) if x is not None]
                conn.execute("UPDATE track_ratings SET rating = ?, disliked = ?, updated_at = ? "
                             "WHERE owner = ? AND track_id = ?",
                             (max(ratings) if ratings else None,
                              int(bool(cur["disliked"]) or bool(r["disliked"])), _now(),
                              r["owner"], new_id))
                conn.execute("DELETE FROM track_ratings WHERE owner = ? AND track_id = ?",
                             (r["owner"], old_id))
        # The admin's projection on tracks follows its rating.
        adm = conn.execute("SELECT rating, disliked FROM track_ratings WHERE owner = 'admin' "
                           "AND track_id = ?", (new_id,)).fetchone()
        if adm is not None:
            conn.execute("UPDATE tracks SET starred = ?, disliked = ? WHERE id = ?",
                         (int(adm["rating"] is not None and adm["rating"] >= 4),
                          int(bool(adm["disliked"])), new_id))
        conn.execute("UPDATE play_events SET track_id = ? WHERE track_id = ?", (new_id, old_id))
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' "
                        "AND name = 'library_items'").fetchone():
            for it in conn.execute("SELECT * FROM library_items WHERE track_id = ?",
                                   (old_id,)).fetchall():
                cur = conn.execute("SELECT added_at FROM library_items WHERE owner = ? "
                                   "AND track_id = ?", (it["owner"], new_id)).fetchone()
                if cur is None:
                    conn.execute("UPDATE library_items SET track_id = ? WHERE owner = ? "
                                 "AND track_id = ?", (new_id, it["owner"], old_id))
                else:
                    dates = [d for d in (cur["added_at"], it["added_at"]) if d]
                    conn.execute("UPDATE library_items SET added_at = ? WHERE owner = ? "
                                 "AND track_id = ?", (min(dates) if dates else None,
                                                      it["owner"], new_id))
                    conn.execute("DELETE FROM library_items WHERE owner = ? AND track_id = ?",
                                 (it["owner"], old_id))
        conn.execute("UPDATE playlist_tracks SET matched_file_path = ? WHERE matched_file_path = ?",
                     (new_path, old_path))
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' "
                        "AND name = 'grabber_requests'").fetchone():
            conn.execute("UPDATE grabber_requests SET path = ? WHERE path = ?", (new_path, old_path))
        conn.execute("UPDATE track_aliases SET track_id = ? WHERE track_id = ?", (new_id, old_id))
        conn.execute("DELETE FROM track_aliases WHERE old_id = ?", (new_id,))
        conn.execute("INSERT OR REPLACE INTO track_aliases (old_id, track_id, reason, created_at) "
                     "VALUES (?, ?, ?, ?)", (old_id, new_id, reason, _now()))

    def _link(self, conn, copy_id: int, canonical_id: int, reason: str) -> None:
        conn.execute(f"UPDATE tracks SET canonical_id = ?, linked_reason = ?, linked_at = ?, "
                     f"canonical_pinned = 0, {_HIDE} WHERE id = ?",
                     (canonical_id, reason, _now(), copy_id))
        # Copies of the copy follow it to the new canonical row.
        conn.execute("UPDATE tracks SET canonical_id = ? WHERE canonical_id = ?",
                     (canonical_id, copy_id))
        self._repoint(conn, copy_id, canonical_id, reason)

    def link_copy(self, copy_id: int, canonical_id: int, reason: str = "manual") -> None:
        with self._connect() as conn:
            canon = conn.execute("SELECT canonical_id FROM tracks WHERE id = ?",
                                 (int(canonical_id),)).fetchone()
            if canon is None or conn.execute("SELECT 1 FROM tracks WHERE id = ?",
                                             (int(copy_id),)).fetchone() is None:
                raise LookupError("No such track.")
            target = canon[0] or int(canonical_id)
            if target == int(copy_id):
                raise ValueError("A track can't be a copy of itself.")
            self._link(conn, int(copy_id), target, reason)
            conn.commit()

    def unlink_copy(self, copy_id: int) -> bool:
        """Undo a link: the copy is its own song again (and visible, unless its
        folder is disabled). References already moved stay on the canonical row."""
        with self._connect() as conn:
            row = conn.execute("SELECT t.canonical_id, t.folder_id, f.enabled FROM tracks t "
                               "LEFT JOIN music_folders f ON f.id = t.folder_id WHERE t.id = ?",
                               (int(copy_id),)).fetchone()
            if row is None or row["canonical_id"] is None:
                return False
            visible = row["folder_id"] is None or row["enabled"] is None or bool(row["enabled"])
            conn.execute("UPDATE tracks SET canonical_id = NULL, linked_reason = 'unlinked', "
                         "linked_at = ? WHERE id = ?", (_now(), int(copy_id)))
            if visible:
                conn.execute("UPDATE tracks SET status = hidden_status, hidden_status = NULL "
                             "WHERE id = ? AND hidden_status IS NOT NULL", (int(copy_id),))
            conn.execute("DELETE FROM track_aliases WHERE old_id = ?", (int(copy_id),))
            conn.commit()
        return True

    def make_canonical(self, track_id: int, pinned: bool = True) -> None:
        """Make a copy the song: the current canonical row and its other copies
        become copies of it."""
        tid = int(track_id)
        with self._connect() as conn:
            row = conn.execute("SELECT canonical_id FROM tracks WHERE id = ?", (tid,)).fetchone()
            if row is None:
                raise LookupError("No such track.")
            old = row["canonical_id"]
            if old is None:
                if pinned:
                    conn.execute("UPDATE tracks SET canonical_pinned = 1 WHERE id = ?", (tid,))
                    conn.commit()
                return
            self._promote(conn, tid, old, pinned)
            conn.commit()

    def _promote(self, conn, tid: int, old: int, pinned: bool) -> None:
        conn.execute("UPDATE tracks SET canonical_id = NULL, canonical_pinned = ?, "
                     "status = COALESCE(hidden_status, status), hidden_status = NULL "
                     "WHERE id = ?", (int(pinned), tid))
        conn.execute("DELETE FROM track_aliases WHERE old_id = ?", (tid,))
        siblings = [r[0] for r in conn.execute(
            "SELECT id FROM tracks WHERE canonical_id = ? AND id != ?", (old, tid))]
        self._link(conn, old, tid, "swap")
        for s in siblings:
            conn.execute("UPDATE tracks SET canonical_id = ? WHERE id = ?", (tid, s))
            conn.execute("UPDATE track_aliases SET track_id = ? WHERE old_id = ?", (tid, s))

    def list_linked_copies(self, limit: int = 500) -> list[dict]:
        """Every copy (still on disk, not trashed) with the song it is linked to,
        newest link first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT c.id, c.file_path, c.title, c.artist, c.duration_ms, c.linked_reason, "
                "c.linked_at, c.folder_id, k.id AS canonical_id, k.file_path AS canonical_path, "
                "k.title AS canonical_title, k.artist AS canonical_artist, "
                "k.duration_ms AS canonical_duration_ms "
                "FROM tracks c JOIN tracks k ON k.id = c.canonical_id "
                "WHERE c.hidden_status IS NOT NULL "
                "ORDER BY c.linked_at DESC, c.id DESC LIMIT ?", (int(limit),)).fetchall()
        return [dict(r) for r in rows]

    # -- the workbench (step 7) --------------------------------------------------
    def cluster_of(self, track_id: int) -> list[dict]:
        """The song a track belongs to and its live copies: the canonical row
        first. Trashed copies (no ``hidden_status``) are left out."""
        with self._connect() as conn:
            row = conn.execute("SELECT id, canonical_id FROM tracks WHERE id = ?",
                               (int(track_id),)).fetchone()
            if row is None:
                return []
            canon = row["canonical_id"] or row["id"]
            rows = conn.execute(
                "SELECT * FROM tracks WHERE id = ? OR (canonical_id = ? "
                "AND hidden_status IS NOT NULL) ORDER BY canonical_id IS NOT NULL, id",
                (canon, canon)).fetchall()
        return [dict(r) for r in rows]

    def linked_songs(self) -> list[int]:
        """Canonical ids that have at least one live copy."""
        with self._connect() as conn:
            return [r[0] for r in conn.execute(
                "SELECT DISTINCT canonical_id FROM tracks WHERE canonical_id IS NOT NULL "
                "AND hidden_status IS NOT NULL")]

    def get_track_by_id(self, track_id: int) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tracks WHERE id = ?", (int(track_id),)).fetchone()
        return dict(row) if row else None

    def record_trash(self, track_id: Optional[int], original: str, trash_path: str,
                     size: int, reason: str) -> int:
        """Note a file the app moved to the trash, and take its row out of the
        library: a copy stays linked (old ids keep resolving to the song) but is
        no longer a live copy."""
        with self._connect() as conn:
            prev = None
            if track_id is not None:
                r = conn.execute("SELECT status, hidden_status FROM tracks WHERE id = ?",
                                 (int(track_id),)).fetchone()
                if r is not None:
                    prev = r["hidden_status"] or r["status"]
                    conn.execute("UPDATE tracks SET status = 'deleted', hidden_status = NULL "
                                 "WHERE id = ?", (int(track_id),))
            cur = conn.execute(
                "INSERT INTO trash_items (track_id, original_path, trash_path, size, "
                "prev_status, reason, trashed_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (track_id, original, trash_path, int(size or 0), prev, reason, _now()))
            conn.commit()
            return int(cur.lastrowid)

    def list_trash_items(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT ti.*, t.title, t.artist FROM trash_items ti "
                "LEFT JOIN tracks t ON t.id = ti.track_id "
                "WHERE ti.restored_at IS NULL ORDER BY ti.id DESC").fetchall()
        return [dict(r) for r in rows]

    def get_trash_item(self, item_id: int) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM trash_items WHERE id = ?", (int(item_id),)).fetchone()
        return dict(row) if row else None

    def mark_trash_restored(self, item_id: int) -> None:
        """The file is back at its path: its row returns as it was (a linked
        copy hidden again behind its song, anything else live)."""
        with self._connect() as conn:
            it = conn.execute("SELECT * FROM trash_items WHERE id = ?", (int(item_id),)).fetchone()
            if it is None:
                return
            conn.execute("UPDATE trash_items SET restored_at = ? WHERE id = ?",
                         (_now(), int(item_id)))
            if it["track_id"] is not None:
                prev = it["prev_status"] if it["prev_status"] not in (None, "deleted") else "done"
                row = conn.execute("SELECT canonical_id FROM tracks WHERE id = ?",
                                   (it["track_id"],)).fetchone()
                if row is not None and row["canonical_id"] is not None:
                    conn.execute("UPDATE tracks SET status = 'deleted', hidden_status = ? "
                                 "WHERE id = ?", (prev, it["track_id"]))
                elif row is not None:
                    conn.execute("UPDATE tracks SET status = ?, hidden_status = NULL "
                                 "WHERE id = ?", (prev, it["track_id"]))
            conn.commit()

    def forget_trash_items(self) -> None:
        """Purged files can't come back: drop the ledger's open rows."""
        with self._connect() as conn:
            conn.execute("DELETE FROM trash_items WHERE restored_at IS NULL")
            conn.commit()

    def set_track_folder(self, track_id: int, folder_id: Optional[int]) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE tracks SET folder_id = ? WHERE id = ?",
                         (folder_id, int(track_id)))
            conn.commit()

    # ── the linking pass ─────────────────────────────────────────────────────
    def run_linking(self, use_fingerprints: bool = False) -> dict:
        """Link every copy the evidence supports. Idempotent: running it again
        only adds what is new. Returns {'linked', 'groups', 'review', 'healed'}."""
        with self._connect() as conn:
            main = conn.execute("SELECT id FROM music_folders WHERE is_main = 1").fetchone()
            main_folder = main[0] if main else None
            healed = self._heal(conn, main_folder)
            rows = [dict(r) for r in conn.execute(
                "SELECT id, file_path, isrc, duration_ms, norm_artist, norm_title, fingerprint, "
                "fingerprint_hash, file_hash, canonical_id, canonical_pinned, folder_id, locked, "
                "reviewed, title, artist, album, album_artist, year, track_no, status, hidden_status "
                "FROM tracks WHERE canonical_id IS NOT NULL "
                "OR (status != 'deleted')").fetchall()]
            by_id = {r["id"]: r for r in rows}
            uf = _UF()
            for r in rows:
                if r["canonical_id"] is not None and r["canonical_id"] in by_id:
                    uf.union(r["id"], r["canonical_id"])

            def close(a, b) -> bool:
                da, db_ = a.get("duration_ms"), b.get("duration_ms")
                return bool(da and db_ and abs(da - db_) <= LINK_MS)

            # 1. Same ISRC, durations within 2 s.
            groups: dict = {}
            for r in rows:
                isrc = (r.get("isrc") or "").strip().upper()
                if isrc:
                    groups.setdefault(("isrc", isrc), []).append(r)
            for key, members in groups.items():
                for i, a in enumerate(members[:_MAX_GROUP]):
                    for b in members[i + 1:_MAX_GROUP]:
                        if close(a, b):
                            uf.union(a["id"], b["id"])

            # 2. Fingerprints confirm candidate pairs.
            review = 0
            if use_fingerprints:
                cand: dict = dict(groups)
                for r in rows:
                    if not r.get("fingerprint") or r.get("fingerprint_hash") != r.get("file_hash"):
                        continue
                    if r.get("norm_title"):
                        cand.setdefault(("name", r.get("norm_artist") or "", r["norm_title"]), []).append(r)
                    blk = fpmod.first_block(r["fingerprint"])
                    if blk:
                        cand.setdefault(("block", blk), []).append(r)
                seen: set = set()
                for key, members in cand.items():
                    members = [m for m in members if m.get("fingerprint")][:_MAX_GROUP]
                    for i, a in enumerate(members):
                        for b in members[i + 1:]:
                            pair = (min(a["id"], b["id"]), max(a["id"], b["id"]))
                            if pair in seen or uf.find(a["id"]) == uf.find(b["id"]):
                                continue
                            seen.add(pair)
                            if key[0] == "block" and not close(a, b):
                                continue
                            if fpmod.same_recording(a["fingerprint"], b["fingerprint"]):
                                if close(a, b):
                                    uf.union(a["id"], b["id"])
                                else:
                                    review += 1

            # 3. One canonical row per cluster; link the rest to it.
            clusters: dict = {}
            for r in rows:
                clusters.setdefault(uf.find(r["id"]), []).append(r)
            linked = groups_n = 0
            for members in clusters.values():
                if len(members) < 2:
                    continue
                groups_n += 1
                pinned = [m for m in members if m["canonical_id"] is None and m["canonical_pinned"]]
                current = [m for m in members if m["canonical_id"] is None
                           and m["status"] != "deleted"]
                if pinned:
                    canon = pinned[0]
                else:
                    pool = current or members
                    canon = max(pool, key=lambda m: _score(m, main_folder))
                for m in members:
                    if m["id"] == canon["id"]:
                        continue
                    if m["canonical_id"] == canon["id"]:
                        continue
                    if m["canonical_id"] is None:
                        reason = "isrc" if (m.get("isrc") or "").strip().upper() == \
                            (canon.get("isrc") or "").strip().upper() and m.get("isrc") else "fingerprint"
                        self._link(conn, m["id"], canon["id"], reason)
                        linked += 1
                if canon["canonical_id"] is not None:     # a copy won: promote it
                    self._promote(conn, canon["id"], canon["canonical_id"], False)
            conn.commit()
        return {"linked": linked, "groups": groups_n, "review": review, "healed": healed}

    def _heal(self, conn, main_folder: Optional[int]) -> int:
        """A song whose file went missing while a copy remains: the best copy
        takes over, so the song doesn't vanish."""
        healed = 0
        gone = [r[0] for r in conn.execute(
            "SELECT k.id FROM tracks k WHERE k.canonical_id IS NULL AND k.status = 'deleted' "
            "AND k.hidden_status IS NULL AND EXISTS (SELECT 1 FROM tracks c "
            "WHERE c.canonical_id = k.id AND c.hidden_status IS NOT NULL)")]
        for kid in gone:
            # Only a copy whose file is still there can take over.
            copies = [dict(r) for r in conn.execute(
                "SELECT * FROM tracks WHERE canonical_id = ? AND hidden_status IS NOT NULL", (kid,))
                if os.path.exists(r["file_path"])]
            if not copies:
                continue
            best = max(copies, key=lambda m: _score(m, main_folder))
            self._promote(conn, best["id"], kid, False)
            healed += 1
        return healed
