"""Combined and per-account Library filters, smart playlists, file-name tags,
undo for batch changes, and the smaller batch actions (review flags, playlists,
m3u export, preview, cancel)."""

import os
import sqlite3
import time

import pytest
from mutagen.id3 import ID3

from bpm_tagger import name_tags, tagging
from bpm_tagger.db import BPMDatabase
from bpm_tagger.integrations import job_schedule
from bpm_tagger.web.api import bulk
from tests.conftest import _make_app


def _add(db, path, title="T", artist="Ana", album="Blue", genre=None, **cols):
    db.upsert_track(path, "h", 120.0, None, None, 120.0, 0.9, "librosa", "done")
    db.update_track_tags(path, {"title": title, "artist": artist, "album": album,
                                "has_cover": 1, "genre": genre}, "h")
    if cols:
        with sqlite3.connect(db.db_path) as conn:
            conn.execute(f"UPDATE tracks SET {', '.join(f'{k} = ?' for k in cols)} WHERE file_path = ?",
                         [*cols.values(), path])
    return path


def _paths(db, flt, **kw):
    return {r["file_path"] for r in db.get_track_paths(filter=flt, **kw)}


def _wait(job):
    deadline = time.time() + 10
    while job.running and time.time() < deadline:
        time.sleep(0.01)
    assert not job.running


@pytest.fixture
def db(tmp_path):
    return BPMDatabase(str(tmp_path / "bpm.db"))


# ── Filters ──────────────────────────────────────────────────────────────────

def test_filters_combine(db):
    a = _add(db, "/m/a", lyrics_status="none")
    b = _add(db, "/m/b", lyrics_status="fetched")
    db.set_rating("admin", a, 5)
    db.set_rating("admin", b, 5)
    assert _paths(db, "starred,no_lyrics") == {a}
    assert _paths(db, "starred") == {a, b}
    assert _paths(db, "no_lyrics,deleted") == set()


def test_filters_read_as_another_account(db):
    a = _add(db, "/m/a")
    b = _add(db, "/m/b")
    db.set_rating("player:7", a, 5)
    db.set_owner_disliked("player:7", b, True)
    assert _paths(db, "starred", owner="player:7") == {a}
    assert _paths(db, "starred") == set()               # the admin starred nothing
    assert _paths(db, "disliked", owner="player:7") == {b}
    assert _paths(db, "unrated", owner="player:7") == {b}
    with sqlite3.connect(db.db_path) as conn:
        conn.execute("INSERT INTO play_events (owner, file_path, played_at) VALUES (?, ?, ?)",
                     ("player:7", a, "2020-01-01T00:00:00+00:00"))
    assert _paths(db, "never_played", owner="player:7") == {b}
    assert _paths(db, "stale", owner="player:7") == {a}
    rows, _ = db.get_tracks_page("", 10, 0, owner="player:7", sort="title")
    assert {r["file_path"]: r["rating"] for r in rows}[a] == 5


def test_detectors_disagree_and_disliked_in_playlist(db):
    agree = _add(db, "/m/agree", bpm_dr=120.0, bpm_es=121.0, bpm_lb=120.5)
    split = _add(db, "/m/split", bpm_dr=170.0, bpm_es=85.0, bpm_lb=None)
    one = _add(db, "/m/one", bpm_dr=None, bpm_es=None, bpm_lb=99.0)
    assert _paths(db, "disagree") == {split}
    assert agree not in _paths(db, "disagree") and one not in _paths(db, "disagree")
    pid = db.add_local_playlist("Mix")
    db.add_tracks_to_local_playlist(pid, [agree, split])
    db.set_disliked(split, True)
    db.set_disliked(one, True)
    assert _paths(db, "disliked_playlisted") == {split}


def test_playlist_list_knows_plays_and_players(db):
    a = _add(db, "/m/a")
    b = _add(db, "/m/b")
    here = db.add_local_playlist("Played here")
    pulled = db.add_local_playlist("Played in Navidrome")
    never = db.add_local_playlist("Never")
    db.add_tracks_to_local_playlist(here, [a])
    db.add_tracks_to_local_playlist(pulled, [b])
    db.add_tracks_to_local_playlist(never, [])
    with sqlite3.connect(db.db_path) as conn:
        conn.execute("INSERT INTO play_events (owner, file_path, played_at) VALUES (?, ?, ?)",
                     ("admin", a, "2026-01-01T00:00:00+00:00"))
        conn.execute("UPDATE tracks SET play_count = 3 WHERE file_path = ?", (b,))
    got = {p["name"]: p for p in db.list_playlists()}
    assert got["Played here"]["last_played"] == "2026-01-01T00:00:00+00:00"
    assert got["Played in Navidrome"]["play_count"] == 3
    assert not got["Never"]["last_played"] and not got["Never"]["play_count"]
    assert got["Never"]["assigned_count"] == 0


def test_filter_counts_include_new_filters(db):
    _add(db, "/m/split", bpm_dr=170.0, bpm_es=85.0)
    health = db.get_stats()["health"]
    assert health["disagree"] == 1 and "disliked_playlisted" in health


# ── File-name tags ───────────────────────────────────────────────────────────

def test_name_patterns():
    rx = name_tags.compile_pattern("{AlbumArtist}/{Album}/{TrackNo} - {Title}")
    assert name_tags.parse(rx, "/music/Ana Lua/Blue Days/03 - Night Bus.mp3") == {
        "album_artist": "Ana Lua", "album": "Blue Days", "track_no": 3, "title": "Night Bus"}
    assert name_tags.parse(rx, "/music/loose.mp3") is None
    rx = name_tags.compile_pattern("{Artist} - {Title}")
    assert name_tags.parse(rx, "C:\\m\\x\\Kite_Season - Paper_Boats.flac") == {
        "artist": "Kite Season", "title": "Paper Boats"}
    rx = name_tags.compile_pattern("{*}/{Year} - {Album}/{Title}")
    assert name_tags.parse(rx, "/m/Ana/1999 - Blue/Song.mp3") == {"year": 1999, "album": "Blue",
                                                                  "title": "Song"}
    for bad in ("", "no fields", "{Nope}", "{Title}/{Title}"):
        with pytest.raises(name_tags.PatternError):
            name_tags.compile_pattern(bad)


# ── Tag writing helpers used by undo ─────────────────────────────────────────

def test_write_track_tags_can_clear_and_cover_can_go(tmp_path):
    f = tmp_path / "x.mp3"
    f.write_bytes(b"\x00" * 64)
    assert tagging.write_track_tags(str(f), {"title": "X", "year": 1999, "genre": "Pop"}) is None
    assert ID3(str(f)).getall("TDRC")
    assert tagging.write_track_tags(str(f), {"title": "X"}, clear=["year", "genre"]) is None
    tags = ID3(str(f))
    assert not tags.getall("TDRC") and not tags.getall("TCON") and tags.getall("TIT2")
    assert tagging.embed_cover(str(f), b"\xff\xd8\xff\xe0jpeg") is None
    assert ID3(str(f)).getall("APIC")
    assert tagging.remove_cover(str(f)) is None
    assert not ID3(str(f)).getall("APIC")


# ── HTTP ─────────────────────────────────────────────────────────────────────

@pytest.fixture
def web(base_config, monkeypatch):
    monkeypatch.setattr(job_schedule, "ensure_started", lambda db, config: None)
    app = _make_app(base_config)
    st = app.extensions["state"]
    admin = app.test_client()
    admin.post("/api/login", json={"password": base_config["ui_password"]})
    csrf = {"X-CSRF-Token": admin.get("/api/me").get_json()["csrf_token"]}
    music = base_config["music_dir"]
    return app, st, admin, csrf, lambda name: os.path.join(music, name)


def _member(app, name="mia"):
    from werkzeug.security import generate_password_hash
    db = app.extensions["state"].db
    pid = db.add_player(name, generate_password_hash("memberpw1"), full_access=True, role="member")
    c = app.test_client()
    assert c.post("/api/login", json={"username": name, "password": "memberpw1"}).status_code == 200
    return c, {"X-CSRF-Token": c.get("/api/me").get_json()["csrf_token"]}, pid


@pytest.fixture
def fake_tags(monkeypatch):
    """Tag writes go to the database only (no audio files in these tests)."""
    calls = []

    def write(st, path, tags, apply_template=False, clear=()):
        calls.append((path, dict(tags), list(clear)))
        st.db.update_track_metadata(path, path, tags, "h")
        return path, None
    monkeypatch.setattr(bulk, "write_tag_edit", write)
    return calls


def test_api_combined_filter_and_account(web):
    app, st, admin, csrf, m = web
    a = _add(st.db, m("a"), lyrics_status="none")
    b = _add(st.db, m("b"), lyrics_status="none")
    st.db.set_rating("player:3", b, 4)
    r = admin.get("/api/tracks?filter=no_lyrics,starred&account=player:3").get_json()
    assert [t["file_path"] for t in r["tracks"]] == [b] and r["filter"] == "no_lyrics,starred"
    # A count read for the admin's marks would mislead with an account picked.
    assert "never_played" not in r["health_counts"]
    assert admin.get("/api/tracks/paths?filter=no_lyrics,starred").get_json()["count"] == 0
    member, _, _ = _member(app)
    # Members: admin-only filters are dropped, and they cannot read as an account.
    r = member.get("/api/tracks?filter=no_lyrics,starred&account=player:3").get_json()
    assert r["filter"] == "starred" and r["tracks"] == []
    assert {a, b} >= {t["file_path"] for t in r["tracks"]}


def test_smart_playlists(web):
    app, st, admin, csrf, m = web
    a = _add(st.db, m("a"), lyrics_status="none", year=1995)
    b = _add(st.db, m("b"), lyrics_status="none", year=2005)
    r = admin.post("/api/playlists", headers=csrf, json={
        "source": "smart", "name": "Needs lyrics, 90s", "rule": {"filter": "no_lyrics", "decade": 1990}})
    assert r.status_code == 200, r.get_json()
    pl = r.get_json()["playlist"]
    assert pl["source"] == "smart" and pl["have_count"] == 1 and pl["editable"]
    tracks = admin.get(f"/api/playlists/{pl['id']}/tracks").get_json()["tracks"]
    assert [t["local_file_path"] for t in tracks] == [a]
    # The rule changes; the tracks follow.
    r = admin.patch(f"/api/playlists/{pl['id']}", headers=csrf,
                    json={"rule": {"filter": "no_lyrics"}, "name": "Needs lyrics"})
    assert r.get_json()["playlist"]["have_count"] == 2
    # The library changes; a refresh picks it up.
    with sqlite3.connect(st.db.db_path) as conn:
        conn.execute("UPDATE tracks SET lyrics_status = 'fetched' WHERE file_path = ?", (b,))
    assert admin.post(f"/api/playlists/{pl['id']}/sync", headers=csrf).get_json()["playlist"]["have_count"] == 1
    # Never edited by hand.
    assert admin.post(f"/api/playlists/{pl['id']}/tracks", headers=csrf, json={"path": b}).status_code == 400
    assert admin.post("/api/playlists", headers=csrf, json={
        "source": "smart", "name": "x", "rule": {}}).status_code == 400
    assert any(p["id"] == pl["id"] for p in admin.get("/api/playlists").get_json()["playlists"])


def test_member_smart_playlist_reads_their_marks(web):
    app, st, admin, csrf, m = web
    a = _add(st.db, m("a"))
    b = _add(st.db, m("b"))
    member, mcsrf, pid = _member(app)
    st.db.set_rating(f"player:{pid}", b, 5)
    st.db.set_rating("admin", a, 5)
    r = member.post("/api/playlists", headers=mcsrf, json={
        "source": "smart", "name": "My stars", "rule": {"filter": "starred,no_lyrics"}})
    assert r.status_code == 200
    pl = r.get_json()["playlist"]
    # no_lyrics is an admin filter: dropped; starred reads the member's own stars.
    assert st.db.get_playlist(pl["id"])["rule"] == '{"filter": "starred"}'
    tracks = member.get(f"/api/playlists/{pl['id']}/tracks").get_json()["tracks"]
    assert [t["local_file_path"] for t in tracks] == [b]
    assert member.post(f"/api/playlists/{pl['id']}/sync", headers=mcsrf).status_code == 200


def test_tag_edit_undo(web, fake_tags):
    _, st, admin, csrf, m = web
    a = _add(st.db, m("a"), album="Blue", year=None)
    r = admin.post("/api/tracks/bulk", headers=csrf,
                   json={"paths": [a], "action": "tags", "fields": {"album": "Red", "year": "1999"}})
    assert r.status_code == 202
    batch = r.get_json()["undo_id"]
    _wait(bulk.TAG_EDIT)
    assert st.db.get_track(a)["album"] == "Red" and st.db.get_track(a)["year"] == 1999
    history = admin.get("/api/tracks/bulk/undo").get_json()["batches"]
    assert [(h["id"], h["label"], h["tracks"], h["status"]) for h in history] == [
        (batch, "Edit tags", 1, "done")]
    assert admin.post(f"/api/tracks/bulk/undo/{batch}", headers=csrf).status_code == 202
    _wait(bulk.UNDO)
    t = st.db.get_track(a)
    assert t["album"] == "Blue" and t["year"] is None
    # The year that was not there is cleared from the file, not left behind.
    assert fake_tags[-1][2] == ["year"]
    assert admin.post(f"/api/tracks/bulk/undo/{batch}", headers=csrf).status_code == 409
    assert admin.post("/api/tracks/bulk/undo/999", headers=csrf).status_code == 404


def test_tags_from_file_names(web, fake_tags):
    _, st, admin, csrf, m = web
    a = _add(st.db, m(os.path.join("Ana Lua", "02 - Night Bus.mp3")), title=None)
    loose = _add(st.db, m("loose.mp3"))
    body = {"paths": [a, loose], "pattern": "{Artist}/{TrackNo} - {Title}"}
    r = admin.post("/api/tracks/bulk/names", headers=csrf, json=body).get_json()
    assert r["fits"] == 1 and r["sample"][0]["tags"] == {"artist": "Ana Lua", "track_no": 2,
                                                         "title": "Night Bus"}
    assert admin.post("/api/tracks/bulk/names", headers=csrf,
                      json={**body, "pattern": "{Bad}"}).status_code == 400
    r = admin.post("/api/tracks/bulk", headers=csrf, json={**body, "action": "names"})
    assert r.status_code == 202
    _wait(bulk.NAME_TAGS)
    assert bulk.NAME_TAGS.snapshot()["filled"] == 1 and bulk.NAME_TAGS.snapshot()["skipped"] == 1
    assert st.db.get_track(a)["title"] == "Night Bus"


def test_bpm_scale_and_review_undo(web):
    _, st, admin, csrf, m = web
    a = _add(st.db, m("a"))
    r = admin.post("/api/tracks/bulk", headers=csrf, json={"paths": [a], "action": "bpm_scale", "factor": 2})
    _wait(bulk.BPM_SCALE)
    assert st.db.get_track(a)["bpm"] == 240.0 and st.db.get_track(a)["locked"] == 1
    admin.post(f"/api/tracks/bulk/undo/{r.get_json()['undo_id']}", headers=csrf)
    _wait(bulk.UNDO)
    t = st.db.get_track(a)
    assert t["bpm"] == 120.0 and t["locked"] == 0

    r = admin.post("/api/tracks/bulk", headers=csrf, json={"paths": [a], "action": "review"}).get_json()
    assert r["changed"] == 1 and st.db.get_track(a)["needs_review"] == 1
    assert admin.post("/api/tracks/bulk", headers=csrf,
                      json={"paths": [a], "action": "review"}).get_json()["changed"] == 0
    admin.post(f"/api/tracks/bulk/undo/{r['undo_id']}", headers=csrf)
    _wait(bulk.UNDO)
    assert st.db.get_track(a)["needs_review"] == 0


def test_playlists_export_preview_cancel(web):
    app, st, admin, csrf, m = web
    a = _add(st.db, m("a"), album="Blue", locked=1)
    b = _add(st.db, m("b"), album="Red", title="Bee")
    pid = st.db.add_local_playlist("Mix")
    st.db.add_tracks_to_local_playlist(pid, [a, b])
    r = admin.post("/api/tracks/bulk", headers=csrf, json={"paths": [a], "action": "remove_playlists"})
    assert r.get_json()["changed"] == 1 and st.db.get_playlist(pid)["track_count"] == 1

    p = admin.post("/api/tracks/bulk/preview", headers=csrf, json={"paths": [a, b, m("gone")]}).get_json()
    assert (p["tracks"], p["albums"], p["locked"], p["missing"]) == (2, 2, 1, 1)

    member, mcsrf, _ = _member(app)
    r = member.post("/api/tracks/bulk/export", headers=mcsrf, json={"paths": [b, a], "name": "My pick"})
    body = r.get_data(as_text=True)
    assert r.status_code == 200 and "My_pick.m3u" in r.headers["Content-Disposition"]
    assert body.splitlines()[0] == "#EXTM3U" and body.index(b) < body.index(a)
    assert "Ana - Bee" in body
    assert member.post("/api/tracks/bulk/cancel", headers=mcsrf, json={"job": "trash"}).status_code == 403
    assert admin.post("/api/tracks/bulk/cancel", headers=csrf, json={"job": "trash"}).status_code == 409
    assert admin.post("/api/tracks/bulk/cancel", headers=csrf, json={"job": "nope"}).status_code == 404


def test_jobs_api_runs_on_a_filter(web, monkeypatch):
    app, st, admin, csrf, m = web
    from bpm_tagger.integrations import bulk_fill
    a = _add(st.db, m("a"), lyrics_status="none", genre="Pop")
    _add(st.db, m("b"), lyrics_status="none", genre="Jazz")
    started = {}
    monkeypatch.setattr(bulk_fill.JOBS["lyrics-fill"], "start",
                        lambda db, cfg, by, retry_not_found=False, paths=None: started.update(paths=paths) or True)
    _, key = st.db.create_api_key("cron", ["jobs"])
    auth = {"Authorization": f"Bearer {key}"}
    c = app.test_client()
    r = c.post("/api/v1/jobs/lyrics-fill", headers=auth, json={"filter": "no_lyrics", "genre": "pop"})
    assert r.status_code == 202 and r.get_json()["count"] == 1 and started["paths"] == [a]
    assert c.post("/api/v1/jobs/lyrics-fill", headers=auth, json={"filter": "no_lyricz"}).status_code == 400
    assert c.post("/api/v1/jobs/lyrics-fill", headers=auth, json={"genre": "polka"}).get_json()["count"] == 0
