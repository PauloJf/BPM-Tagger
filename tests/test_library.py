"""Per-account libraries (docs/plans/users-and-libraries.md, step 5):
rules plus exceptions, the migration of existing accounts, the scope everywhere,
and a leak test (an account cannot list, stream or read outside its library)."""

import os
import sqlite3

import pytest

from bpm_tagger.db import BPMDatabase
from bpm_tagger.db.library import LibraryScope


def _ids(db, owner):
    scope = db.library_scope(owner)
    return None if scope is None else {r for r in db.visible_paths(scope)}


# ── the DB layer (core) ──────────────────────────────────────────────────────

@pytest.mark.core
def test_rules_items_and_removals(tmp_path):
    db = BPMDatabase(str(tmp_path / "l.db"))
    conn = sqlite3.connect(db.db_path)
    for p in ("/m/a.mp3", "/m/b.mp3", "/m/c.mp3"):
        conn.execute("INSERT INTO tracks (file_path, status) VALUES (?, 'done')", (p,))
    conn.execute("INSERT INTO playlists (id, name, source) VALUES (9, 'P', 'local')")
    conn.execute("INSERT INTO playlist_tracks (playlist_id, position, title, matched_file_path, "
                 "match_status) VALUES (9, 0, 'a', '/m/a.mp3', 'have')")
    conn.commit()
    conn.close()
    pid = db.add_player("kid", "x", library_rules=[])
    owner = f"player:{pid}"
    assert _ids(db, owner) == set()                              # empty library
    db.set_library_rules(owner, [{"kind": "playlist", "ref": 9}])
    assert _ids(db, owner) == {"/m/a.mp3"}
    b = db.track_id_for_path("/m/b.mp3")
    db.set_library_items(owner, [b], "added")
    assert _ids(db, owner) == {"/m/a.mp3", "/m/b.mp3"}
    db.set_library_rules(owner, [{"kind": "all"}])
    assert db.library_scope(owner) is None                       # everything: no clause
    db.set_library_items(owner, [db.track_id_for_path("/m/c.mp3")], "removed")
    assert _ids(db, owner) == {"/m/a.mp3", "/m/b.mp3"}           # a removal beats a rule
    s = db.library_summary(owner)
    assert s["tracks"] == 2 and s["added"] == 1 and s["removed"] == 1
    db.delete_player(pid)
    assert db.library_rules(owner) == []
    with pytest.raises(ValueError):
        db.set_library_rules(owner, [{"kind": "bogus"}])


@pytest.mark.core
def test_folder_rules_and_linked_copies(tmp_path):
    music = tmp_path / "music"
    other = tmp_path / "other"
    music.mkdir()
    other.mkdir()
    (other / "x.mp3").write_bytes(b"x")
    db = BPMDatabase(str(tmp_path / "l.db"))
    db.ensure_main_folder(str(music))
    fid = db.add_folder("Other", str(other))["id"]
    conn = sqlite3.connect(db.db_path)
    a = str(music / "a.mp3")
    x = str(other / "x.mp3")
    for p in (a, x):
        conn.execute("INSERT INTO tracks (file_path, status, isrc, duration_ms) "
                     "VALUES (?, 'done', 'I', 1000)", (p,))
    conn.commit()
    conn.close()
    pid = db.add_player("m", "x", role="member", library_rules=[{"kind": "folder", "ref": fid}])
    owner = f"player:{pid}"
    assert _ids(db, owner) == {x}
    db.run_linking()                         # one becomes a copy of the other
    visible = _ids(db, owner)
    assert len(visible) <= 1                 # a copy is never listed in its own right


@pytest.mark.core
def test_existing_accounts_keep_what_they_saw(tmp_path):
    """The migration: members and full-access players see everything, a
    playlist-scoped player its playlists."""
    path = str(tmp_path / "old.db")
    db = BPMDatabase(path)
    full = db.add_player("full", "x", full_access=True)
    scoped = db.add_player("kid", "x", playlist_ids=[4, 5])
    member = db.add_player("mem", "x", role="member")
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE library_rules")
    conn.execute("DROP TABLE library_items")
    conn.commit()
    conn.close()
    db = BPMDatabase(path)                   # re-open: the migration runs once
    assert db.library_rules("admin") == [{"kind": "all", "ref": 0}]
    assert db.library_rules(f"player:{full}") == [{"kind": "all", "ref": 0}]
    assert db.library_rules(f"player:{member}") == [{"kind": "all", "ref": 0}]
    assert db.library_rules(f"player:{scoped}") == [{"kind": "playlist", "ref": 4},
                                                    {"kind": "playlist", "ref": 5}]
    # Editing a kiosk player the old way keeps its rules in step.
    db.update_player(scoped, playlist_ids=[6], full_access=True)
    assert db.library_rules(f"player:{scoped}") == [{"kind": "all", "ref": 0},
                                                    {"kind": "playlist", "ref": 6}]
    assert isinstance(db.library_scope("player:999"), LibraryScope)  # no rules: nothing


# ── the web and Subsonic layers ──────────────────────────────────────────────

def _setup(base_config):
    from test_subsonic import _app, _flac, _insert, _login
    app = _app(base_config)
    admin = app.test_client()
    csrf = _login(admin)
    music = base_config["music_dir"]
    paths = [os.path.join(music, "A", f"{n}.flac") for n in ("in", "out")]
    for p in paths:
        _flac(p)
    tin = _insert(base_config["db_path"], paths[0], title="In", artist="A", album="Al",
                  album_artist="A", duration_ms=1000, bpm=160.0)
    tout = _insert(base_config["db_path"], paths[1], title="Out", artist="A", album="Al",
                   album_artist="A", duration_ms=1000, bpm=160.0)
    db = app.extensions["state"].db
    return app, admin, csrf, db, paths, (tin, tout)


def _account(app, admin, csrf, name, role, library, rules=None):
    body = {"username": name, "password": "longpass1", "role": role, "library": library}
    if rules is not None:
        body["library_rules"] = rules
    r = admin.post("/api/players", headers=csrf, json=body)
    assert r.status_code == 200, r.get_json()
    pid = r.get_json()["player"]["id"]
    c = app.test_client()
    assert c.post("/api/login", json={"username": name, "password": "longpass1"}).status_code == 200
    return pid, c, {"X-CSRF-Token": c.get("/api/me").get_json()["csrf_token"]}


def test_create_account_with_a_library_choice(base_config):
    app, admin, csrf, db, _paths, _ids_ = _setup(base_config)
    pid, _c, _h = _account(app, admin, csrf, "emma", "member", "empty")
    assert db.library_rules(f"player:{pid}") == []
    r = admin.post("/api/players", headers=csrf, json={
        "username": "bad", "password": "longpass1", "library": "custom",
        "library_rules": [{"kind": "all"}]})
    assert r.status_code == 400
    accounts = admin.get("/api/library/accounts").get_json()["accounts"]
    assert [a["username"] for a in accounts] == ["emma"] and accounts[0]["tracks"] == 0


def test_member_adds_and_removes_and_filters(base_config):
    app, admin, csrf, db, paths, _ = _setup(base_config)
    pid, c, h = _account(app, admin, csrf, "mia", "member", "empty")
    rows = c.get("/api/tracks").get_json()["tracks"]          # the pool, marked
    assert {r["file_path"]: r["in_library"] for r in rows} == {paths[0]: False, paths[1]: False}
    assert c.get("/api/tracks?library=mine").get_json()["total"] == 0
    r = c.post("/api/library/items", headers=h, json={"paths": [paths[0]], "action": "add"})
    assert r.get_json()["tracks"] == 1
    mine = c.get("/api/tracks?library=mine").get_json()["tracks"]
    assert [t["file_path"] for t in mine] == [paths[0]]
    # Members can't touch rules or other accounts.
    assert c.post("/api/library/rules", headers=h, json={"owner": f"player:{pid}",
                                                          "rules": [{"kind": "all"}]}).status_code == 403
    assert c.post("/api/library/items", headers=h, json={"paths": [paths[1]], "action": "add",
                                                          "owner": "admin"}).status_code == 403
    # The admin edits anyone's rules.
    r = admin.post("/api/library/rules", headers=csrf,
                   json={"owner": f"player:{pid}", "rules": [{"kind": "all"}]})
    assert r.get_json()["whole_pool"] is True
    c.post("/api/library/items", headers=h, json={"paths": [paths[1]], "action": "remove"})
    assert c.get("/api/library").get_json()["tracks"] == 1


def test_leak_a_player_cannot_reach_outside_its_library(base_config):
    """Endpoint-wide: list, stream and read, on the web and over Subsonic."""
    app, admin, csrf, db, paths, (tin, tout) = _setup(base_config)
    pid, c, h = _account(app, admin, csrf, "kiosk", "player", "empty")
    db.set_library_items(f"player:{pid}", [tin], "added")
    owner = f"player:{pid}"
    # web: stream, lyrics, waveform
    assert c.get("/audio", query_string={"path": paths[0]}).status_code == 200
    assert c.get("/audio", query_string={"path": paths[1]}).status_code == 403
    for url in ("/api/track/lyrics", "/api/waveform"):
        r = c.get(url, query_string={"path": paths[1]})
        assert r.status_code in (403, 404), (url, r.status_code)
    # web: the library listing and the Listen library source stay scoped
    assert c.get("/api/tracks").status_code == 403          # players never see the pool
    # Subsonic
    key = admin.post(f"/api/subsonic/accounts/{owner}/api-key", headers=csrf).get_json()["api_key"]
    anon = app.test_client()

    def sub(method, **params):
        r = anon.get(f"/rest/{method}", query_string={"apiKey": key, "v": "1.16.1", "c": "t",
                                                       "f": "json", **params})
        return r

    songs = sub("search3", query="", songCount=50).get_json()["subsonic-response"]["searchResult3"]
    assert [s["title"] for s in songs.get("song", [])] == ["In"]
    assert sub("stream", id=f"tr-{tout}").status_code == 200
    assert sub("stream", id=f"tr-{tout}").get_json()["subsonic-response"]["status"] == "failed"
    assert sub("getSong", id=f"tr-{tout}").get_json()["subsonic-response"]["status"] == "failed"
    assert sub("getSong", id=f"tr-{tin}").get_json()["subsonic-response"]["status"] == "ok"
    folders = sub("getMusicFolders").get_json()["subsonic-response"]["musicFolders"]["musicFolder"]
    assert [f["name"] for f in folders] == ["Music"]       # a kiosk gets no "All music"


def test_member_subsonic_folders(base_config):
    app, admin, csrf, db, paths, (tin, _tout) = _setup(base_config)
    pid, _c, _h = _account(app, admin, csrf, "mo", "member", "empty")
    db.set_library_items(f"player:{pid}", [tin], "added")
    key = admin.post(f"/api/subsonic/accounts/player:{pid}/api-key",
                     headers=csrf).get_json()["api_key"]
    anon = app.test_client()

    def sub(method, **params):
        return anon.get(f"/rest/{method}", query_string={"apiKey": key, "v": "1.16.1", "c": "t",
                                                          "f": "json", **params}).get_json()["subsonic-response"]

    names = [f["name"] for f in sub("getMusicFolders")["musicFolders"]["musicFolder"]]
    assert names == ["My library", "All music"]
    mine = sub("search3", query="", songCount=50)["searchResult3"].get("song", [])
    pool = sub("search3", query="", songCount=50, musicFolderId=2)["searchResult3"].get("song", [])
    assert [s["title"] for s in mine] == ["In"] and len(pool) == 2


# ── the admin's own library ──────────────────────────────────────────────────

def test_admin_has_a_library_of_their_own(base_config):
    """The admin starts with everything (nothing changes), can narrow their own
    library, and keeps the whole pool for their tools."""
    app, admin, csrf, db, paths, (tin, tout) = _setup(base_config)
    assert db.library_scope("admin") is None                      # starts as the whole pool
    assert admin.get("/api/library").get_json()["whole_pool"] is True
    r = admin.post("/api/library/rules", headers=csrf, json={"owner": "admin", "rules": []})
    assert r.status_code == 200 and r.get_json()["tracks"] == 0
    assert isinstance(db.library_scope("admin"), LibraryScope)
    # "All music" (the default view) is still the pool; "My library" is theirs.
    rows = admin.get("/api/tracks").get_json()["tracks"]
    assert {r["file_path"]: r["in_library"] for r in rows} == {paths[0]: False, paths[1]: False}
    assert admin.get("/api/tracks?library=mine").get_json()["total"] == 0
    r = admin.post("/api/library/items", headers=csrf, json={"paths": [paths[0]], "action": "add"})
    assert r.get_json()["tracks"] == 1
    assert [t["file_path"] for t in admin.get("/api/tracks?library=mine").get_json()["tracks"]] \
        == [paths[0]]
    # Listen's library source follows it.
    lib = admin.get("/api/listen/queue?playlist=library").get_json()
    assert [t["path"] for t in lib["tracks"]] == [paths[0]]
    # Back to everything.
    r = admin.post("/api/library/rules", headers=csrf,
                   json={"owner": "admin", "rules": [{"kind": "all"}]})
    assert r.get_json()["whole_pool"] is True


def test_admin_sees_every_playlist_entry_whatever_their_library(base_config):
    app, admin, csrf, db, paths, (tin, tout) = _setup(base_config)
    pl = admin.post("/api/playlists", headers=csrf, json={"name": "Mix"}).get_json()
    pid = (pl.get("playlist") or pl)["id"]
    admin.post(f"/api/playlists/{pid}/tracks", headers=csrf, json={"paths": paths})
    before = admin.get(f"/api/playlists/{pid}/tracks").get_json()
    db.set_library_rules("admin", [])                             # an empty library of their own
    after = admin.get(f"/api/playlists/{pid}/tracks").get_json()
    assert after == before


def test_admin_subsonic_folders_once_narrowed(base_config):
    app, admin, csrf, db, paths, (tin, _tout) = _setup(base_config)
    from bpm_tagger.web.subsonic.auth import principal_for
    with app.app_context():
        _admin_folders(db, tin, principal_for)


def _admin_folders(db, tin, principal_for):
    assert principal_for(db, "admin").library_folders is False    # whole pool: one folder
    db.set_library_rules("admin", [])
    db.set_library_items("admin", [tin], "added")
    who = principal_for(db, "admin")
    assert who.library_folders is True and who.scope is not None
    assert principal_for(db, "admin", "2").scope is None          # "All music"
