"""Library-health filters, the cover job, and actions on picked tracks
(``/api/tracks/bulk``, ``/api/tracks/bulk/mark``, ``/api/covers/review``)."""

import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import pytest

from bpm_tagger.bpm import tags as tagsmod
from bpm_tagger.db import BPMDatabase
from bpm_tagger.integrations import bulk_fill, cover_search, job_schedule
from bpm_tagger.web.api import bulk
from tests.conftest import _make_app

COVER = {"album": "Blue", "artist": "Ana", "image_url": "https://cdn.example/blue.jpg",
         "thumb_url": "https://cdn.example/blue_s.jpg"}
OTHER = {**COVER, "album": "Blue (Live in Lisbon)", "image_url": "https://cdn.example/live.jpg"}


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(bulk_fill, "COVER_PAUSE_S", 0)
    monkeypatch.setattr(bulk_fill, "get_file_hash", lambda p: "h2")
    monkeypatch.setattr(bulk_fill, "fetch_cover", lambda url: b"img:" + url.encode())
    embedded: list[tuple[str, bytes]] = []
    monkeypatch.setattr(bulk_fill, "embed_cover", lambda p, img, **k: embedded.append((p, img)))
    return embedded


@pytest.fixture
def db(tmp_path):
    return BPMDatabase(str(tmp_path / "bpm.db"))


def _add(db, path, title="T", artist="Ana", album="Blue", has_cover=0, genre=None, **cols):
    db.upsert_track(path, "h", 120.0, None, None, 120.0, 0.9, "librosa", "done")
    db.update_track_tags(path, {"title": title, "artist": artist, "album": album,
                                "has_cover": has_cover, "genre": genre}, "h")
    if cols:
        with sqlite3.connect(db.db_path) as conn:
            conn.execute(f"UPDATE tracks SET {', '.join(f'{k} = ?' for k in cols)} WHERE file_path = ?",
                         [*cols.values(), path])
    return path


def _wait(job):
    deadline = time.time() + 10
    while job.running and time.time() < deadline:
        time.sleep(0.01)
    assert not job.running


def _paths(db, flt, **kw):
    return {r["file_path"] for r in db.get_track_paths(filter=flt, **kw)}


# ── Filters ──────────────────────────────────────────────────────────────────

def test_health_filters(db):
    art = _add(db, "/m/art", has_cover=1)
    folder = _add(db, "/m/folder", has_cover=2)
    bare = _add(db, "/m/bare", has_cover=0)
    untagged = _add(db, "/m/untagged", album=None, has_cover=None)
    short = _add(db, "/m/short", has_cover=1, duration_ms=30_000, loudness_lufs=-9.0, lyrics_status="fetched",
                 lyrics_synced=0, play_count=3)
    assert _paths(db, "no_art") == {bare}
    assert art not in _paths(db, "no_art") and folder not in _paths(db, "no_art")
    full = _add(db, "/m/full", has_cover=1, genre="Pop", year=2001)
    assert untagged in _paths(db, "missing_tags") and full not in _paths(db, "missing_tags")
    # No year or genre counts as missing too.
    assert art in _paths(db, "missing_tags")
    assert _paths(db, "odd_length") == {short}
    assert short not in _paths(db, "no_loudness") and bare in _paths(db, "no_loudness")
    assert _paths(db, "unsynced") == {short}
    assert short not in _paths(db, "no_lyrics") and bare in _paths(db, "no_lyrics")
    assert short not in _paths(db, "never_played") and bare in _paths(db, "never_played")


def test_stale_genre_and_decade_filters(db):
    old = (datetime.now(timezone.utc) - timedelta(days=400)).isoformat()
    recent = datetime.now(timezone.utc).isoformat()
    stale = _add(db, "/m/stale", play_count=2, last_played=old, year=1994)
    fresh = _add(db, "/m/fresh", genre="Drum & Bass", play_count=2, last_played=recent, year=2011)
    assert _paths(db, "stale") == {stale}
    assert _paths(db, "", genre="drum & bass") == {fresh}
    assert _paths(db, "", decade=1990) == {stale}
    assert [g["name"] for g in db.list_genres()] == ["Drum & Bass"]
    assert {d["decade"] for d in db.list_decades()} == {1990, 2010}


def test_cover_state_reads_folder_images(tmp_path):
    album = tmp_path / "album"
    album.mkdir()
    track = album / "01.mp3"
    track.write_bytes(b"not really audio")
    assert tagsmod.cover_state(str(track)) == tagsmod.COVER_NONE
    (album / "Cover.JPG").write_bytes(b"\xff\xd8")
    assert tagsmod.cover_state(str(track)) == tagsmod.COVER_FOLDER
    assert tagsmod.read_tags(str(track))["has_cover"] == tagsmod.COVER_FOLDER


# ── The cover job ────────────────────────────────────────────────────────────

def _search(monkeypatch, by_album):
    """Replace Deezer: album -> candidates, or an exception to raise."""
    asked = []

    def search(artist, album="", title=""):
        asked.append(album or title)
        answer = by_album[album or title]
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(cover_search, "search", search)
    return asked


def test_cover_job_embeds_clear_matches_and_keeps_unclear_ones(db, monkeypatch, _fast):
    a1, a2 = _add(db, "/m/blue/1", album="Blue"), _add(db, "/m/blue/2", album="Blue")
    unclear = _add(db, "/m/red/1", album="Red")
    missing = _add(db, "/m/gone/1", album="Gone")
    asked = _search(monkeypatch, {"Blue": [COVER], "Red": [OTHER], "Gone": []})

    assert bulk_fill.COVERS.start(db, {})
    _wait(bulk_fill.COVERS)
    s = bulk_fill.COVERS.snapshot()
    assert (s["total"], s["filled"], s["ambiguous"], s["not_found"]) == (4, 2, 1, 1)
    assert asked == ["Blue", "Gone", "Red"]          # one search per album
    assert {p for p, _ in _fast} == {a1, a2}
    assert db.get_track(a1)["has_cover"] == 1
    assert db.cover_lookup_counts() == {"ambiguous": 1, "not_found": 1}
    review = db.get_ambiguous_covers()
    assert [(r["album"], r["paths"]) for r in review] == [("Red", [unclear])]
    assert review[0]["candidates"][0]["image_url"] == OTHER["image_url"]
    assert db.get_job_state("cover-fill")["status"] == "done"
    assert missing not in [p for p, _ in _fast]


def test_cover_job_uses_the_folder_image(tmp_path, db, monkeypatch, _fast):
    folder = tmp_path / "Blue"
    folder.mkdir()
    (folder / "cover.jpg").write_bytes(b"jpeg")
    track = _add(db, str(folder / "01.mp3"))
    _search(monkeypatch, {})
    assert bulk_fill.COVERS.start(db, {})
    _wait(bulk_fill.COVERS)
    assert _fast == [(track, b"jpeg")]


def test_cover_outage_records_no_miss(db, monkeypatch):
    _add(db, "/m/blue/1")
    _search(monkeypatch, {"Blue": cover_search.LookupFailed("timeout")})
    assert bulk_fill.COVERS.start(db, {})
    _wait(bulk_fill.COVERS)
    assert bulk_fill.COVERS.snapshot()["failed"] == 1
    assert db.cover_lookup_counts() == {"ambiguous": 0, "not_found": 0}


def test_a_selection_run_takes_only_the_picked_tracks_and_retries_misses(db, monkeypatch, _fast):
    picked = _add(db, "/m/blue/1", album="Blue")
    _add(db, "/m/red/1", album="Red")
    db.note_cover_lookup([picked], [])          # a miss from an earlier run
    _search(monkeypatch, {"Blue": [COVER]})
    assert bulk_fill.COVERS.start(db, {}, paths=[picked])
    _wait(bulk_fill.COVERS)
    assert [p for p, _ in _fast] == [picked]
    assert db.get_job_state("cover-fill") is None   # not the job's "last run"


def test_pick_confident():
    assert cover_search.pick_confident([OTHER, COVER], "Ana", "Blue") == COVER
    assert cover_search.pick_confident([OTHER], "Ana", "Blue") is None
    assert cover_search.pick_confident([COVER], "Someone Else", "Blue") is None
    assert cover_search.pick_confident([COVER], "Ana", "") is None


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
    db.add_player(name, generate_password_hash("memberpw1"), full_access=True, role="member")
    c = app.test_client()
    assert c.post("/api/login", json={"username": name, "password": "memberpw1"}).status_code == 200
    return c, {"X-CSRF-Token": c.get("/api/me").get_json()["csrf_token"]}


def test_tracks_api_counts_and_hides_health_filters_from_members(web):
    app, st, admin, _csrf, m = web
    _add(st.db, m("a"), has_cover=0)
    _add(st.db, m("b"), has_cover=1)
    body = admin.get("/api/tracks?filter=no_art").get_json()
    assert body["total"] == 1 and body["health_counts"]["no_art"] == 1
    member, _ = _member(app)
    body = member.get("/api/tracks?filter=no_art").get_json()
    assert body["total"] == 2 and "no_art" not in body["health_counts"]
    assert "never_played" in body["health_counts"]
    facets = member.get("/api/library/facets").get_json()
    assert facets == {"genres": [], "decades": []}


def test_bulk_starts_a_fill_on_the_picked_tracks(web, monkeypatch, _fast):
    _app, st, admin, csrf, m = web
    picked = _add(st.db, m("blue/1"))
    _add(st.db, m("red/1"), album="Red")
    _search(monkeypatch, {"Blue": [COVER]})
    r = admin.post("/api/tracks/bulk", headers=csrf, json={"action": "covers", "paths": [picked]})
    assert r.status_code == 202 and r.get_json()["started"] == "cover-fill"
    _wait(bulk_fill.COVERS)
    assert [p for p, _ in _fast] == [picked]


def test_bulk_tag_edit_and_tempo_fix(web, monkeypatch):
    _app, st, admin, csrf, m = web
    a, b = _add(st.db, m("a"), album="Old"), _add(st.db, m("b"), album="New")
    written = []
    monkeypatch.setattr(bulk, "write_tag_edit", lambda st_, p, tags, *_, **__: (written.append((p, tags)), (p, None))[1])
    r = admin.post("/api/tracks/bulk", headers=csrf,
                   json={"action": "tags", "paths": [a, b], "fields": {"album": " New ", "year": "1999"}})
    assert r.status_code == 202
    _wait(bulk.TAG_EDIT)
    assert [(p, t["album"], t["year"], t["title"]) for p, t in written] == [(a, "New", 1999, "T"), (b, "New", 1999, "T")]
    assert bulk.TAG_EDIT.snapshot()["filled"] == 2

    r = admin.post("/api/tracks/bulk", headers=csrf, json={"action": "bpm_scale", "paths": [a], "factor": 0.5})
    assert r.status_code == 202
    _wait(bulk.BPM_SCALE)
    row = st.db.get_track(a)
    assert row["bpm"] == 60.0 and row["locked"] == 1


@pytest.mark.parametrize("body, error", [
    ({"action": "tags", "fields": {}}, "Choose at least one tag"),
    ({"action": "tags", "fields": {"year": "99"}}, "Year must be four digits"),
    ({"action": "bpm_scale", "factor": 3}, "factor"),
    ({"action": "explode"}, "Unknown action"),
])
def test_bulk_refuses_bad_requests(web, body, error):
    _app, st, admin, csrf, m = web
    path = _add(st.db, m("a"))
    r = admin.post("/api/tracks/bulk", headers=csrf, json={**body, "paths": [path]})
    assert r.status_code == 400 and error in r.get_json()["error"]


def test_bulk_paths_must_be_in_the_library(web):
    _app, _st, admin, csrf, _m = web
    r = admin.post("/api/tracks/bulk", headers=csrf, json={"action": "trash", "paths": ["/etc/passwd"]})
    assert r.status_code in (400, 403)
    assert admin.post("/api/tracks/bulk", headers=csrf, json={"action": "trash", "paths": []}).status_code == 400


def test_members_can_mark_but_not_edit(web):
    app, st, _admin, _csrf, m = web
    a = _add(st.db, m("a"))
    member, csrf = _member(app)
    assert member.post("/api/tracks/bulk", headers=csrf, json={"action": "trash", "paths": [a]}).status_code == 403
    r = member.post("/api/tracks/bulk/mark", headers=csrf, json={"paths": [a], "rating": 5})
    assert r.get_json() == {"ok": True, "changed": 1}


def test_cover_review_apply_and_skip(web, monkeypatch, _fast):
    _app, st, admin, csrf, m = web
    a = _add(st.db, m("red/1"), album="Red")
    b = _add(st.db, m("gone/1"), album="Gone")
    st.db.note_cover_lookup([a], [OTHER])
    st.db.note_cover_lookup([b], [COVER])
    review = admin.get("/api/covers/review").get_json()
    assert review["counts"]["ambiguous"] == 2 and len(review["albums"]) == 2

    monkeypatch.setattr(bulk, "_fetch_image", lambda url: b"picked")
    r = admin.post("/api/covers/review/apply", headers=csrf, json={"paths": [a], "url": OTHER["image_url"]})
    assert r.get_json()["updated"] == 1 and _fast == [(a, b"picked")]
    admin.post("/api/covers/review/skip", headers=csrf, json={"paths": [b]})
    assert admin.get("/api/covers/review").get_json()["counts"] == {"ambiguous": 0, "not_found": 1}
