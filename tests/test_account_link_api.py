"""Attributing music to an account from another app (Music Grabber): the
accounts list, claiming songs the pool already holds, and the Tracks page's
"No owner" filter for songs in nobody's library."""

import os
import sqlite3

import pytest
from conftest import _make_app

from bpm_tagger.text import normalize_artist, normalize_title


@pytest.fixture
def app(base_config):
    return _make_app(base_config)


def _admin(app):
    c = app.test_client()
    assert c.post("/api/login", json={"password": "s3cret"}).status_code == 200
    return c, {"X-CSRF-Token": c.get("/api/me").get_json()["csrf_token"]}


def _key(app, scopes=("ingest",)):
    c, csrf = _admin(app)
    r = c.post("/api/api-keys", json={"name": "Music Grabber", "scopes": list(scopes)}, headers=csrf)
    assert r.status_code == 201
    return {"Authorization": f"Bearer {r.get_json()['secret']}"}


def _db(app):
    return app.extensions["state"].db


def _song(app, rel, title, artist, isrc=None):
    path = os.path.join(app.extensions["state"].config["music_dir"], rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "wb").close()
    conn = sqlite3.connect(_db(app).db_path)
    tid = conn.execute(
        "INSERT INTO tracks (file_path, title, artist, norm_artist, norm_title, isrc, status) "
        "VALUES (?, ?, ?, ?, ?, ?, 'done')",
        (path, title, artist, normalize_artist(artist), normalize_title(title), isrc)).lastrowid
    conn.commit()
    conn.close()
    return tid, path


def _member(app, name, rules=None):
    return f"player:{_db(app).add_player(name, 'x', role='member', library_rules=rules)}"


# ── GET /api/v1/accounts ──────────────────────────────────────────────────────
def test_accounts_needs_an_ingest_key(app):
    assert app.test_client().get("/api/v1/accounts").status_code == 401
    mcp = _key(app, ("mcp",))
    assert app.test_client().get("/api/v1/accounts", headers=mcp).status_code == 401


def test_accounts_lists_the_admin_and_every_account(app):
    ana = _member(app, "Ana", rules=[])
    rui = _member(app, "rui")                     # a member defaults to the whole pool
    r = app.test_client().get("/api/v1/accounts", headers=_key(app))
    assert r.status_code == 200
    by = {a["owner"]: a for a in r.get_json()["accounts"]}
    assert by["admin"]["whole_pool"] is True and by["admin"]["role"] == "admin"
    assert by[ana] == {"owner": ana, "username": "ana", "role": "member", "enabled": True, "whole_pool": False}
    assert by[rui]["whole_pool"] is True
    assert "password_hash" not in str(r.get_json())


# ── POST /api/v1/library-items ────────────────────────────────────────────────
def _claim(app, key, **body):
    return app.test_client().post("/api/v1/library-items", json=body, headers=key)


def test_claim_by_path_isrc_and_title(app):
    key = _key(app)
    ana = _member(app, "ana", rules=[])
    a, _ = _song(app, "A/one.flac", "One", "Artist A")
    b, _ = _song(app, "B/two.flac", "Two", "Artist B", isrc="USAAA0000001")
    c, _ = _song(app, "C/three.flac", "Three (Remastered)", "Artist C")
    r = _claim(app, key, for_owner="ana", tracks=[
        {"path": "A/one.flac"}, {"isrc": "usaaa0000001"}, {"title": "Three", "artist": "artist c"},
        {"title": "Nope", "artist": "Nobody"}, {"path": "../etc/passwd"}])
    assert r.status_code == 200, r.get_json()
    res = [x["result"] for x in r.get_json()["results"]]
    assert res == ["added", "added", "added", "not_found", "not_found"]
    assert r.get_json()["owner"] == ana
    conn = sqlite3.connect(_db(app).db_path)
    rows = set(conn.execute("SELECT track_id, state, via FROM library_items WHERE owner = ?", (ana,)))
    assert rows == {(a, "added", "request"), (b, "added", "request"), (c, "added", "request")}


def test_claim_single_track_at_top_level_and_by_owner_id(app):
    key = _key(app)
    ana = _member(app, "ana", rules=[])
    a, path = _song(app, "one.flac", "One", "Artist A")
    r = _claim(app, key, for_owner=ana, path="one.flac")
    assert r.get_json()["results"] == [{"result": "added", "track_id": a, "file_path": path}]


def test_claim_respects_a_removal_and_records_for_the_admin_too(app):
    key = _key(app)
    ana = _member(app, "ana", rules=[])
    a, _ = _song(app, "one.flac", "One", "Artist A")
    _db(app).set_library_items(ana, [a], "removed")
    assert _claim(app, key, for_owner="ana", path="one.flac").get_json()["results"][0]["result"] \
        == "removed_by_owner"
    assert _db(app).library_item_state(ana, a) == "removed"
    # The admin has a library of their own: a claim is recorded, so it stays if
    # they narrow it later.
    assert _claim(app, key, for_owner="admin", path="one.flac").get_json()["results"][0]["result"] \
        == "added"
    assert _db(app).library_item_state("admin", a) == "added"


def test_claim_errors(app):
    key = _key(app)
    assert _claim(app, {}, for_owner="ana", path="x").status_code == 401
    assert _claim(app, key, for_owner="ghost", path="x").get_json()["error"] == "unknown_owner"
    assert _claim(app, key, path="x").get_json()["error"] == "no_owner"
    _member(app, "ana", rules=[])
    assert _claim(app, key, for_owner="ana", tracks=[]).status_code == 400
    assert _claim(app, key, for_owner="ana", tracks=[{}] * 501).get_json()["error"] == "too_many"


# ── orphans: the Tracks page's "No owner" filter ──────────────────────────────
def _orphans(client):
    body = client.get("/api/tracks?filter=orphan").get_json()
    return {os.path.basename(t["file_path"]) for t in body["tracks"]}, body["orphan_count"]


def test_orphans_are_songs_in_no_accounts_library(app):
    db = _db(app)
    a, _ = _song(app, "a.flac", "A", "X")
    b, pb = _song(app, "b.flac", "B", "X")
    c, pc = _song(app, "c.flac", "C", "X")
    d, _ = _song(app, "d.flac", "D", "X")
    admin, _csrf = _admin(app)
    # No accounts at all: everything is an orphan (the admin doesn't count).
    assert _orphans(admin) == ({"a.flac", "b.flac", "c.flac", "d.flac"}, 4)
    ana = _member(app, "ana", rules=[])
    db.set_library_items(ana, [a], "added")                       # added by hand
    pid = db.add_local_playlist("Run")
    db.add_track_to_local_playlist(pid, pb)
    rui = _member(app, "rui", rules=[{"kind": "playlist", "ref": pid}])   # via a playlist rule
    assert _orphans(admin) == ({"c.flac", "d.flac"}, 2)
    # An "all" library covers everything except what that account removed.
    eva = _member(app, "eva")
    db.set_library_items(eva, [c], "removed")
    assert _orphans(admin) == ({"c.flac"}, 1)
    assert rui and pc


def test_orphan_filter_is_admin_only(app):
    _song(app, "a.flac", "A", "X")
    admin, csrf = _admin(app)
    r = admin.post("/api/players", headers=csrf, json={"username": "ana", "password": "longpass1",
                                                        "role": "member", "library": "empty"})
    assert r.status_code == 200, r.get_json()
    c = app.test_client()
    assert c.post("/api/login", json={"username": "ana", "password": "longpass1"}).status_code == 200
    body = c.get("/api/tracks?filter=orphan").get_json()
    assert body["filter"] == "" and body["orphan_count"] == 0
    r = c.get("/api/tracks/paths?filter=orphan")      # the filter is dropped, or the route is closed
    assert r.status_code == 403 or r.get_json()["count"] == 1
