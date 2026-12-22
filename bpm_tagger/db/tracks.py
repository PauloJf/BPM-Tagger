"""Track index, library browse, stats, run candidates, lyrics/ISRC, duplicates."""

import os
import re

from datetime import datetime, timezone
from typing import Optional

from ..bpm.tags import get_file_hash
from ..text import normalize_artist_name, normalize_genre, split_artist_credits, split_genres
from .constants import MIX_BINS, TRACK_SORTS, bpm_in_window, mix_bin
from .library import ORPHAN_SQL
from .ratings import not_disliked_sql

# Library-health and listening filters on the Tracks page, besides the
# rating/curation ones built in _tracks_filter. Plain SQL on the tracks row.
LOW_CONFIDENCE = 0.4        # the default REVIEW_CONFIDENCE_THRESHOLD
SHORT_MS, LONG_MS = 60_000, 15 * 60_000
STALE_DAYS = 180
STALE_CHOICES = (90, 180, 365)
MAX_COMBINED = 8            # filters one listing may combine
# Three detectors that disagree by more than this many BPM.
DISAGREE_BPM = 4
_DETECTORS = ("COALESCE(bpm_dr, bpm_es, bpm_lb)", "COALESCE(bpm_es, bpm_lb, bpm_dr)",
              "COALESCE(bpm_lb, bpm_dr, bpm_es)")
_IN_PLAYLIST = ("EXISTS (SELECT 1 FROM playlist_tracks pt WHERE pt.matched_file_path = "
                "tracks.file_path AND pt.removed_at IS NULL)")
_OWNER_RE = re.compile(r"^(admin|player:\d+)$")
HEALTH_FILTERS = {
    "no_art": "has_cover = 0",
    "no_lyrics": "COALESCE(lyrics_status, '') NOT IN ('embedded', 'fetched', 'instrumental')",
    "unsynced": "lyrics_status IN ('embedded', 'fetched') AND COALESCE(lyrics_synced, 0) = 0",
    "missing_tags": ("(COALESCE(TRIM(title), '') = '' OR COALESCE(TRIM(artist), '') = '' "
                     "OR COALESCE(TRIM(album), '') = '' OR year IS NULL "
                     "OR COALESCE(TRIM(genre), '') = '')"),
    "disagree": ("status = 'done' AND locked = 0 AND "
                 "((bpm_dr IS NOT NULL) + (bpm_es IS NOT NULL) + (bpm_lb IS NOT NULL)) >= 2 AND "
                 f"MAX({', '.join(_DETECTORS)}) - MIN({', '.join(_DETECTORS)}) > {DISAGREE_BPM}"),
    "disliked_playlisted": f"disliked = 1 AND {_IN_PLAYLIST}",
    "no_bpm": "(status = 'error' OR (status = 'done' AND bpm IS NULL))",
    "no_loudness": "loudness_lufs IS NULL",
    "low_conf": (f"status = 'done' AND locked = 0 AND bpm_confidence IS NOT NULL "
                 f"AND bpm_confidence < {LOW_CONFIDENCE}"),
    "odd_length": f"duration_ms IS NOT NULL AND (duration_ms < {SHORT_MS} OR duration_ms > {LONG_MS})",
    "never_played": "COALESCE(play_count, 0) = 0",
}


# Every filter name _tracks_filter knows (an unknown one matches everything).
KNOWN_FILTERS = frozenset({"deleted", "review", "locked", "no_isrc", "starred", "disliked",
                           "unrated", "problems", "unplaylisted", "orphan", "stale",
                           *HEALTH_FILTERS, *(f"rated{n}" for n in range(1, 6))})

# Filters that depend on whose marks and plays they read; see _owner_filters.
OWNER_FILTERS = frozenset({"starred", "disliked", "unrated", "never_played", "stale",
                           "disliked_playlisted"})


def _stale_cutoff(days: int = STALE_DAYS) -> str:
    from datetime import timedelta
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def valid_owner(owner) -> bool:
    """An account key the filters may inline: 'admin' or 'player:<id>'."""
    return isinstance(owner, str) and bool(_OWNER_RE.match(owner))


def rating_subq(owner: Optional[str] = None) -> str:
    """One account's star rating of the row's track (the admin's by default)."""
    owner = owner if valid_owner(owner) else "admin"
    return ("(SELECT r.rating FROM track_ratings r "
            f"WHERE r.track_id = tracks.id AND r.owner = '{owner}')")


def _owner_filters(owner: str) -> dict:
    """The rating and listening filters read as another account: its stars,
    dislikes and plays instead of the admin's. the owner is checked by
    valid_owner, so it is safe to inline."""
    rating = rating_subq(owner)
    disliked = ("EXISTS (SELECT 1 FROM track_ratings r WHERE r.track_id = tracks.id "
                f"AND r.owner = '{owner}' AND r.disliked = 1)")
    played = ("EXISTS (SELECT 1 FROM play_events pe WHERE pe.owner = "
              f"'{owner}' AND pe.file_path = tracks.file_path)")
    return {"starred": f"{rating} >= 4", "unrated": f"{rating} IS NULL",
            "disliked": disliked, "never_played": f"NOT {played}",
            "disliked_playlisted": f"{disliked} AND {_IN_PLAYLIST}"}


def split_filters(value) -> list[str]:
    """'no_lyrics,starred' -> ['no_lyrics', 'starred']: the filters a listing
    combines (all must match)."""
    parts = [p.strip() for p in str(value or "").split(",") if p.strip()]
    return list(dict.fromkeys(parts))[:MAX_COMBINED]


def _dupe_signature(paths) -> str:
    """Stable signature for a duplicate group (its sorted, unique file paths)."""
    return "\n".join(sorted(set(paths)))

class TracksMixin:
    _SUSPICIOUS_WHERE = """status = 'done' AND locked = 0 AND reviewed = 0 AND (
        needs_review = 1
        OR (bpm_confidence IS NOT NULL AND bpm_confidence < ?)
        OR detector = 'librosa'
        OR (bpm IS NOT NULL AND (bpm < ? OR bpm > ?))
    )"""

    _SUSPICIOUS_COLS = (
        "file_path, title, artist, album, bpm, bpm_dr, bpm_es, bpm_lb, bpm_confidence, detector, "
        "needs_review"
    )

    def get_all_file_hashes(self) -> dict:
        """Return {file_path: (file_hash, status, locked)} in one query for bulk filtering."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT file_path, file_hash, status, locked FROM tracks"
            ).fetchall()
        return {r["file_path"]: (r["file_hash"], r["status"], bool(r["locked"])) for r in rows}

    def get_track(self, file_path: str) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tracks WHERE file_path = ?", (file_path,)).fetchone()
            return dict(row) if row else None

    def upsert_track(self, file_path: str, file_hash: str,
                     bpm: Optional[float], bpm_dr: Optional[float],
                     bpm_es: Optional[float], bpm_lb: Optional[float],
                     confidence: Optional[float], detector: Optional[str],
                     status: str, needs_review: bool = False, error: Optional[str] = None,
                     waveform_peaks: Optional[str] = None,
                     loudness_lufs: Optional[float] = None,
                     loudness_source: Optional[str] = None,
                     decode_warnings: Optional[str] = None):
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute("""
                INSERT INTO tracks
                    (file_path, file_hash, bpm, bpm_dr, bpm_es, bpm_lb, bpm_confidence,
                     detector, analyzed_at, status, needs_review, error_message, waveform_peaks,
                     loudness_lufs, loudness_source, decode_warnings)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_path) DO UPDATE SET
                    file_hash      = excluded.file_hash,
                    bpm            = excluded.bpm,
                    bpm_dr         = excluded.bpm_dr,
                    bpm_es         = excluded.bpm_es,
                    bpm_lb         = excluded.bpm_lb,
                    bpm_confidence = excluded.bpm_confidence,
                    detector       = excluded.detector,
                    analyzed_at    = excluded.analyzed_at,
                    -- A hidden row (a disabled folder's track, a linked copy)
                    -- stays hidden; its real status is kept in hidden_status.
                    status         = CASE WHEN hidden_status IS NOT NULL THEN status
                                          ELSE excluded.status END,
                    hidden_status  = CASE WHEN hidden_status IS NOT NULL THEN excluded.status
                                          ELSE NULL END,
                    needs_review   = excluded.needs_review,
                    reviewed       = 0,
                    error_message  = excluded.error_message,
                    waveform_peaks = COALESCE(excluded.waveform_peaks, waveform_peaks),
                    -- Same COALESCE treatment as the waveform: an error pass (or a
                    -- scan with measurement off) must not wipe a good measurement.
                    loudness_lufs   = COALESCE(excluded.loudness_lufs, loudness_lufs),
                    loudness_source = COALESCE(excluded.loudness_source, loudness_source),
                    -- Unlike waveform/loudness, this reflects the *latest* analysis
                    -- pass outright — a re-scan that decodes cleanly must clear a
                    -- previously recorded decode problem, not keep it around.
                    decode_warnings = excluded.decode_warnings
            """, (file_path, file_hash, bpm, bpm_dr, bpm_es, bpm_lb, confidence,
                  detector, now, status, int(needs_review), error, waveform_peaks,
                  loudness_lufs, loudness_source, decode_warnings))
            conn.commit()

    def lock_track(self, file_path: str, bpm: Optional[float]):
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute("""
                INSERT INTO tracks (file_path, bpm, analyzed_at, status, locked)
                VALUES (?, ?, ?, 'done', 1)
                ON CONFLICT(file_path) DO UPDATE SET
                    bpm         = COALESCE(excluded.bpm, bpm),
                    analyzed_at = excluded.analyzed_at,
                    status      = 'done',
                    needs_review = 0,
                    reviewed    = 1,
                    locked      = 1
            """, (file_path, bpm, now))
            conn.commit()

    def unlock_track(self, file_path: str):
        with self._connect() as conn:
            conn.execute("UPDATE tracks SET locked = 0 WHERE file_path = ?", (file_path,))
            conn.commit()

    def refresh_hashes(self) -> tuple[int, int]:
        """Recompute size:mtime for every done/locked track that exists on disk.

        Returns (updated, missing) counts. Tracks whose files are gone are left
        untouched so they show up normally on the next scan.
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT file_path, file_hash FROM tracks WHERE status = 'done' OR locked = 1"
            ).fetchall()

        # Do all the filesystem stat work with NO transaction open, then apply the
        # changed hashes in one short write. Holding the WAL write lock across
        # thousands of stat calls would block every other writer meanwhile.
        missing = 0
        changed: list[tuple[str, str]] = []
        for row in rows:
            fp = row["file_path"]
            if not os.path.exists(fp):
                missing += 1
                continue
            new_hash = get_file_hash(fp)
            if new_hash != row["file_hash"]:
                changed.append((new_hash, fp))

        if changed:
            with self._connect() as conn:
                conn.executemany(
                    "UPDATE tracks SET file_hash = ? WHERE file_path = ?", changed)
                conn.commit()
        return len(changed), missing

    def approve_track(self, file_path: str) -> None:
        """Clear needs_review and mark as reviewed without changing BPM or locking."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE tracks SET needs_review = 0, reviewed = 1 WHERE file_path = ?",
                (file_path,)
            )
            conn.commit()

    def get_error_tracks(self) -> list[str]:
        """Return file paths of unlocked tracks with status='error'."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT file_path FROM tracks WHERE status = 'error' AND locked = 0"
            ).fetchall()
        return [r["file_path"] for r in rows]

    def save_waveform_peaks(self, file_path: str, waveform_peaks_json: str) -> None:
        """Back-fill waveform_peaks for a track that was processed before this column existed."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE tracks SET waveform_peaks = ? WHERE file_path = ?",
                (waveform_peaks_json, file_path),
            )
            conn.commit()

    def save_loudness(self, file_path: str, lufs: Optional[float],
                      source: Optional[str]) -> None:
        """Back-fill loudness for a track analyzed before this column existed (or
        before measurement was switched on). Unlike upsert_track this writes
        unconditionally, so a re-measure can replace a 'tag'-sourced estimate."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE tracks SET loudness_lufs = ?, loudness_source = ? WHERE file_path = ?",
                (lufs, source, file_path),
            )
            conn.commit()

    def count_unmeasured_loudness(self) -> int:
        """Live tracks with no loudness value yet — drives the backfill progress UI."""
        with self._connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM tracks "
                "WHERE status != 'deleted' AND loudness_lufs IS NULL"
            ).fetchone()[0]

    def count_missing_waveforms(self) -> int:
        """Analyzed tracks with no stored waveform yet (skipped by a headless scan,
        see COMPUTE_WAVEFORMS) — drives the waveform back-fill progress UI."""
        with self._connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM tracks "
                "WHERE status = 'done' AND waveform_peaks IS NULL"
            ).fetchone()[0]

    def get_missing_waveform_paths(self, limit: Optional[int] = None) -> list[str]:
        """Paths of analyzed tracks still missing a waveform, oldest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT file_path FROM tracks "
                "WHERE status = 'done' AND waveform_peaks IS NULL "
                "ORDER BY analyzed_at LIMIT ?", (-1 if limit is None else limit,)
            ).fetchall()
        return [r["file_path"] for r in rows]

    def get_unmeasured_loudness_paths(self, limit: Optional[int] = None) -> list[str]:
        """Paths of live tracks still missing a loudness value, oldest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT file_path FROM tracks "
                "WHERE status != 'deleted' AND loudness_lufs IS NULL "
                "ORDER BY analyzed_at LIMIT ?", (-1 if limit is None else limit,)
            ).fetchall()
        return [r["file_path"] for r in rows]

    def needs_analysis(self, file_path: str, file_hash: str) -> bool:
        track = self.get_track(file_path)
        if not track:
            return True
        if track["locked"]:
            return False
        if track["status"] != "done":
            return True
        return track["file_hash"] != file_hash

    # The admin's rating for a tracks row — a correlated subquery rather than a
    # LEFT JOIN so it works unchanged in both the paged listing (every column)
    # and the plain path list (a different, narrower column list): both just
    # reference this expression, in the WHERE/ORDER BY or as a SELECT alias.
    _ADMIN_RATING_SUBQ = ("(SELECT r.rating FROM track_ratings r "
                          "WHERE r.track_id = tracks.id AND r.owner = 'admin')")

    @staticmethod
    def _tracks_filter(q: str, filter: str,
                       bpm_target: Optional[float], bpm_tol: float,
                       bpm_cadence: bool = False,
                       folder_id: Optional[int] = None, scope=None,
                       genre: Optional[str] = None, decade: Optional[int] = None,
                       owner: Optional[str] = None,
                       stale_days: int = STALE_DAYS) -> tuple[str, list]:
        """Build the shared WHERE clause + params for the library listing views
        (paged rows and the full path list). Kept in one place so Play All /
        Shuffle queue exactly the same set the table shows.

        With `bpm_cadence`, a BPM target also matches half- and double-time tracks
        (e.g. a 170 SPM running cadence also matches 85 BPM songs) — you can step
        to those at half/double tempo.

        'filter' may combine several, comma-separated ('no_lyrics,starred'): a
        track must match all of them. With 'owner' (another account), the rating
        and listening filters read that account's marks and plays."""
        clauses: list[str] = []
        params: list = []
        filters = split_filters(filter)
        per_owner = _owner_filters(owner) if valid_owner(owner) and owner != "admin" else {}
        if "deleted" in filters:
            # Missing files; a disabled folder's tracks are hidden, not missing.
            clauses.append("status = 'deleted' AND hidden_status IS NULL")
        else:
            clauses.append("status != 'deleted'")
        for one in filters:
            if one == "deleted":
                continue
            rated_n = None
            if one.startswith("rated") and one[5:].isdigit() and 1 <= int(one[5:]) <= 5:
                rated_n = int(one[5:])
            rating = rating_subq(owner) if per_owner else TracksMixin._ADMIN_RATING_SUBQ
            fc = per_owner.get(one) or {
                "review": "needs_review = 1 AND locked = 0 AND reviewed = 0",
                "locked": "locked = 1",
                "no_isrc": "(isrc IS NULL OR isrc = '')",
                "starred": "starred = 1",
                "disliked": "disliked = 1",
                # The admin's own rating (D19's Tracks-page filter); "unrated"
                # is the plain absence of it, "ratedN" is "at least N stars".
                "unrated": f"{TracksMixin._ADMIN_RATING_SUBQ} IS NULL",
                "problems": (
                    "(decode_warnings IS NOT NULL AND decode_warnings != '' "
                    "AND decode_warnings != '[]')"),
                "unplaylisted": (
                    "NOT EXISTS (SELECT 1 FROM playlist_tracks pt "
                    "WHERE pt.matched_file_path = tracks.file_path "
                    "AND pt.removed_at IS NULL)"),
                # In no account's library (docs/plans/users-and-libraries.md).
                "orphan": ORPHAN_SQL,
                **HEALTH_FILTERS,
            }.get(one, f"{rating} >= {rated_n}" if rated_n else "")
            if fc:
                clauses.append(fc)
            elif one == "stale" and per_owner:
                clauses.append("(SELECT MAX(pe.played_at) FROM play_events pe WHERE pe.owner = ? "
                               "AND pe.file_path = tracks.file_path) < ?")
                params.extend([owner, _stale_cutoff(stale_days)])
            elif one == "stale":        # played once, not for stale_days
                clauses.append("COALESCE(play_count, 0) > 0 AND last_played IS NOT NULL "
                               "AND last_played < ?")
                params.append(_stale_cutoff(stale_days))
        if genre:
            clauses.append("EXISTS (SELECT 1 FROM track_genres g "
                           "WHERE g.track_id = tracks.id AND g.norm_name = ?)")
            params.append(normalize_genre(genre))
        if decade is not None:
            clauses.append("year BETWEEN ? AND ?")
            params.extend([decade, decade + 9])
        if folder_id is not None:
            clauses.append("folder_id = ?")
            params.append(int(folder_id))
        if scope is not None:                       # step 5: "My library"
            ssql, sparams = scope.sql("tracks.id")
            clauses.append(ssql.removeprefix(" AND "))
            params.extend(sparams)
        if q:
            like = f"%{q}%"
            clauses.append("(file_path LIKE ? OR title LIKE ? OR artist LIKE ? OR album LIKE ?)")
            params.extend([like, like, like, like])
        if bpm_target is not None:
            lo, hi = bpm_target - bpm_tol, bpm_target + bpm_tol
            if bpm_cadence:
                clauses.append("bpm IS NOT NULL AND (bpm BETWEEN ? AND ? "
                               "OR bpm BETWEEN ? AND ? OR bpm BETWEEN ? AND ?)")
                params.extend([lo, hi, lo / 2, hi / 2, lo * 2, hi * 2])
            else:
                clauses.append("bpm IS NOT NULL AND bpm BETWEEN ? AND ?")
                params.extend([lo, hi])
        return "WHERE " + " AND ".join(clauses), params

    @staticmethod
    def _tracks_order(sort: str) -> str:
        """The ORDER BY for a listing sort key, falling back to the default for
        anything unknown — the listing views take ?sort= straight from the URL."""
        return TRACK_SORTS.get(sort or "", TRACK_SORTS[""])

    def get_tracks_page(self, q: str, limit: int, offset: int,
                        filter: str = "",
                        bpm_target: Optional[float] = None,
                        bpm_tol: float = 5.0, bpm_cadence: bool = False,
                        sort: str = "", folder_id: Optional[int] = None,
                        scope=None, genre: Optional[str] = None,
                        decade: Optional[int] = None, owner: Optional[str] = None,
                        stale_days: int = STALE_DAYS) -> tuple[list[dict], int]:
        where, params = self._tracks_filter(q, filter, bpm_target, bpm_tol, bpm_cadence,
                                            folder_id, scope, genre, decade, owner, stale_days)
        order = self._tracks_order(sort)
        with self._connect() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM tracks {where}", params
            ).fetchone()[0]
            rows = conn.execute(
                f"SELECT {self._track_list_cols}, {rating_subq(owner)} AS rating FROM tracks {where} "
                f"ORDER BY {order} LIMIT ? OFFSET ?",
                params + [limit, offset]
            ).fetchall()
        return [dict(r) for r in rows], total

    def get_track_paths(self, q: str = "", filter: str = "",
                        bpm_target: Optional[float] = None, bpm_tol: float = 5.0,
                        bpm_cadence: bool = False, limit: int = 5000,
                        sort: str = "", folder_id: Optional[int] = None,
                        scope=None, genre: Optional[str] = None,
                        decade: Optional[int] = None, owner: Optional[str] = None,
                        stale_days: int = STALE_DAYS,
                        hide_disliked_by: Optional[str] = None) -> list[dict]:
        """Ordered (file_path, title, artist) for every track matching the current
        filter — feeds the player's Play All / Shuffle. Same ordering as the
        table (hence the shared `sort`); capped so a huge library can't build a
        pathological queue. ``hide_disliked_by``: leave out what that account
        dislikes."""
        where, params = self._tracks_filter(q, filter, bpm_target, bpm_tol, bpm_cadence,
                                            folder_id, scope, genre, decade, owner, stale_days)
        if hide_disliked_by:
            where += (" AND NOT EXISTS (SELECT 1 FROM track_ratings d WHERE d.track_id = tracks.id "
                      "AND d.owner = ? AND d.disliked = 1)")
            params = [*params, hide_disliked_by]
        order = self._tracks_order(sort)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT file_path, title, artist, loudness_lufs, disliked FROM tracks {where} "
                f"ORDER BY {order} LIMIT ?",
                params + [limit]
            ).fetchall()
        return [dict(r) for r in rows]

    def set_starred(self, file_path: str, starred: bool):
        """The admin's star, through the rating (star -> 4, unstar -> 3; see
        db/ratings.py). Kept for callers that predate per-account ratings."""
        self.set_owner_starred("admin", file_path, starred)

    def set_disliked(self, file_path: str, disliked: bool):
        """The admin's dislike (db/ratings.py keeps tracks.disliked in step)."""
        self.set_owner_disliked("admin", file_path, disliked)

    def all_tracks_for_star_sync(self) -> list[dict]:
        """Every non-deleted track with the fields the Navidrome star-sync driver
        needs: local star state, the last-synced baseline, the cached Subsonic id,
        and the metadata/norm columns used to resolve a remote song id."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT file_path, starred, starred_base, nd_song_id, "
                "title, artist, album, duration_ms, isrc, norm_title, norm_artist "
                "FROM tracks WHERE status != 'deleted'"
            ).fetchall()
        return [dict(r) for r in rows]

    def set_star_synced(self, file_path: str, starred: bool, nd_song_id: str | None = None):
        """Write the reconciled star state and advance the sync baseline in lockstep.
        Caller advances the baseline ONLY after any required remote write succeeded,
        so a failed push retries on the next run. Updates nd_song_id when a fresh id
        was resolved (never clears a cached id with None)."""
        # The star is derived from the admin's rating, so a pulled star/unstar
        # moves the rating (star -> 4 if below, unstar a >= 4 -> 3) and the
        # projection follows; only the baseline and id are written directly.
        self.set_owner_starred("admin", file_path, starred)
        with self._connect() as conn:
            if nd_song_id is not None:
                conn.execute(
                    "UPDATE tracks SET starred_base = ?, nd_song_id = ? WHERE file_path = ?",
                    (1 if starred else 0, nd_song_id, file_path))
            else:
                conn.execute(
                    "UPDATE tracks SET starred_base = ? WHERE file_path = ?",
                    (1 if starred else 0, file_path))

    def set_play_counts(self, updates: list[tuple]) -> int:
        """Bulk-write pulled play data: (file_path, play_count, last_played,
        nd_song_id) tuples. Merges rather than overwrites — play_count takes the
        MAX of the local tally and the remote count, so a pull never discards
        plays counted locally (e.g. while Navidrome was disconnected) yet still
        picks up higher remote totals (other devices). A remote play we forwarded
        is already in our local count, so MAX also avoids double-counting. Warms
        the star sync's id cache — never clears a cached id with None. Returns the
        number of rows written."""
        if not updates:
            return 0
        with self._connect() as conn:
            conn.executemany(
                "UPDATE tracks SET play_count = MAX(COALESCE(play_count, 0), ?), "
                "last_played = ?, nd_song_id = COALESCE(?, nd_song_id) WHERE file_path = ?",
                [(pc, lp, sid, path) for (path, pc, lp, sid) in updates])
            conn.commit()
        return len(updates)

    def set_nd_song_id(self, file_path: str, nd_song_id: str | None) -> None:
        """Cache the resolved Navidrome song id without touching the play count."""
        if not nd_song_id:
            return
        with self._connect() as conn:
            conn.execute("UPDATE tracks SET nd_song_id = ? WHERE file_path = ?",
                         (nd_song_id, file_path))
            conn.commit()

    def bump_play_count(self, file_path: str, nd_song_id: str | None = None):
        """+1 the local play count for every play, independent of Navidrome, so
        counts work offline and persist while it's disconnected. A later pull
        merges in the remote total with MAX (see set_play_counts), so this is
        never double-counted. Caches the song id when given."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE tracks SET play_count = COALESCE(play_count, 0) + 1, "
                "nd_song_id = COALESCE(?, nd_song_id) WHERE file_path = ?",
                (nd_song_id, file_path))

    @staticmethod
    def _valid_run_stat_key(key: str) -> bool:
        """Guard the open-ended key/value store: lowercase/digits/underscore only,
        bounded length. Keeps a broken or hostile client from writing arbitrary
        keys (e.g. cadence bins are dynamic — cad_120, cad_150 — so we can't use a
        fixed allowlist)."""
        return (
            isinstance(key, str) and 1 <= len(key) <= 32
            and all(c.islower() or c.isdigit() or c == "_" for c in key)
        )

    def _clean_run_deltas(self, deltas: dict) -> list[tuple[str, float]]:
        """The reportable (key, value) pairs of a client batch. Invalid keys and
        non-finite / negative values are dropped rather than rejecting the whole
        batch; a single batch's delta is capped so one bad report can't balloon
        a total (24 h of ms is a generous per-flush ceiling)."""
        import math
        clean: list[tuple[str, float]] = []
        for key, raw in (deltas or {}).items():
            if not self._valid_run_stat_key(key):
                continue
            try:
                val = float(raw)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(val) or val < 0:
                continue
            clean.append((key, min(val, 86_400_000.0)))
        return clean

    def add_run_stats(self, deltas: dict, owner: str | None = None,
                      run: dict | None = None) -> int | None:
        """Increment cumulative run-mode counters by the client-reported deltas
        (wall_ms, shifted_ms, native_ms, cadence_weighted, tracks_played, and
        per-cadence-bin cad_<bpm> buckets).

        The global ``run_stats`` totals behave exactly as they always have — they
        stay all-time and account-blind, so the Stats page's numbers never shift
        under an upgrade. When ``owner`` is given the same batch is ALSO mirrored
        into ``run_stats_owner`` (per-account totals), and when ``run`` context
        (``{source, target}``) rides along it is folded into that owner's run
        journal row (see db/runs.py) — one transaction, one code path, so the
        three views can never disagree about a batch.

        Returns the journal run id when the batch was attributed to a run."""
        clean = self._clean_run_deltas(deltas)
        if not clean:
            return None
        with self._connect() as conn:
            conn.executemany(
                "INSERT INTO run_stats (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = value + excluded.value",
                clean,
            )
            if not owner:
                return None
            conn.executemany(
                "INSERT INTO run_stats_owner (owner, key, value) VALUES (?, ?, ?) "
                "ON CONFLICT(owner, key) DO UPDATE SET value = value + excluded.value",
                [(owner, k, v) for k, v in clean],
            )
            if run is None:
                return None
            return self._apply_run_event(conn, owner, dict(clean), run)

    def get_run_stats(self) -> dict:
        """All cumulative run-mode counters as a {key: value} dict (empty before
        the first run)."""
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM run_stats").fetchall()
        return {r["key"]: r["value"] for r in rows}

    # ── Play-count leaderboards (Navidrome-pulled; empty until a play sync) ────
    def get_top_tracks(self, limit: int = 10, offset: int = 0) -> list[dict]:
        """Most-played library tracks, with album/artist so the Stats page can
        link to the track, album and artist pages. Offset pages through the
        leaderboard (the ORDER BY is fully deterministic, so pages never skip
        or repeat rows)."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT file_path, title, artist, album, album_artist, bpm, play_count "
                "FROM tracks WHERE status != 'deleted' AND COALESCE(play_count, 0) > 0 "
                "ORDER BY play_count DESC, title COLLATE NOCASE, file_path LIMIT ? OFFSET ?",
                (limit, offset)).fetchall()
        return [dict(r) for r in rows]

    def get_top_artists(self, limit: int = 10, offset: int = 0) -> list[dict]:
        """Most-played artists by summed play count. Groups via track_artists
        (each credited artist gets credit for the track's plays), matching the
        artist index so the `name` links straight to the artist page."""
        with self._connect() as conn:
            rows = conn.execute("""
                WITH live AS (
                    SELECT ta.norm_name, ta.name, t.play_count
                    FROM track_artists ta JOIN tracks t ON t.id = ta.track_id
                    WHERE t.status != 'deleted'
                ),
                display AS (
                    SELECT norm_name, name FROM (
                        SELECT norm_name, name,
                               ROW_NUMBER() OVER (
                                   PARTITION BY norm_name
                                   ORDER BY COUNT(*) DESC, name COLLATE NOCASE
                               ) AS rn
                        FROM live GROUP BY norm_name, name
                    ) WHERE rn = 1
                )
                SELECT d.name AS name,
                       SUM(COALESCE(l.play_count, 0)) AS plays,
                       COUNT(*) AS tracks
                FROM live l JOIN display d ON d.norm_name = l.norm_name
                WHERE COALESCE(l.play_count, 0) > 0
                GROUP BY l.norm_name
                ORDER BY plays DESC, name COLLATE NOCASE LIMIT ? OFFSET ?
            """, (limit, offset)).fetchall()
        return [dict(r) for r in rows]

    def get_total_plays(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT SUM(COALESCE(play_count, 0)) FROM tracks WHERE status != 'deleted'"
            ).fetchone()
        return int(row[0]) if row and row[0] else 0

    # Runnable rows of a playlist: matched local files (non-tombstone, 'have')
    # joined to analyzed, non-deleted tracks the account hasn't disliked. Deduped
    # by file_path (two source tracks can resolve to one local file). Shared by
    # the run-queue builder and its per-playlist availability count. Params:
    # (playlist_id, owner).
    _PLAYLIST_RUN_WHERE = (
        "pt.removed_at IS NULL AND pt.match_status = 'have' "
        "AND t.status != 'deleted' AND t.bpm IS NOT NULL AND " + not_disliked_sql("t")
    )
    _PLAYLIST_RUN_JOIN = (
        "FROM playlist_tracks pt JOIN tracks t ON t.file_path = pt.matched_file_path "
        "WHERE pt.playlist_id = ? AND " + _PLAYLIST_RUN_WHERE
    )
    _RUN_COLS = ("t.file_path, t.title, t.artist, t.bpm, t.starred, t.play_count, "
                 "t.loudness_lufs ")

    def get_run_candidates(self, playlist_id: Optional[int] = None,
                           owner: str = "admin") -> list[dict]:
        """Analyzed, non-deleted tracks feeding the run-queue builder (which
        octave-folds and scores in Python, cheap even at library scale). The
        account's disliked tracks are dropped here so they never surface in a
        run; ``starred`` is the admin projection — callers wanting the
        account's own view run the rows through annotate_marks().

        With ``playlist_id`` the pool is restricted to that playlist's matched local
        tracks (Phase 3) instead of the whole library."""
        with self._connect() as conn:
            if playlist_id is None:
                rows = conn.execute(
                    "SELECT " + self._RUN_COLS + "FROM tracks t "
                    "WHERE t.status != 'deleted' AND t.bpm IS NOT NULL AND "
                    + not_disliked_sql("t"), (owner,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT " + self._RUN_COLS
                    + self._PLAYLIST_RUN_JOIN + " GROUP BY t.file_path", (playlist_id, owner)
                ).fetchall()
        return [dict(r) for r in rows]

    def get_run_candidates_for_playlists(self, playlist_ids, owner: str = "admin") -> list[dict]:
        """Run candidates pooled across several playlists — the union of a scoped
        player's assigned playlists, deduped by file_path. Used as the top-up pool
        for a scoped player so a thin playlist never pads from the whole library.
        An empty set of ids yields an empty pool."""
        ids = list(dict.fromkeys(int(p) for p in playlist_ids))
        if not ids:
            return []
        placeholders = ",".join("?" * len(ids))
        join = (
            "FROM playlist_tracks pt JOIN tracks t ON t.file_path = pt.matched_file_path "
            f"WHERE pt.playlist_id IN ({placeholders}) AND " + self._PLAYLIST_RUN_WHERE
        )
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT " + self._RUN_COLS + join + " GROUP BY t.file_path", ids + [owner]
            ).fetchall()
        return [dict(r) for r in rows]

    def get_listen_library(self) -> list[dict]:
        """Every playable library track for the Listen (regular, non-cadence)
        player's whole-library source: non-deleted, BPM or not. Shelf order
        (artist, album, disc, track) so "Play" reads like flipping through the
        collection. ``starred`` / ``disliked`` are the admin projection — the
        Listen API overlays the caller's own marks (annotate_marks). Disliked
        tracks are included: in-order play is an explicit choice, unlike the
        weighted picks, which drop them."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT file_path, title, artist, bpm, starred, disliked, play_count, "
                "duration_ms, loudness_lufs FROM tracks WHERE status != 'deleted' "
                "ORDER BY artist COLLATE NOCASE, album COLLATE NOCASE, "
                "disc_no, track_no, file_path"
            ).fetchall()
        return [dict(r) for r in rows]

    def count_run_candidates(self, playlist_id: int, owner: str = "admin") -> int:
        """How many of a playlist's tracks are actually runnable (matched + BPM)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(DISTINCT t.file_path) AS n " + self._PLAYLIST_RUN_JOIN,
                (playlist_id, owner),
            ).fetchone()
        return int(row["n"] or 0)

    def count_run_candidates_by_playlist(self, owner: str = "admin") -> dict[int, int]:
        """count_run_candidates() for every playlist in one query:
        {playlist_id: count}, leaving out playlists with nothing runnable."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT pt.playlist_id AS pid, COUNT(DISTINCT t.file_path) AS n "
                "FROM playlist_tracks pt JOIN tracks t ON t.file_path = pt.matched_file_path "
                "WHERE " + self._PLAYLIST_RUN_WHERE + " GROUP BY pt.playlist_id", (owner,)
            ).fetchall()
        return {r["pid"]: r["n"] for r in rows}

    def get_artist_paths(self, name: str) -> list[str]:
        """Just the file paths of get_artist_tracks(), for finding artist images."""
        with self._connect() as conn:
            return [r[0] for r in conn.execute(
                "SELECT t.file_path FROM track_artists ta JOIN tracks t ON t.id = ta.track_id "
                "WHERE ta.norm_name = ? AND t.status != 'deleted' ORDER BY t.file_path",
                (normalize_artist_name(name),))]

    def get_artist_tracks(self, name: str) -> list[dict]:
        """Every non-deleted track crediting this artist — via track_artists,
        so a featured/collab credit (e.g. "Argy, SOLANCE") links back to both
        artists, not just an exact match on the full combo string."""
        norm = normalize_artist_name(name)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {self._track_list_cols} FROM tracks "
                "JOIN track_artists ta ON ta.track_id = tracks.id "
                "WHERE tracks.status != 'deleted' AND ta.norm_name = ? "
                "ORDER BY tracks.album, tracks.disc_no, tracks.track_no, tracks.file_path", (norm,)
            ).fetchall()
        return [dict(r) for r in rows]

    def get_tracks_under(self, dir_prefix: str) -> list[dict]:
        """(file_path, artist, album_artist) for every non-deleted track whose
        path starts with dir_prefix — used to check whether a folder belongs
        exclusively to one artist before writing an artist.jpg into it."""
        esc = dir_prefix.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT file_path, artist, album_artist FROM tracks "
                "WHERE status != 'deleted' AND file_path LIKE ? ESCAPE '!'",
                (esc + "%",)
            ).fetchall()
        return [dict(r) for r in rows]

    def get_album_tracks(self, album: str, album_artist: Optional[str] = None) -> list[dict]:
        """Tracks on an album (optionally scoped to an album artist), disc/track ordered."""
        with self._connect() as conn:
            if album_artist:
                rows = conn.execute(
                    f"SELECT {self._track_list_cols} FROM tracks "
                    "WHERE status != 'deleted' AND album = ? AND album_artist = ? "
                    "ORDER BY disc_no, track_no, file_path", (album, album_artist)).fetchall()
            else:
                rows = conn.execute(
                    f"SELECT {self._track_list_cols} FROM tracks "
                    "WHERE status != 'deleted' AND album = ? "
                    "ORDER BY disc_no, track_no, file_path", (album,)).fetchall()
        return [dict(r) for r in rows]

    def list_artists(self) -> list[dict]:
        """Artist index: one row per individually credited artist (via
        track_artists), so a featured/collab credit like "Argy, SOLANCE" gives
        both artists their own browsable entry rather than one combined one."""
        with self._connect() as conn:
            rows = conn.execute("""
                WITH live AS (
                    SELECT ta.norm_name, ta.name, t.album, t.bpm, t.file_path
                    FROM track_artists ta JOIN tracks t ON t.id = ta.track_id
                    WHERE t.status != 'deleted'
                ),
                display AS (
                    SELECT norm_name, name FROM (
                        SELECT norm_name, name,
                               ROW_NUMBER() OVER (
                                   PARTITION BY norm_name
                                   ORDER BY COUNT(*) DESC, name COLLATE NOCASE
                               ) AS rn
                        FROM live GROUP BY norm_name, name
                    ) WHERE rn = 1
                )
                SELECT d.name AS name,
                       COUNT(*) AS tracks,
                       COUNT(DISTINCT NULLIF(l.album, '')) AS albums,
                       ROUND(AVG(NULLIF(l.bpm, 0)), 1) AS avg_bpm,
                       MIN(l.file_path) AS sample_path
                FROM live l JOIN display d ON d.norm_name = l.norm_name
                GROUP BY l.norm_name ORDER BY name COLLATE NOCASE
            """).fetchall()
        return [dict(r) for r in rows]

    def list_artists_tempo(self, bpm_target: Optional[float] = None, bpm_tol: float = 5.0,
                           bpm_cadence: bool = False) -> list[dict]:
        """``list_artists`` plus each artist's tempo picture, for the Artists page.

        Every row gains ``mix`` (track counts per tempo bin, see MIX_* in
        constants) and, when a ``bpm_target`` is given, ``fit``: how many of that
        artist's tracks match the tempo filter. Tracks without a BPM count towards
        neither. One extra pass over (artist, bpm) pairs, grouped in Python — the
        rows are already in memory and the window rule matches the listing's."""
        artists = self.list_artists()
        with self._connect() as conn:
            pairs = conn.execute(
                "SELECT ta.norm_name AS norm_name, t.bpm AS bpm "
                "FROM track_artists ta JOIN tracks t ON t.id = ta.track_id "
                "WHERE t.status != 'deleted'"
            ).fetchall()
        mixes: dict[str, list[int]] = {}
        fits: dict[str, int] = {}
        for r in pairs:
            bpm = r["bpm"]
            if not bpm:
                continue
            mixes.setdefault(r["norm_name"], [0] * MIX_BINS)[mix_bin(bpm)] += 1
            if bpm_target is not None and bpm_in_window(bpm, bpm_target, bpm_tol, bpm_cadence):
                fits[r["norm_name"]] = fits.get(r["norm_name"], 0) + 1
        for a in artists:
            key = normalize_artist_name(a["name"])
            a["mix"] = mixes.get(key, [0] * MIX_BINS)
            if bpm_target is not None:
                a["fit"] = fits.get(key, 0)
        return artists

    def list_albums(self) -> list[dict]:
        """Album index: one row per album + album artist pair."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT album, COALESCE(album_artist, '') AS album_artist, "
                "COUNT(*) AS tracks, MAX(year) AS year, "
                "ROUND(AVG(NULLIF(bpm, 0)), 1) AS avg_bpm, "
                "MIN(file_path) AS sample_path "
                "FROM tracks WHERE status != 'deleted' "
                "AND COALESCE(album, '') != '' "
                "GROUP BY album, COALESCE(album_artist, '') "
                "ORDER BY album COLLATE NOCASE"
            ).fetchall()
        return [dict(r) for r in rows]

    def list_albums_tempo(self, bpm_target: Optional[float] = None, bpm_tol: float = 5.0,
                          bpm_cadence: bool = False) -> list[dict]:
        """``list_albums`` plus, for a tempo filter, how many of each album's tracks
        fit it: ``fit`` (all matches) and ``fit_folded`` (the ones that only match
        at half or double time, so the page can say "1 half-time" rather than
        counting a slow song as a direct hit). Absent without a ``bpm_target``.
        Same window rule as the track table and the Artists page."""
        albums = self.list_albums()
        if bpm_target is None:
            return albums
        with self._connect() as conn:
            pairs = conn.execute(
                "SELECT album, COALESCE(album_artist, '') AS album_artist, bpm FROM tracks "
                "WHERE status != 'deleted' AND COALESCE(album, '') != '' AND bpm IS NOT NULL AND bpm != 0"
            ).fetchall()
        fits: dict[tuple, int] = {}
        folded: dict[tuple, int] = {}
        for r in pairs:
            if not bpm_in_window(r["bpm"], bpm_target, bpm_tol, bpm_cadence):
                continue
            key = (r["album"], r["album_artist"])
            fits[key] = fits.get(key, 0) + 1
            if not bpm_in_window(r["bpm"], bpm_target, bpm_tol, False):
                folded[key] = folded.get(key, 0) + 1
        for a in albums:
            key = (a["album"], a["album_artist"])
            a["fit"] = fits.get(key, 0)
            a["fit_folded"] = folded.get(key, 0)
        return albums

    def set_lyrics_state(self, file_path: str, status: str | None, synced: bool = False) -> None:
        """Record a track's lyrics state (embedded/fetched/not_found/instrumental)."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE tracks SET lyrics_status = ?, lyrics_synced = ?, lyrics_checked_at = ? "
                "WHERE file_path = ?",
                (status, int(synced), datetime.now(timezone.utc).isoformat(), file_path))
            conn.commit()

    def get_tracks_missing_lyrics(self, limit: int | None = 2000, retry_not_found: bool = False,
                                  retry_before: str | None = None) -> list[dict]:
        """Non-deleted tracks with no lyrics yet — the bulk-fill work list,
        never-looked-up ones first. Tracks without title+artist tags are skipped
        (nothing to look up), and so are earlier misses, unless ``retry_not_found``
        asks for all of them or they were last checked before ``retry_before``
        (ISO time; misses from before check times were kept count as old)."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT file_path, title, artist, album, duration_ms FROM tracks "
                "WHERE status != 'deleted' "
                "AND COALESCE(title, '') != '' AND COALESCE(artist, '') != '' "
                "AND COALESCE(lyrics_status, '') NOT IN ('embedded', 'fetched', 'instrumental') "
                "AND (COALESCE(lyrics_status, '') != 'not_found' OR ? "
                "     OR COALESCE(lyrics_checked_at, '') < ?) "
                "ORDER BY COALESCE(lyrics_status, '') = 'not_found', analyzed_at DESC LIMIT ?",
                (int(retry_not_found), retry_before or "", -1 if limit is None else limit)
            ).fetchall()
        return [dict(r) for r in rows]

    def get_suspicious_count(self, conf_threshold: float, bpm_min: float, bpm_max: float) -> int:
        with self._connect() as conn:
            return conn.execute(
                f"SELECT COUNT(*) FROM tracks WHERE {self._SUSPICIOUS_WHERE}",
                (conf_threshold, bpm_min, bpm_max)
            ).fetchone()[0]

    def get_suspicious_page(self, conf_threshold: float, bpm_min: float, bpm_max: float,
                            limit: int, offset: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {self._SUSPICIOUS_COLS} FROM tracks WHERE {self._SUSPICIOUS_WHERE}"
                " ORDER BY bpm_confidence ASC NULLS LAST LIMIT ? OFFSET ?",
                (conf_threshold, bpm_min, bpm_max, limit, offset)
            ).fetchall()
        return [dict(r) for r in rows]

    def get_suspicious(self, conf_threshold: float, bpm_min: float, bpm_max: float) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {self._SUSPICIOUS_COLS} FROM tracks WHERE {self._SUSPICIOUS_WHERE}"
                " ORDER BY bpm_confidence ASC NULLS LAST",
                (conf_threshold, bpm_min, bpm_max)
            ).fetchall()
        return [dict(r) for r in rows]

    def get_reanalysis_queue(self) -> list[str]:
        """Return file paths of unlocked tracks that are candidates for re-analysis."""
        with self._connect() as conn:
            rows = conn.execute("""
                SELECT file_path FROM tracks
                WHERE locked = 0 AND status != 'deleted' AND (
                    needs_review = 1
                    OR status = 'error'
                    OR detector = 'librosa'
                )
                ORDER BY file_path
            """).fetchall()
            return [r[0] for r in rows]

    def mark_deleted(self, file_path: str) -> None:
        """Mark a single track as deleted (unlocked tracks only)."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE tracks SET status = 'deleted' WHERE file_path = ? AND locked = 0",
                (file_path,),
            )
            conn.commit()

    def mark_deleted_bulk(self, file_paths: set) -> None:
        """Mark a set of tracks as deleted (unlocked tracks only)."""
        if not file_paths:
            return
        with self._connect() as conn:
            conn.executemany(
                "UPDATE tracks SET status = 'deleted' WHERE file_path = ? AND locked = 0",
                [(fp,) for fp in file_paths],
            )
            conn.commit()

    def count_deleted(self) -> int:
        """Number of tracks whose file is gone from the library (status='deleted')."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM tracks WHERE status = 'deleted' "
                "AND hidden_status IS NULL"
            ).fetchone()
        return row["n"]

    def purge_deleted(self) -> int:
        """Permanently drop every deleted-status row. Returns the number purged.

        Unrecoverable: these rows track files already removed from the library, so
        nothing on disk is touched — only the stale DB records are cleared."""
        with self._connect() as conn:
            # Tracks of a disabled folder are hidden, not gone: never purged.
            cur = conn.execute("DELETE FROM tracks WHERE status = 'deleted' "
                               "AND hidden_status IS NULL")
            conn.commit()
            return cur.rowcount

    def bulk_register_pending(self, entries: list[tuple[str, str]], force: bool = False) -> None:
        """Insert/update entries as 'pending'. Locked tracks and (when !force)
        already-done unchanged tracks are left untouched."""
        if not entries:
            return
        if force:
            sql = """
                INSERT INTO tracks (file_path, file_hash, status)
                VALUES (?, ?, 'pending')
                ON CONFLICT(file_path) DO UPDATE SET
                    file_hash = excluded.file_hash,
                    status    = 'pending'
                WHERE locked = 0 AND hidden_status IS NULL
            """
        else:
            sql = """
                INSERT INTO tracks (file_path, file_hash, status)
                VALUES (?, ?, 'pending')
                ON CONFLICT(file_path) DO UPDATE SET
                    file_hash = excluded.file_hash,
                    status    = 'pending'
                WHERE locked = 0 AND hidden_status IS NULL
                  AND (status != 'done' OR file_hash != excluded.file_hash)
            """
        with self._connect() as conn:
            conn.executemany(sql, entries)
            conn.commit()

    def get_pending_tracks(self) -> list[str]:
        """Return file paths of unlocked tracks with status='pending'."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT file_path FROM tracks WHERE status = 'pending' AND locked = 0 ORDER BY file_path"
            ).fetchall()
        return [r["file_path"] for r in rows]

    def count_needs_review(self) -> int:
        """get_stats()['needs_review'] on its own, answered from idx_tracks_review
        instead of a pass over the whole table: every page load asks for it."""
        with self._connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM tracks WHERE needs_review = 1 AND status = 'done' "
                "AND locked = 0 AND reviewed = 0").fetchone()[0]

    def get_stats(self) -> dict:
        with self._connect() as conn:
            row = conn.execute("""
                SELECT
                    COUNT(*) AS total,
                    COUNT(CASE WHEN status='done'    THEN 1 END) AS done,
                    COUNT(CASE WHEN status='error'   THEN 1 END) AS errors,
                    COUNT(CASE WHEN status='pending' THEN 1 END) AS pending,
                    COUNT(CASE WHEN status='deleted' AND hidden_status IS NULL THEN 1 END) AS deleted,
                    COUNT(CASE WHEN needs_review=1 AND status='done' AND locked=0 AND reviewed=0 THEN 1 END) AS needs_review,
                    COUNT(CASE WHEN reviewed=1       THEN 1 END) AS reviewed,
                    COUNT(CASE WHEN locked=1         THEN 1 END) AS locked,
                    COUNT(CASE WHEN (isrc IS NULL OR isrc='') AND status!='deleted' THEN 1 END) AS missing_isrc,
                    COUNT(CASE WHEN starred=1 AND status!='deleted' THEN 1 END) AS starred,
                    COUNT(CASE WHEN disliked=1 AND status!='deleted' THEN 1 END) AS disliked,
                    COUNT(CASE WHEN status!='deleted' AND NOT EXISTS (
                        SELECT 1 FROM playlist_tracks pt
                        WHERE pt.matched_file_path = tracks.file_path
                        AND pt.removed_at IS NULL) THEN 1 END) AS unplaylisted,
                    COUNT(CASE WHEN status!='deleted' AND decode_warnings IS NOT NULL
                        AND decode_warnings != '' AND decode_warnings != '[]'
                        THEN 1 END) AS decode_problems
                    """ + "".join(f", COUNT(CASE WHEN status!='deleted' AND ({sql}) THEN 1 END) AS h_{key}"
                                  for key, sql in HEALTH_FILTERS.items()) + """
                FROM tracks
            """).fetchone()
        out = dict(row)         # one pass over the table for all of them
        return {**out, "health": {key: out.pop(f"h_{key}") for key in HEALTH_FILTERS}}

    def list_genres(self) -> list[dict]:
        """Every genre in the library with its track count, for the genre filter."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT MIN(g.name) AS name, COUNT(DISTINCT g.track_id) AS n FROM track_genres g "
                "JOIN tracks t ON t.id = g.track_id WHERE t.status != 'deleted' "
                "GROUP BY g.norm_name ORDER BY name COLLATE NOCASE").fetchall()
        return [{"name": r["name"], "count": r["n"]} for r in rows]

    def list_decades(self) -> list[dict]:
        """Decades the library's year tags cover, newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT (year / 10) * 10 AS d, COUNT(*) AS n FROM tracks "
                "WHERE status != 'deleted' AND year BETWEEN 1000 AND 2999 "
                "GROUP BY d ORDER BY d DESC").fetchall()
        return [{"decade": r["d"], "count": r["n"]} for r in rows]

    def get_bpm_distribution(self, bucket: int = 5) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT CAST(bpm/? AS INT)*? AS b, COUNT(*) AS n "
                "FROM tracks WHERE status='done' AND bpm IS NOT NULL "
                "GROUP BY b ORDER BY b", (bucket, bucket)
            ).fetchall()
        return [{"bpm": r["b"], "count": r["n"]} for r in rows]

    def get_detector_distribution(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT COALESCE(detector,'unknown') AS d, COUNT(*) AS n "
                "FROM tracks WHERE status='done' GROUP BY d ORDER BY n DESC"
            ).fetchall()
        return [{"detector": r["d"], "count": r["n"]} for r in rows]

    def get_bpm_descriptive(self) -> dict:
        with self._connect() as conn:
            r = conn.execute(
                "SELECT ROUND(AVG(bpm),1) AS avg, MIN(bpm) AS mn, MAX(bpm) AS mx, "
                "COUNT(*) AS n FROM tracks WHERE status='done' AND bpm IS NOT NULL"
            ).fetchone()
            bpms = [row[0] for row in conn.execute(
                "SELECT bpm FROM tracks WHERE status='done' AND bpm IS NOT NULL ORDER BY bpm"
            ).fetchall()]
        if not bpms:
            return {"avg": None, "min": None, "max": None, "median": None, "count": 0}
        mid = len(bpms) // 2
        median = (bpms[mid - 1] + bpms[mid]) / 2 if len(bpms) % 2 == 0 else bpms[mid]
        return {"avg": r["avg"], "min": r["mn"], "max": r["mx"],
                "median": round(median, 1), "count": r["n"]}

    def get_artist_index_rows(self) -> list[dict]:
        """(artist, album_artist, starred) for every non-deleted track — feeds the
        library-artist presence map behind the Related panel."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT artist, album_artist, starred FROM tracks WHERE status != 'deleted'"
            ).fetchall()
        return [dict(r) for r in rows]

    # ══════════════════════════════════════════════════════════════════════════
    # Tag index
    # ══════════════════════════════════════════════════════════════════════════

    # ── Tag indexing ──────────────────────────────────────────────────────────
    def clear_tag_index(self) -> int:
        """Forget which tracks have had their tags read, so the next index_tags()
        pass re-reads every file's metadata from disk. Used to pick up tag edits
        (e.g. newly-added ISRCs) made outside the app that didn't change mtime."""
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE tracks SET tags_indexed_hash = NULL WHERE status != 'deleted'")
            conn.commit()
            return cur.rowcount

    def get_tracks_needing_tag_index(self) -> list[dict]:
        """done/locked tracks whose tags haven't been read for the current hash."""
        with self._connect() as conn:
            rows = conn.execute("""
                SELECT file_path, file_hash FROM tracks
                WHERE status != 'deleted' AND (
                    tags_indexed_hash IS NULL OR tags_indexed_hash != file_hash
                )
            """).fetchall()
        return [dict(r) for r in rows]

    def _sync_track_artists(self, conn, file_path: str, artist: Optional[str],
                            album_artist: Optional[str]) -> None:
        """Rebuild this track's track_artists rows from its current artist/
        album_artist tags, so every credited artist (not just an exact match
        on the full multi-artist string) links back to the track."""
        row = conn.execute(
            "SELECT id FROM tracks WHERE file_path = ?", (file_path,)).fetchone()
        if not row:
            return
        track_id = row["id"]
        conn.execute("DELETE FROM track_artists WHERE track_id = ?", (track_id,))
        seen = set()
        for raw in (artist, album_artist):
            for name in split_artist_credits(raw):
                key = normalize_artist_name(name)
                if key and key not in seen:
                    seen.add(key)
                    conn.execute(
                        "INSERT OR IGNORE INTO track_artists (track_id, name, norm_name) "
                        "VALUES (?, ?, ?)", (track_id, name, key))

    def _sync_track_genres(self, conn, file_path: str, genre: Optional[str]) -> None:
        """Rebuild this track's track_genres rows from its genre tag."""
        row = conn.execute(
            "SELECT id FROM tracks WHERE file_path = ?", (file_path,)).fetchone()
        if not row:
            return
        conn.execute("DELETE FROM track_genres WHERE track_id = ?", (row["id"],))
        for name in split_genres(genre):
            key = normalize_genre(name)
            if key:
                conn.execute("INSERT OR IGNORE INTO track_genres (track_id, name, norm_name) "
                             "VALUES (?, ?, ?)", (row["id"], name, key))

    def update_track_metadata(self, old_path: str, new_path: str, tags: dict,
                              file_hash: str) -> None:
        """Rewrite a track's descriptive tags and (if it moved) its file_path,
        stamping the post-write hash so the watcher won't re-analyze it."""
        with self._connect() as conn:
            if new_path != old_path:
                # Same row, same id: plays, ratings and playlist matches follow.
                self._move_track_path(conn, old_path, new_path)
            conn.execute("""
                UPDATE tracks SET
                    file_path=?, file_hash=?, tags_indexed_hash=?,
                    title=?, artist=?, album=?, album_artist=?, track_no=?, disc_no=?,
                    year=?, isrc=?, norm_title=?, norm_artist=?
                WHERE file_path=?
            """, (new_path, file_hash, file_hash, tags.get("title"), tags.get("artist"),
                  tags.get("album"), tags.get("album_artist"), tags.get("track_no"),
                  tags.get("disc_no"), tags.get("year"), tags.get("isrc"),
                  tags.get("norm_title"), tags.get("norm_artist"), new_path))
            self._sync_track_artists(conn, new_path, tags.get("artist"), tags.get("album_artist"))
            if "genre" in tags:     # absent: the edit leaves the genre alone
                conn.execute("UPDATE tracks SET genre=? WHERE file_path=?", (tags["genre"], new_path))
                self._sync_track_genres(conn, new_path, tags["genre"])
            conn.commit()

    def refresh_track_hash(self, file_path: str, file_hash: str) -> None:
        """Stamp the current file hash (after a cover/tag write) so the watcher skips it."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE tracks SET file_hash=?, tags_indexed_hash=? WHERE file_path=?",
                (file_hash, file_hash, file_path))
            conn.commit()

    def get_duplicates(self) -> list[dict]:
        """Groups of >1 non-deleted tracks that are likely the same recording.

        Two tracks are clustered when they share either a normalized artist+title
        OR the same ISRC. The ISRC edge catches duplicates whose tags/filenames
        differ (e.g. the same song as an .mp3 and an .m4a) as long as both carry
        the ISRC — which pure artist+title normalization misses.
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT file_path, title, artist, album, bpm, managed, isrc, "
                "duration_ms, norm_artist, norm_title FROM tracks "
                "WHERE status != 'deleted'"
            ).fetchall()

        # Union-find over the two equivalence keys.
        parent: dict[str, str] = {}

        def find(x: str) -> str:
            parent.setdefault(x, x)
            root = x
            while parent[root] != root:
                root = parent[root]
            while parent[x] != root:      # path compression
                parent[x], x = root, parent[x]
            return root

        def union(a: str, b: str) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[ra] = rb

        tracks: dict[str, dict] = {}
        by_norm: dict[tuple, str] = {}
        by_isrc: dict[str, str] = {}
        for r in rows:
            fp = r["file_path"]
            tracks[fp] = dict(r)
            find(fp)                       # register the node
            nt = (r["norm_title"] or "").strip()
            if nt:
                key = (r["norm_artist"], nt)
                if key in by_norm:
                    union(fp, by_norm[key])
                else:
                    by_norm[key] = fp
            isrc = (r["isrc"] or "").strip().upper()
            if isrc:
                if isrc in by_isrc:
                    union(fp, by_isrc[isrc])
                else:
                    by_isrc[isrc] = fp

        clusters: dict[str, list] = {}
        for fp in tracks:
            clusters.setdefault(find(fp), []).append(tracks[fp])

        dismissed = self.get_dismissed_signatures()
        out = []
        for members in clusters.values():
            if len(members) < 2:
                continue
            if _dupe_signature(m["file_path"] for m in members) in dismissed:
                continue                    # user marked this group "not a duplicate"
            first = members[0]
            out.append({
                "artist": first.get("norm_artist") or first.get("artist"),
                "title": first.get("norm_title") or first.get("title"),
                "count": len(members),
                "tracks": [{k: m.get(k) for k in
                            ("file_path", "title", "artist", "album", "bpm",
                             "managed", "isrc", "duration_ms")} for m in members],
            })
        out.sort(key=lambda g: (-g["count"], str(g["artist"] or ""), str(g["title"] or "")))
        return out

    def get_dismissed_signatures(self) -> set:
        with self._connect() as conn:
            return {r[0] for r in conn.execute("SELECT signature FROM dismissed_dupes").fetchall()}

    def dismiss_duplicate(self, paths: list) -> None:
        """Mark a set of tracks as 'not a duplicate' so the group stops showing."""
        sig = _dupe_signature(paths)
        if not sig:
            return
        with self._connect() as conn:
            conn.execute("INSERT OR IGNORE INTO dismissed_dupes (signature) VALUES (?)", (sig,))
            conn.commit()

    def update_track_tags(self, file_path: str, tags: dict, file_hash: str) -> None:
        with self._connect() as conn:
            conn.execute("""
                UPDATE tracks SET
                    title=?, artist=?, album=?, album_artist=?, track_no=?, disc_no=?,
                    year=?, isrc=?, duration_ms=?, norm_title=?, norm_artist=?,
                    genre=?, tags_indexed_hash=?
                WHERE file_path=?
            """, (tags.get("title"), tags.get("artist"), tags.get("album"),
                  tags.get("album_artist"), tags.get("track_no"), tags.get("disc_no"),
                  tags.get("year"), tags.get("isrc"), tags.get("duration_ms"),
                  tags.get("norm_title"), tags.get("norm_artist"), tags.get("genre"),
                  file_hash, file_path))
            if "has_cover" in tags:
                conn.execute("UPDATE tracks SET has_cover=? WHERE file_path=?",
                             (tags["has_cover"], file_path))
            self._sync_track_artists(conn, file_path, tags.get("artist"), tags.get("album_artist"))
            self._sync_track_genres(conn, file_path, tags.get("genre"))
            conn.commit()

    # Columns an undo may put back (see web/api/bulk.py).
    _RESTORABLE = ("bpm", "locked", "needs_review", "reviewed")

    def track_fields(self, file_path: str, cols=_RESTORABLE) -> Optional[dict]:
        cols = [c for c in cols if c in self._RESTORABLE]
        with self._connect() as conn:
            row = conn.execute(f"SELECT {', '.join(cols)} FROM tracks WHERE file_path = ?",
                               (file_path,)).fetchone()
        return dict(row) if row else None

    def restore_track_fields(self, file_path: str, values: dict) -> None:
        values = {k: v for k, v in values.items() if k in self._RESTORABLE}
        if not values:
            return
        with self._connect() as conn:
            conn.execute(f"UPDATE tracks SET {', '.join(f'{k} = ?' for k in values)} "
                         "WHERE file_path = ?", [*values.values(), file_path])
            conn.commit()

    def set_review(self, paths: list[str], on: bool) -> int:
        """Send tracks to the Review list (or take them off it); returns how many changed.
        Locked tracks are left alone, as the review list never shows them."""
        sql = ("UPDATE tracks SET needs_review = 1, reviewed = 0 WHERE file_path = ? "
               "AND locked = 0 AND status = 'done' AND NOT (needs_review = 1 AND reviewed = 0)"
               if on else
               "UPDATE tracks SET needs_review = 0 WHERE file_path = ? AND needs_review = 1")
        with self._connect() as conn:
            changed = sum(conn.execute(sql, (p,)).rowcount for p in paths)
            conn.commit()
        return changed

    def bulk_preview(self, paths: list[str]) -> dict:
        """What a batch action would touch: tracks, albums, locked and missing."""
        found = []
        with self._connect() as conn:
            for i in range(0, len(paths), 500):
                chunk = paths[i:i + 500]
                found += conn.execute(
                    f"SELECT album, album_artist, artist, locked FROM tracks WHERE status != 'deleted' "
                    f"AND file_path IN ({','.join('?' * len(chunk))})", chunk).fetchall()
        albums = {((r["album_artist"] or r["artist"] or "").lower(), (r["album"] or "").lower())
                  for r in found if r["album"]}
        return {"tracks": len(found), "albums": len(albums),
                "locked": sum(1 for r in found if r["locked"]), "missing": len(paths) - len(found)}

    def set_has_cover(self, paths: list[str], value: int) -> None:
        """Record artwork after a cover write (1 = embedded)."""
        with self._connect() as conn:
            conn.executemany("UPDATE tracks SET has_cover=? WHERE file_path=?",
                             [(value, p) for p in paths])
            conn.commit()

    # ── Library matching support ──────────────────────────────────────────────
    def find_by_spotify_id(self, spotify_track_id: str) -> list[dict]:
        """Library tracks stamped with this Spotify track id (grabbed files carry
        it). An exact identity match, so 'do we already have it?' never depends on
        ISRC/fuzzy scoring or on the download-queue history surviving."""
        if not spotify_track_id:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tracks WHERE spotify_track_id = ? AND status != 'deleted'",
                (spotify_track_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def find_by_isrc(self, isrc: str) -> list[dict]:
        if not isrc:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tracks WHERE isrc = ? AND status != 'deleted'", (isrc,)
            ).fetchall()
        return [dict(r) for r in rows]

    def find_candidates_by_norm(self, norm_artist: str, norm_title: str) -> list[dict]:
        """Cheap SQL prefilter: rows sharing the normalized artist OR title.
        The fuzzy scorer in matching does the final decision."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tracks WHERE status != 'deleted' AND "
                "(norm_artist = ? OR norm_title = ?)",
                (norm_artist or "", norm_title or ""),
            ).fetchall()
        return [dict(r) for r in rows]
