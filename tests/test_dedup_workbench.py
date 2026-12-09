"""The Duplicates workbench (docs/plans/users-and-libraries.md, step 7): Keep,
Consolidate and the bulk clean-up move files. Each dry run must match what the
action does, every trashed file must come back, and no account loses a song."""

import os

import pytest

from bpm_tagger.bpm import fingerprint as fp


@pytest.fixture
def bench(base_config, tmp_path):
    from test_library import _account
    from test_subsonic import _app, _flac, _insert, _login

    app = _app(base_config)
    admin = app.test_client()
    csrf = _login(admin)
    db = app.extensions["state"].db
    main = db.ensure_main_folder(base_config["music_dir"])
    nas_dir = str(tmp_path / "nas")
    os.makedirs(nas_dir, exist_ok=True)
    nas = db.add_folder("nas", nas_dir)

    def add(folder, rel, **cols):
        path = os.path.join(folder["path"], *rel.split("/"))
        _flac(path)
        tid = _insert(base_config["db_path"], path, folder_id=folder["id"], duration_ms=1000,
                      title=cols.pop("title", "Song"), artist="A", album="Al", album_artist="A",
                      track_no=1, **cols)
        return tid, path

    pid, member, mh = _account(app, admin, csrf, "nina", "member", "custom",
                               [{"kind": "folder", "ref": nas["id"]}])
    return {"app": app, "admin": admin, "csrf": csrf, "db": db, "main": main, "nas": nas,
            "add": add, "nina": f"player:{pid}", "member": (member, mh)}


def _post(b, url, **body):
    r = b["admin"].post(url, headers=b["csrf"], json=body)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _rating(b, owner, path):
    import sqlite3
    conn = sqlite3.connect(b["db"].db_path)
    row = conn.execute("SELECT r.rating FROM track_ratings r JOIN tracks t ON t.id = r.track_id "
                       "WHERE r.owner = ? AND t.file_path = ?", (owner, path)).fetchone()
    conn.close()
    return row[0] if row else None


def _sees(b, owner, path):
    return b["db"].track_visible(b["db"].library_scope(owner), path)


def test_keep_dry_run_matches_and_libraries_keep_the_song(bench):
    b = bench
    nas_id, nas_path = b["add"](b["nas"], "x/song.flac")         # the song nina sees
    main_id, main_path = b["add"](b["main"], "A/Al/01 - Song.flac")
    b["db"].set_rating(b["nina"], nas_path, 5)
    assert _sees(b, b["nina"], nas_path)

    dry = _post(b, "/api/dedup/keep", keep=main_id, link=[nas_id], dry_run=True)
    assert dry["files"] == 1 and dry["libraries"] == 1
    assert dry["bytes"] == os.path.getsize(nas_path)
    assert [t["file_path"] for t in dry["trash"]] == [nas_path]
    assert os.path.exists(nas_path)                              # nothing moved yet

    done = _post(b, "/api/dedup/keep", keep=main_id, link=[nas_id])
    assert done["trashed"] == dry["files"] and done["libraries"] == dry["libraries"]
    assert not os.path.exists(nas_path)
    assert _sees(b, b["nina"], main_path)                        # kept through an item
    assert _rating(b, b["nina"], main_path) == 5         # the rating moved too

    items = b["admin"].get("/api/dedup/trash").get_json()["items"]
    assert [i["original_path"] for i in items] == [nas_path]
    _post(b, "/api/dedup/trash/restore", id=items[0]["id"])
    assert os.path.exists(nas_path)
    copies = b["admin"].get("/api/dedup").get_json()["copies"]
    assert [c["file_path"] for c in copies] == [nas_path]        # a hidden copy again


def test_locked_files_are_never_trashed(bench):
    b = bench
    keep, _ = b["add"](b["main"], "A/k.flac")
    locked, lpath = b["add"](b["nas"], "l.flac", locked=1)
    dry = _post(b, "/api/dedup/keep", keep=keep, link=[locked], dry_run=True)
    assert dry["files"] == 0 and dry["locked"] == 1
    _post(b, "/api/dedup/keep", keep=keep, link=[locked])
    assert os.path.exists(lpath)


def test_consolidate_moves_into_the_main_folder(bench):
    b = bench
    tid, path = b["add"](b["nas"], "loose/whatever.flac", title="Tune")
    b["db"].set_rating(b["nina"], path, 4)
    dry = _post(b, "/api/dedup/consolidate", track_id=tid, dry_run=True)
    assert dry["moves"] == 1 and dry["libraries"] == 1
    expected = os.path.join(b["main"]["path"], "A", "Al", "01 - Tune.flac")
    assert os.path.normcase(dry["to"]) == os.path.normcase(expected)
    done = _post(b, "/api/dedup/consolidate", track_id=tid)
    assert done["to"] == dry["to"] and os.path.exists(done["to"]) and not os.path.exists(path)
    row = b["db"].get_track_by_id(tid)
    assert row["file_path"] == done["to"] and row["folder_id"] == b["main"]["id"]
    assert _rating(b, b["nina"], done["to"]) == 4        # same row, same history
    assert _sees(b, b["nina"], done["to"])
    again = _post(b, "/api/dedup/consolidate", track_id=tid, dry_run=True)
    assert again["already"] and again["moves"] == 0


def test_bulk_cleanup_dry_run_matches_and_is_recoverable(bench):
    b = bench
    db = b["db"]
    paths = []
    for n in range(2):
        song, _ = b["add"](b["main"], f"A/s{n}.flac", title=f"S{n}")
        copy, cpath = b["add"](b["nas"], f"c{n}.flac", title=f"S{n}")
        db.link_copy(copy, song, "manual")
        paths.append(cpath)
    song, _ = b["add"](b["main"], "A/s9.flac", title="S9")
    locked, lpath = b["add"](b["nas"], "c9.flac", title="S9", locked=1)
    db.link_copy(locked, song, "manual")

    dry = _post(b, "/api/dedup/cleanup", dry_run=True)
    assert (dry["groups"], dry["files"], dry["locked"]) == (2, 2, 1)
    assert dry["bytes"] == sum(os.path.getsize(p) for p in paths)
    done = _post(b, "/api/dedup/cleanup")
    assert done["trashed"] == dry["files"]
    assert not any(os.path.exists(p) for p in paths) and os.path.exists(lpath)
    assert _post(b, "/api/dedup/cleanup", dry_run=True)["files"] == 0

    for it in b["admin"].get("/api/dedup/trash").get_json()["items"]:
        _post(b, "/api/dedup/trash/restore", id=it["id"])
    assert all(os.path.exists(p) for p in paths)


def test_compare_reports_files_and_audio_similarity(bench):
    b = bench
    a, _ = b["add"](b["main"], "A/a.flac")
    c, _ = b["add"](b["nas"], "a.flac")
    import numpy as np
    raw = np.random.default_rng(3).integers(0, 2**32, 900, dtype=np.uint64).astype(np.uint32)
    enc = fp.encode(raw)
    for tid in (a, c):
        row = b["db"].get_track_by_id(tid)
        b["db"].set_fingerprint(row["file_path"], enc, row["file_hash"])
    files = b["admin"].get(f"/api/dedup/compare?id={a}&id={c}").get_json()["files"]
    assert [f["folder"] for f in files] == [b["main"]["name"], "nas"]
    assert files[0]["format"] == "flac" and files[0]["similarity"] is None
    assert files[1]["similarity"] == 1.0


def test_members_cannot_use_the_workbench(bench):
    b = bench
    tid, _ = b["add"](b["main"], "A/m.flac")
    member, mh = b["member"]
    assert member.post("/api/dedup/cleanup", headers=mh, json={"dry_run": True}).status_code == 403
    assert member.post("/api/dedup/keep", headers=mh, json={"keep": tid}).status_code == 403
