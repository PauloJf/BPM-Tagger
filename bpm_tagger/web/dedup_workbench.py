"""The Duplicates workbench (docs/plans/users-and-libraries.md, step 7): the
actions that touch files. Linking (step 4) is logical only; these move files.

* **Keep** one file of a song: it becomes the song (pinned), the other copies go
  to the trash. Picking the better file of a pair is also how *Replace* works.
* **Consolidate**: move the song's file into the main folder, named by the path
  template. The row keeps its id, so ratings, plays and BPM stay.
* **Clean up**: keep the song's file in every linked group, trash the copies.

Every action has a dry run that returns exactly what the action would do. Files
go to the app's trash (``trash.py``) and each one is recorded, so it can be put
back. Locked tracks are never trashed.

Libraries: a library only holds songs (canonical rows), and a folder rule
matches the song's own folder. When an action changes which file is the song, or
moves it to another folder, an account could lose the song; the action adds it
to that account's library explicitly instead (``via='dedup'``).
"""

import logging
import os
import shutil
from typing import Optional

from .. import path_template
from ..bpm import fingerprint as fpmod
from ..trash import move_to_trash

log = logging.getLogger(__name__)


def _size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _owners(db) -> list[str]:
    return ["admin"] + [f"player:{p['id']}" for p in db.list_players()]


def _sees_after(db, owner: str, folder_id: Optional[int], members: list[dict]) -> bool:
    """Would ``owner`` still see the song once its file is in ``folder_id``?
    Everything else a library holds follows the song (items and playlist
    matches are repointed to it); only a folder rule depends on the file."""
    rules = db.library_rules(owner)
    if any(r["kind"] == "all" for r in rules):
        return True
    if folder_id is not None and any(r["kind"] == "folder" and r["ref"] == folder_id
                                     for r in rules):
        return True
    ids = [m["id"] for m in members]
    paths = [m["file_path"] for m in members]
    with db._connect() as conn:
        marks = ",".join("?" * len(ids))
        if conn.execute(f"SELECT 1 FROM library_items WHERE owner = ? AND state = 'added' "
                        f"AND track_id IN ({marks})", [owner, *ids]).fetchone():
            return True
        pmarks = ",".join("?" * len(paths))
        return conn.execute(
            "SELECT 1 FROM playlist_tracks pt JOIN library_rules lr ON lr.kind = 'playlist' "
            "AND lr.ref = pt.playlist_id WHERE lr.owner = ? AND pt.removed_at IS NULL "
            f"AND pt.match_status = 'have' AND pt.matched_file_path IN ({pmarks})",
            [owner, *paths]).fetchone() is not None


def _seen_by(db, song_path: str) -> list[str]:
    out = []
    for owner in _owners(db):
        scope = db.library_scope(owner)
        if db.track_visible(scope, song_path):
            out.append(owner)
    return out


def _at_risk(db, song: dict, new_folder: Optional[int], members: list[dict]) -> list[str]:
    """Accounts that see the song now and would lose it."""
    return [o for o in _seen_by(db, song["file_path"])
            if not _sees_after(db, o, new_folder, members)]


def _keep_libraries(db, owners: list[str], song_id: int) -> None:
    for o in owners:
        db.set_library_items(o, [song_id], "added", via="dedup")


def _trash(st, row: dict, reason: str) -> Optional[int]:
    path = row["file_path"]
    if not os.path.exists(path):
        return None
    size = _size(path)
    dest = move_to_trash(st.config, path)
    return st.db.record_trash(row["id"], path, dest, size, reason)


# -- Keep -----------------------------------------------------------------------
def plan_keep(db, keep_id: int, link_ids: list[int]) -> dict:
    """What *Keep this one* does: ``keep_id`` becomes the song; the other files
    of its group (and of ``link_ids``, linked first) go to the trash."""
    members: dict = {}
    for tid in [keep_id, *link_ids]:
        for m in db.cluster_of(tid):
            members[m["id"]] = m
    keep = members.get(int(keep_id))
    if keep is None:
        raise LookupError("No such track.")
    others = [m for i, m in members.items() if i != keep["id"]]
    trash = [m for m in others if not m.get("locked") and os.path.exists(m["file_path"])]
    locked = [m for m in others if m.get("locked")]
    songs = [m for m in members.values() if m.get("canonical_id") is None]
    risk: set = set()
    for s in songs:
        risk.update(_at_risk(db, s, keep.get("folder_id"), list(members.values())))
    return {"keep": keep, "trash": trash, "locked": locked, "link": others,
            "libraries": sorted(risk),
            "summary": {"files": len(trash), "bytes": sum(_size(m["file_path"]) for m in trash),
                        "locked": len(locked), "libraries": len(risk)}}


def do_keep(st, keep_id: int, link_ids: list[int]) -> dict:
    db = st.db
    plan = plan_keep(db, keep_id, link_ids)
    keep = plan["keep"]
    for m in plan["link"]:
        if m.get("canonical_id") is None:
            db.link_copy(m["id"], keep["id"], "manual")
    db.make_canonical(keep["id"], pinned=True)
    _keep_libraries(db, plan["libraries"], keep["id"])
    trashed = [i for i in (_trash(st, m, "keep") for m in plan["trash"]) if i]
    return {**plan["summary"], "trashed": len(trashed)}


# -- Consolidate ------------------------------------------------------------------
def plan_consolidate(st, track_id: int) -> dict:
    db = st.db
    cluster = db.cluster_of(track_id)
    if not cluster:
        raise LookupError("No such track.")
    song = cluster[0]
    main = db.main_folder()
    if main is None:
        raise ValueError("There is no main folder.")
    if song.get("folder_id") == main["id"]:
        return {"song": song, "to": None, "libraries": [],
                "summary": {"moves": 0, "libraries": 0, "already": True}}
    if not os.path.exists(song["file_path"]):
        raise ValueError("The song's file is missing.")
    ext = os.path.splitext(song["file_path"])[1]
    rel = path_template.render(st.config.get("path_template")
                               or "{AlbumArtist}/{Album}/{TrackNo:02d} - {Title}.{ext}", song, ext)
    dest = path_template.unique_path(main["path"], rel)
    risk = _at_risk(db, song, main["id"], cluster)
    return {"song": song, "to": dest, "folder": main, "libraries": risk,
            "summary": {"moves": 1, "libraries": len(risk), "already": False}}


def do_consolidate(st, track_id: int) -> dict:
    db = st.db
    plan = plan_consolidate(st, track_id)
    if not plan["to"]:
        return {**plan["summary"], "to": None}
    song, dest = plan["song"], plan["to"]
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.move(song["file_path"], dest)
    db.move_track_path(song["file_path"], dest)
    db.set_track_folder(song["id"], plan["folder"]["id"])
    with db._connect() as conn:
        try:
            conn.execute("UPDATE grabber_requests SET path = ? WHERE path = ?",
                         (dest, song["file_path"]))
            conn.commit()
        except Exception:               # no grabber_requests table: nothing to move
            pass
    _keep_libraries(db, plan["libraries"], song["id"])
    return {**plan["summary"], "to": dest}


# -- Clean up (bulk) --------------------------------------------------------------
def plan_cleanup(db) -> dict:
    groups, files, locked, size = [], 0, 0, 0
    for sid in db.linked_songs():
        cluster = db.cluster_of(sid)
        copies = cluster[1:]
        trash = [m for m in copies if not m.get("locked") and os.path.exists(m["file_path"])]
        locked += sum(1 for m in copies if m.get("locked"))
        if not trash:
            continue
        files += len(trash)
        size += sum(_size(m["file_path"]) for m in trash)
        groups.append({"song": cluster[0], "trash": trash})
    # The song stays where it is, so no library changes; say how many accounts
    # hold these songs (they keep them).
    paths = [g["song"]["file_path"] for g in groups]
    holders = sum(1 for o in _owners(db)
                  if paths and db.visible_among(db.library_scope(o), paths))
    return {"groups": groups,
            "summary": {"groups": len(groups), "files": files, "bytes": size,
                        "locked": locked, "libraries": holders}}


def do_cleanup(st) -> dict:
    plan = plan_cleanup(st.db)
    trashed = 0
    for g in plan["groups"]:
        for m in g["trash"]:
            if _trash(st, m, "cleanup"):
                trashed += 1
    return {**plan["summary"], "trashed": trashed}


# -- Restore ------------------------------------------------------------------------
def restore(st, item_id: int) -> dict:
    db = st.db
    it = db.get_trash_item(item_id)
    if it is None or it.get("restored_at"):
        raise LookupError("Nothing to restore.")
    if not os.path.exists(it["trash_path"]):
        raise LookupError("The file is no longer in the trash.")
    if os.path.exists(it["original_path"]):
        raise FileExistsError("Another file is at that path now.")
    os.makedirs(os.path.dirname(it["original_path"]), exist_ok=True)
    shutil.move(it["trash_path"], it["original_path"])
    db.mark_trash_restored(item_id)
    return {"path": it["original_path"]}


# -- Compare ------------------------------------------------------------------------
def compare(db, track_ids: list[int]) -> list[dict]:
    """File facts for the compare view, with each file's audio similarity to
    the first one (1 - fingerprint bit-error rate)."""
    rows = [db.get_track_by_id(t) for t in track_ids]
    rows = [r for r in rows if r]
    folders = {f["id"]: f["name"] for f in db.list_folders()}
    first = rows[0] if rows else None
    out = []
    for r in rows:
        size = _size(r["file_path"])
        dur = r.get("duration_ms") or 0
        sim = None
        fresh = r.get("fingerprint") and r.get("fingerprint_hash") == r.get("file_hash")
        if first is not None and r is not first and fresh \
                and first.get("fingerprint") and first.get("fingerprint_hash") == first.get("file_hash"):
            ber = fpmod.bit_error_rate(first["fingerprint"], r["fingerprint"])
            sim = None if ber is None else round(1 - ber, 3)
        out.append({
            "id": r["id"], "file_path": r["file_path"],
            "format": os.path.splitext(r["file_path"])[1].lstrip(".").lower(),
            "size": size, "duration_ms": dur,
            "bitrate_kbps": round(size * 8 / dur) if dur and size else None,
            "folder": folders.get(r.get("folder_id")),
            "role": "copy" if r.get("canonical_id") else "song",
            "linked_reason": r.get("linked_reason"),
            "bpm": r.get("bpm"), "bpm_dr": r.get("bpm_dr"), "bpm_es": r.get("bpm_es"),
            "bpm_lb": r.get("bpm_lb"), "locked": bool(r.get("locked")),
            "similarity": sim,
        })
    return out
