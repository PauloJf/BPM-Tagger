"""Member playlists (docs/plans/users-and-libraries.md, step 6, D5): members
own Local playlists, private until shared; entries are filtered by the viewer's
library; Subsonic writes open up to owners."""

import pytest

from test_library import _account, _setup


@pytest.fixture
def world(base_config):
    app, admin, csrf, db, paths, (tin, tout) = _setup(base_config)
    aid, a, ah = _account(app, admin, csrf, "ann", "member", "all")
    bid, b, bh = _account(app, admin, csrf, "bob", "member", "empty")
    db.set_library_items(f"player:{bid}", [tin], "added")       # bob's library: "In" only
    return {"app": app, "admin": admin, "csrf": csrf, "db": db, "paths": paths,
            "ids": (tin, tout), "ann": (aid, a, ah), "bob": (bid, b, bh)}


def _names(client):
    return {p["name"] for p in client.get("/api/playlists").get_json()["playlists"]}


def test_member_playlist_is_private_until_shared(world):
    _aid, a, ah = world["ann"]
    _bid, b, bh = world["bob"]
    admin, csrf = world["admin"], world["csrf"]
    admin.post("/api/playlists", headers=csrf, json={"name": "Global"})
    r = a.post("/api/playlists", headers=ah, json={"name": "Ann's"})
    assert r.status_code == 200
    pid = r.get_json()["playlist"]["id"]
    assert r.get_json()["playlist"]["owner"].startswith("player:")
    assert _names(a) == {"Global", "Ann's"}
    assert _names(b) == {"Global"}                                 # private
    assert b.get(f"/api/playlists/{pid}/tracks").status_code == 404
    assert "Ann's" in _names(admin)                                # the admin sees all
    mine = [p for p in a.get("/api/playlists").get_json()["playlists"] if p["name"] == "Ann's"][0]
    assert mine["mine"] and mine["editable"] and not mine["shared"]
    assert a.patch(f"/api/playlists/{pid}", headers=ah, json={"shared": True}).status_code == 200
    assert _names(b) == {"Global", "Ann's"}
    shared = [p for p in b.get("/api/playlists").get_json()["playlists"] if p["name"] == "Ann's"][0]
    assert shared["owner_name"] == "ann" and not shared["editable"]


def test_only_the_owner_edits(world):
    _aid, a, ah = world["ann"]
    _bid, b, bh = world["bob"]
    admin, csrf = world["admin"], world["csrf"]
    gid = admin.post("/api/playlists", headers=csrf, json={"name": "Global"}).get_json()["playlist"]["id"]
    pid = a.post("/api/playlists", headers=ah, json={"name": "Ann's", "shared": True}).get_json()["playlist"]["id"]
    p = world["paths"][0]
    assert a.post(f"/api/playlists/{pid}/tracks", headers=ah, json={"paths": [p]}).status_code == 200
    for client, h, target in ((b, bh, pid), (a, ah, gid)):
        assert client.patch(f"/api/playlists/{target}", headers=h, json={"name": "x"}).status_code == 403
        assert client.post(f"/api/playlists/{target}/tracks", headers=h, json={"paths": [p]}).status_code == 403
        assert client.delete(f"/api/playlists/{target}", headers=h).status_code == 403
    assert b.post("/api/playlists", headers=bh, json={"source": "navidrome", "id": "x"}).status_code == 403
    assert a.delete(f"/api/playlists/{pid}", headers=ah).status_code == 200


def test_a_shared_playlist_shows_each_viewer_their_library(world):
    _aid, a, ah = world["ann"]
    _bid, b, _bh = world["bob"]
    pid = a.post("/api/playlists", headers=ah, json={"name": "Both", "shared": True}).get_json()["playlist"]["id"]
    a.post(f"/api/playlists/{pid}/tracks", headers=ah, json={"paths": list(world["paths"])})
    seen_a = [t["local_file_path"] for t in a.get(f"/api/playlists/{pid}/tracks").get_json()["tracks"]]
    seen_b = [t["local_file_path"] for t in b.get(f"/api/playlists/{pid}/tracks").get_json()["tracks"]]
    assert len(seen_a) == 2 and seen_b == [world["paths"][0]]
    assert "Out" not in b.get(f"/api/playlists/{pid}/export.m3u").get_data(as_text=True)


def test_library_rule_cannot_use_a_private_playlist(world):
    aid, a, ah = world["ann"]
    bid, _b, _bh = world["bob"]
    pid = a.post("/api/playlists", headers=ah, json={"name": "Private"}).get_json()["playlist"]["id"]
    admin, csrf = world["admin"], world["csrf"]
    r = admin.post("/api/library/rules", headers=csrf,
                   json={"owner": f"player:{bid}", "rules": [{"kind": "playlist", "ref": pid}]})
    assert r.status_code == 400
    r = admin.post("/api/players", headers=csrf, json={
        "username": "carl", "password": "longpass1", "role": "member", "library": "custom",
        "library_rules": [{"kind": "playlist", "ref": pid}]})
    assert r.status_code == 400
    assert world["db"].get_player_by_username("carl") is None


def test_subsonic_member_writes_their_own(world):
    aid, a, ah = world["ann"]
    bid, _b, _bh = world["bob"]
    admin, csrf = world["admin"], world["csrf"]
    tin, tout = world["ids"]
    keys = {who: admin.post(f"/api/subsonic/accounts/player:{who}/api-key",
                            headers=csrf).get_json()["api_key"] for who in (aid, bid)}
    anon = world["app"].test_client()

    def sub(who, method, **params):
        return anon.get(f"/rest/{method}", query_string={
            "apiKey": keys[who], "v": "1.16.1", "c": "t", "f": "json", **params,
        }).get_json()["subsonic-response"]

    made = sub(aid, "createPlaylist", name="Ann run", songId=[f"tr-{tin}", f"tr-{tout}"])
    assert made["status"] == "ok"
    plid = made["playlist"]["id"]
    assert made["playlist"]["owner"] == "ann" and made["playlist"]["readonly"] is False
    assert made["playlist"]["public"] is False
    assert sub(bid, "getPlaylist", id=plid)["status"] == "failed"         # private
    assert sub(aid, "updatePlaylist", playlistId=plid, public="true")["status"] == "ok"
    seen = sub(bid, "getPlaylist", id=plid)["playlist"]
    assert [e["title"] for e in seen["entry"]] == ["In"] and seen["readonly"] is True
    assert sub(bid, "deletePlaylist", id=plid)["status"] == "failed"
    assert sub(aid, "deletePlaylist", id=plid)["status"] == "ok"
