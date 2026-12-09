"""Per-account Navidrome sync (docs/plans/users-and-libraries.md, step 8, D4):
each account syncs stars, ratings and play counts with its own Navidrome user,
and its plays scrobble there. The admin's login stays the Settings one."""

import sqlite3

import pytest

from bpm_tagger import matching as m
from bpm_tagger.db import BPMDatabase
from bpm_tagger.integrations import navidrome as nd
from bpm_tagger.integrations import navidrome_accounts as na
from bpm_tagger.integrations import periodic_sync as psync
from bpm_tagger.integrations import play_sync as ps
from bpm_tagger.integrations import rating_sync as rs
from bpm_tagger.integrations import star_sync as ss

CFG = {"navidrome_url": "http://nav:4533", "navidrome_user": "boss", "navidrome_pass": "p",
       "server_mode": "companion", "navidrome_star_sync": True}
ANN = "player:1"


def _seed(db, path, title):
    db.upsert_track(path, "1:1", 120.0, None, None, 120.0, 0.9, "librosa", "done")
    db.update_track_tags(path, {
        "title": title, "artist": "Alpha", "album": "Alb", "album_artist": "Alpha",
        "track_no": 1, "disc_no": 1, "year": 2020, "isrc": "", "duration_ms": 200000,
        "norm_title": m.normalize_title(title), "norm_artist": m.normalize_artist("Alpha"),
    }, "1:1")


def _song(sid, path, title, **extra):
    return {"id": sid, "path": path, "title": title, "artist": "Alpha", "album": "Alb",
            "duration": 200, **extra}


@pytest.fixture
def db(tmp_path):
    d = BPMDatabase(str(tmp_path / "n.db"))
    _seed(d, "/m/A/one.mp3", "One")
    _seed(d, "/m/A/two.mp3", "Two")
    d.set_link(ANN, "navidrome", enabled=True, username="ann", secret="pw")
    return d


def test_creds_per_account(db):
    assert na.creds(db, CFG, "admin") == ("http://nav:4533", "boss", "p")
    assert na.creds(db, CFG, ANN) == ("http://nav:4533", "ann", "pw")
    assert na.creds(db, CFG, "player:2") is None and na.creds(db, CFG, "guest") is None
    db.set_link(ANN, "navidrome", enabled=False)
    assert na.creds(db, CFG, ANN) is None
    db.set_link(ANN, "navidrome", enabled=True)
    assert na.linked_owners(db, CFG) == ["admin", ANN]
    assert na.linked_owners(db, {**CFG, "server_mode": "standalone"}) == []


def test_play_counts_go_to_the_account_not_the_shared_column(db, monkeypatch):
    seen = []

    def walk(url, user, pwd):
        seen.append(user)
        return iter([_song("nd1", "/music/A/one.mp3", "One", playCount=9)])
    monkeypatch.setattr(ps, "iter_all_songs", walk)
    assert ps.pull_play_counts(db, CFG, ANN)["updated"] == 1
    assert seen == ["ann"]
    assert db.owner_play_counts(ANN, ["/m/A/one.mp3"]) == {"/m/A/one.mp3": 9}
    assert (db.get_track("/m/A/one.mp3")["play_count"] or 0) == 0     # admin's untouched
    assert db.get_track("/m/A/one.mp3")["nd_song_id"] == "nd1"        # id shared


def test_star_sync_per_account_with_its_own_baseline(db, monkeypatch):
    starred_remote = [_song("nd2", "/music/A/two.mp3", "Two")]
    pushed = []
    monkeypatch.setattr(ss, "get_starred", lambda url, user, pwd: list(starred_remote))
    monkeypatch.setattr(ss, "resolve_id", lambda url, user, pwd, row: "nd1")
    monkeypatch.setattr(ss, "set_star", lambda url, user, pwd, sid, on: pushed.append((user, sid, on)) or True)
    db.set_rating(ANN, "/m/A/one.mp3", 5)                  # starred here

    res = ss.sync_stars(db, CFG, ANN)
    assert res["ok"] and res["pushed"] == 1 and res["pulled"] == 1
    assert pushed == [("ann", "nd1", True)]
    marks = db.owner_marks(ANN)
    assert marks["/m/A/two.mp3"][0] >= 4                   # remote star pulled in
    assert not db.get_track("/m/A/two.mp3")["starred"]     # the admin's star untouched

    # Unstarred on Navidrome since: the baseline says it was agreed, so it pulls.
    starred_remote.clear()
    starred_remote.append(_song("nd1", "/music/A/one.mp3", "One"))
    res = ss.sync_stars(db, CFG, ANN)
    assert res["pulled"] == 1 and (db.owner_marks(ANN)["/m/A/two.mp3"][0] or 0) < 4


def test_rating_sync_per_account(db, monkeypatch):
    monkeypatch.setattr(rs, "iter_all_songs",
                        lambda url, user, pwd: iter([_song("nd1", "/music/A/one.mp3", "One", userRating=3)]))
    res = rs.sync_ratings(db, CFG, ANN)
    assert res["ok"] and res["pulled"] == 1
    assert db.owner_marks(ANN)["/m/A/one.mp3"][0] == 3
    assert "/m/A/one.mp3" not in db.owner_marks("admin")


def test_periodic_sync_loops_accounts_and_records_errors(db, monkeypatch):
    calls = []

    def plays(d, cfg, owner):
        calls.append(owner)
        return {"ok": owner == "admin", "error": "nope"}
    monkeypatch.setattr("bpm_tagger.integrations.play_sync.pull_play_counts", plays)
    monkeypatch.setattr("bpm_tagger.integrations.star_sync.sync_stars", lambda d, c, o: {"ok": True})
    psync.PeriodicSync(CFG, db)._tick()
    assert calls == ["admin", ANN]
    assert "play counts: nope" in db.get_link(ANN, "navidrome")["last_error"]


def test_scrobble_goes_to_the_playing_accounts_user(base_config, monkeypatch):
    from test_library import _account
    from test_subsonic import _app, _flac, _insert, _login
    import os
    app = _app(base_config, navidrome_url="http://nav:4533", navidrome_user="boss",
               navidrome_pass="p", navidrome_scrobble=True, server_mode="companion")
    admin = app.test_client()
    csrf = _login(admin)
    path = os.path.join(base_config["music_dir"], "A", "s.flac")
    _flac(path)
    _insert(base_config["db_path"], path, title="S", artist="A", nd_song_id="nd7", duration_ms=1000)
    pid, member, mh = _account(app, admin, csrf, "ann", "member", "all")
    sent = []
    monkeypatch.setattr(nd, "scrobble", lambda url, user, pwd, sid: sent.append(user) or True)

    assert member.post("/api/scrobble", json={"path": path}, headers=mh).get_json()["forwarded"] is False
    r = member.post("/api/account/navidrome", headers=mh,
                    json={"username": "ann", "password": "pw", "enabled": True}).get_json()
    assert r["username"] == "ann" and r["has_password"] and "password" not in r
    assert member.post("/api/scrobble", json={"path": path}, headers=mh).get_json()["forwarded"] is True
    assert admin.post("/api/scrobble", json={"path": path}, headers=csrf).get_json()["forwarded"] is True
    assert sent == ["ann", "boss"]

    # The admin's login is the Settings one; a member can't touch another account.
    assert admin.post("/api/account/navidrome", headers=csrf, json={"username": "x"}).status_code == 400
    assert member.get("/api/account/navidrome?owner=admin").status_code == 403
    accounts = admin.get("/api/account/navidrome/accounts").get_json()["accounts"]
    assert {a["owner"]: a["username"] for a in accounts} == {"admin": "boss", f"player:{pid}": "ann"}
    conn = sqlite3.connect(base_config["db_path"])
    assert conn.execute("SELECT secret FROM account_links WHERE service = 'navidrome'").fetchone()[0] == "pw"
    conn.close()


def test_errors_never_carry_the_auth_token(monkeypatch):
    leaky = ("HTTPConnectionPool(host='nav', port=4533): Max retries exceeded with url: "
             "/rest/ping?u=ann&t=abcdef0123&s=salt99&v=1.16.1&c=bpm-tagger (Caused by x)")
    assert "abcdef" not in na.scrub(leaky) and "/rest/ping" in na.scrub(leaky)
    monkeypatch.setattr(nd, "ping_navidrome", lambda url, user, pwd: (False, leaky))
    assert na.check_login("http://nav:4533", "ann", "pw") == "Could not reach Navidrome at http://nav:4533."
    monkeypatch.setattr(nd, "ping_navidrome", lambda url, user, pwd: (False, "Wrong username or password"))
    assert na.check_login("http://nav:4533", "ann", "pw") == "Wrong username or password"
