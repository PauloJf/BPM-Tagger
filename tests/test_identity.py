"""Song identity groundwork (docs/plans/users-and-libraries.md, step 2): plays
keyed by track id, aliases for retired ids, app-made moves in place."""

import sqlite3
import pytest

from bpm_tagger.db import BPMDatabase

pytestmark = pytest.mark.core


def _add(path_db, path, **cols):
    conn = sqlite3.connect(path_db)
    keys = ["file_path", "status", *cols]
    cur = conn.execute(f"INSERT INTO tracks ({', '.join(keys)}) VALUES ({', '.join('?' * len(keys))})",
                       [path, "done", *cols.values()])
    conn.commit()
    conn.close()
    return cur.lastrowid


@pytest.fixture
def db(tmp_path):
    return BPMDatabase(str(tmp_path / "t.db"))


def test_play_carries_the_track_id(db):
    tid = _add(db.db_path, "/m/a.mp3", title="A")
    eid = db.record_play_event("admin", "/m/a.mp3")
    assert db.get_play_event(eid)["track_id"] == tid
    assert db.get_play_event(db.record_play_event("admin", "/m/gone.mp3"))["track_id"] is None


def test_existing_plays_are_backfilled(tmp_path):
    path = str(tmp_path / "old.db")
    BPMDatabase(path)
    conn = sqlite3.connect(path)
    conn.execute("INSERT INTO tracks (file_path, status) VALUES ('/m/a.mp3', 'done')")
    conn.execute("INSERT INTO play_events (owner, file_path, played_at) VALUES ('admin', '/m/a.mp3', 'x')")
    conn.execute("DROP TRIGGER trg_pe_track_id")
    conn.execute("DROP INDEX idx_pe_owner_track")
    conn.execute("DROP INDEX idx_pe_track")
    conn.execute("ALTER TABLE play_events DROP COLUMN track_id")   # an older database
    conn.commit()
    conn.close()
    d = BPMDatabase(path)
    assert d.list_play_events()[0]["track_id"] == d.track_id_for_path("/m/a.mp3")


def test_plays_and_matches_follow_a_move(db):
    tid = _add(db.db_path, "/m/a.mp3", title="A", artist="X")
    db.record_play_event("player:1", "/m/a.mp3")
    conn = sqlite3.connect(db.db_path)
    conn.execute("INSERT INTO playlists (id, source, name) VALUES (1, 'local', 'p')")
    conn.execute("INSERT INTO playlist_tracks (playlist_id, matched_file_path) VALUES (1, '/m/a.mp3')")
    conn.commit()
    conn.close()

    assert db.move_track_path("/m/a.mp3", "/m/X/a.mp3") == tid
    assert db.track_id_for_path("/m/X/a.mp3") == tid
    assert db.owner_played_paths("player:1") == {"/m/X/a.mp3"}
    assert db.count_new_for_owner("player:1") == 0
    conn = sqlite3.connect(db.db_path)
    assert conn.execute("SELECT matched_file_path FROM playlist_tracks").fetchone()[0] == "/m/X/a.mp3"
    conn.close()
    top = db.stats_top_since(None, "player:1")["track"]
    assert top["path"] == "/m/X/a.mp3" and top["title"] == "A"


def test_move_onto_an_existing_row_aliases_the_old_id(db):
    old = _add(db.db_path, "/m/a.mp3")
    new = _add(db.db_path, "/m/b.mp3")
    db.record_play_event("admin", "/m/a.mp3")
    db.set_rating("player:2", "/m/a.mp3", 5)
    assert db.move_track_path("/m/a.mp3", "/m/b.mp3") == new
    assert db.resolve_track_id(old) == new
    assert db.list_play_events()[0]["track_id"] == new
    assert db.get_track_by_id(old)["id"] == new
    assert db.subsonic_tracks_by_ids([old, new]).keys() == {old, new}
    assert db.owner_marks("player:2") == {"/m/b.mp3": (5, False)}


def test_aliases_stay_flat_and_resolve(db):
    a, b, c = (_add(db.db_path, f"/m/{n}.mp3") for n in "abc")
    db.add_track_alias(a, b)
    db.add_track_alias(b, c)
    assert db.resolve_track_ids([a, b, c]) == {a: c, b: c, c: c}
    db.add_track_alias(c, a)          # would loop back: a stops being an alias
    assert db.resolve_track_id(a) == a and db.resolve_track_id(c) == a


def test_tag_edit_rename_keeps_the_id(db):
    tid = _add(db.db_path, "/m/a.mp3")
    db.update_track_metadata("/m/a.mp3", "/m/Artist/a.mp3", {"title": "T"}, "1:2")
    row = db.get_track("/m/Artist/a.mp3")
    assert row["id"] == tid and row["title"] == "T"


def test_watcher_move_keeps_the_track(db):
    from types import SimpleNamespace

    from bpm_tagger.scan.watcher import WatchHandler
    tid = _add(db.db_path, "/m/a.mp3")
    h = WatchHandler(SimpleNamespace(db=db, config={"extensions": {".mp3"}}))
    h.on_moved(SimpleNamespace(is_directory=False, src_path="/m/a.mp3", dest_path="/m/b.mp3"))
    assert db.track_id_for_path("/m/b.mp3") == tid
    h.on_moved(SimpleNamespace(is_directory=False, src_path="/m/b.mp3", dest_path="/m/b.txt"))
    assert db.get_track("/m/b.mp3")["status"] == "deleted"


def test_unknown_id_is_not_found(db):
    assert db.get_track_by_id(9999) is None
    assert db.resolve_track_id(9999) == 9999
