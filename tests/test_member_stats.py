"""What a member may read from the stats endpoints (Home, the tempo filter and
their run journal), and smart playlists / playlist play data per account."""

import sqlite3

import pytest

from test_library import _account, _setup


@pytest.fixture
def world(base_config):
    app, admin, csrf, db, paths, _ids = _setup(base_config)
    aid, a, ah = _account(app, admin, csrf, "ann", "member", "all")
    bid, _b, _bh = _account(app, admin, csrf, "bob", "member", "all")
    return {"app": app, "admin": admin, "csrf": csrf, "db": db, "paths": paths,
            "ann": (f"player:{aid}", a, ah), "bob": f"player:{bid}"}


def test_member_gets_counts_and_histogram_only(world):
    _o, a, _h = world["ann"]
    assert set(a.get("/api/stats?part=summary").get_json()["summary"]) == {"total", "done"}
    assert a.get("/api/stats?part=bpm").get_json()["bpm_distribution"]
    assert a.get("/api/stats").status_code == 403
    assert a.get("/api/stats/run").status_code == 403
    assert "decode_problems" in world["admin"].get("/api/stats?part=summary").get_json()["summary"]


def test_member_sees_only_their_own_runs(world):
    owner, a, _h = world["ann"]
    db, path = world["db"], world["paths"][0]
    for who in (owner, world["bob"], "admin"):
        db.record_play_event(who, path, duration_ms=1000, run={"source": "library", "target": 160})
    for url in ("/api/stats/runs", "/api/stats/runs?owner=all", f"/api/stats/runs?owner={world['bob']}"):
        assert [r["owner"] for r in a.get(url).get_json()["items"]] == [owner]
    assert len(world["admin"].get("/api/stats/runs").get_json()["items"]) == 3


def test_player_logins_stay_out(world):
    _pid, c, _h = _account(world["app"], world["admin"], world["csrf"], "kio", "player", "all")
    assert c.get("/api/stats?part=summary").status_code == 403
    assert c.get("/api/stats/runs").status_code == 403


def test_me_says_whether_navidrome_is_in_use(world):
    state = world["app"].extensions["state"]
    state.config.update(server_mode="standalone")
    assert world["admin"].get("/api/me").get_json()["navidrome"] is False
    state.config.update(server_mode="companion", navidrome_url="http://n", navidrome_user="u", navidrome_pass="p")
    assert world["admin"].get("/api/me").get_json()["navidrome"] is True


def test_smart_playlist_hides_its_owners_dislikes_not_the_admins(world):
    owner, a, ah = world["ann"]
    one, two = world["paths"]
    world["admin"].post("/api/track/dislike", headers=world["csrf"], json={"path": one, "disliked": True})
    assert a.post("/api/track/dislike", headers=ah, json={"path": two, "disliked": True}).status_code == 200
    pid = a.post("/api/playlists", headers=ah,
                 json={"source": "smart", "name": "All", "rule": {}, "query": {}}).get_json()
    db = world["db"]
    assert db.smart_rule_paths({"filter": ""}, owner) == [one]
    assert db.smart_rule_paths({"filter": ""}, None) == [two]
    # The limit counts what is left after the dislikes.
    assert db.smart_rule_paths({"filter": "", "limit": 1}, None) == [two]
    assert pid


def test_unchanged_smart_playlist_is_not_rewritten(world):
    db = world["db"]
    r = world["admin"].post("/api/playlists", headers=world["csrf"],
                            json={"source": "smart", "name": "S", "rule": {"filter": "no_lyrics"}})
    pid = r.get_json()["playlist"]["id"]
    rows = lambda: [t["id"] for t in db.get_playlist_tracks(pid)]  # noqa: E731
    before = rows()
    assert len(before) == 2
    assert db.refresh_smart_playlist(pid) == 2
    assert rows() == before


def test_last_played_is_the_newer_of_here_and_navidrome(world):
    db, path = world["db"], world["paths"][0]
    pid = world["admin"].post("/api/playlists", headers=world["csrf"],
                              json={"name": "L"}).get_json()["playlist"]["id"]
    world["admin"].post(f"/api/playlists/{pid}/tracks", headers=world["csrf"], json={"paths": [path]})

    def last():
        return next(p for p in db.list_playlists() if p["id"] == pid)["last_played"]

    assert last() is None
    with sqlite3.connect(db.db_path) as conn:
        conn.execute("UPDATE tracks SET last_played='2026-03-01' WHERE file_path=?", (path,))
        conn.execute("INSERT INTO play_events(file_path,played_at,owner) VALUES(?,'2026-01-01','admin')", (path,))
    assert last() == "2026-03-01"
    with sqlite3.connect(db.db_path) as conn:
        conn.execute("INSERT INTO play_events(file_path,played_at,owner) VALUES(?,'2026-05-01','admin')", (path,))
    assert last() == "2026-05-01"


def test_review_rows_carry_the_title(world):
    with sqlite3.connect(world["db"].db_path) as conn:
        conn.execute("UPDATE tracks SET needs_review=1 WHERE file_path=?", (world["paths"][0],))
    rows = world["admin"].get("/api/review").get_json()["tracks"]
    assert "In" in [r["title"] for r in rows]


def test_a_batch_cut_short_by_a_restart_can_be_undone(world):
    db = world["db"]
    cut, empty = db.undo_open("edit", "Cut short"), db.undo_open("edit", "Nothing changed")
    db.undo_note(cut, world["paths"][0], "tags", {"genre": "x"})
    db.undo_close_stale()
    assert db.undo_batch(cut)["status"] == "done"
    assert db.undo_batch(empty) is None
