"""Direct ListenBrainz scrobbling: live submission, outbox, backfill, per-account
tokens (docs/plans/users-and-libraries.md, D7) and the account routes.

Every HTTP call is mocked; nothing here touches the network."""

import sqlite3
import time
from datetime import datetime, timezone

import pytest

from bpm_tagger.db import BPMDatabase
from bpm_tagger.integrations import listenbrainz as lb

TOKEN = "tok-123"
OTHER = "tok-player"


class FakeLB:
    """Stands in for requests.post against api.listenbrainz.org."""

    def __init__(self):
        self.calls = []          # (listen_type, payload, headers)
        self.status = [200]      # popped per call; the last one repeats

    def post(self, url, headers=None, json=None, timeout=None):
        assert url == "https://api.listenbrainz.org/1/submit-listens"
        self.calls.append((json["listen_type"], json["payload"], headers))
        code = self.status.pop(0) if len(self.status) > 1 else self.status[0]
        return type("R", (), {"status_code": code, "headers": {}})()


@pytest.fixture
def fake(monkeypatch):
    f = FakeLB()
    monkeypatch.setattr(lb.requests, "post", f.post)
    return f


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "t.db")
    d = BPMDatabase(path)
    conn = sqlite3.connect(path)
    conn.execute("INSERT INTO tracks (file_path, title, artist, album, isrc, status) "
                 "VALUES ('/m/a.mp3', 'Song A', 'Artist', 'Album', 'USX123', 'done')")
    conn.execute("INSERT INTO tracks (file_path, status) VALUES ('/m/untagged.mp3', 'done')")
    conn.commit()
    conn.close()
    d.set_link("admin", "listenbrainz", secret=TOKEN, enabled=True)
    return d


def _ev(db, path="/m/a.mp3", owner="admin", ts=1_700_000_000):
    when = datetime.fromtimestamp(ts, tz=timezone.utc)
    return db.record_play_event(owner, path, duration_ms=200_000, now=when)


def _state(db, i):
    return db.get_play_event(i)["lb_state"]


def test_live_submission_payload(db, fake):
    i = _ev(db)
    assert lb.submit_play(db, i) is True
    (lt, payload, headers), = fake.calls
    assert lt == "single" and headers["Authorization"] == f"Token {TOKEN}"
    (listen,) = payload
    assert listen["listened_at"] == 1_700_000_000
    m = listen["track_metadata"]
    assert (m["artist_name"], m["track_name"], m["release_name"]) == ("Artist", "Song A", "Album")
    info = m["additional_info"]
    assert info["duration_ms"] == 200_000 and info["isrc"] == "USX123"
    assert info["submission_client"] == "BPM Tagger" and info["submission_client_version"]
    assert _state(db, i) == "sent"


def test_not_sent_twice(db, fake):
    i = _ev(db)
    assert lb.submit_play(db, i) is True
    assert lb.submit_play(db, i) is False
    assert len(fake.calls) == 1


def test_failure_keeps_play_pending_and_next_success_drains_outbox(db, fake):
    fake.status = [503]
    first = _ev(db, ts=1_700_000_000)
    assert lb.submit_play(db, first) is False
    assert _state(db, first) == "pending"
    fake.status = [200]
    second = _ev(db, ts=1_700_000_100)
    assert lb.submit_play(db, second) is True
    assert [c[0] for c in fake.calls[1:]] == ["single", "import"]
    assert _state(db, first) == "sent" and _state(db, second) == "sent"


def test_network_error_never_raises(db, monkeypatch):
    def boom(*a, **k):
        raise lb.requests.ConnectionError("down")
    monkeypatch.setattr(lb.requests, "post", boom)
    i = _ev(db)
    assert lb.submit_play(db, i) is False
    assert _state(db, i) == "pending"


def test_untagged_guest_and_tokenless_accounts_not_submitted(db, fake):
    untagged = _ev(db, "/m/untagged.mp3")
    guest = _ev(db, owner="guest")
    player = _ev(db, owner="player:7")
    assert lb.submit_play(db, untagged) is False and _state(db, untagged) == "skip"
    assert lb.submit_play(db, guest) is False and _state(db, guest) is None
    assert lb.submit_play(db, player) is False and _state(db, player) is None
    assert fake.calls == []


def test_each_play_goes_with_its_owners_token(db, fake):
    db.set_link("player:7", "listenbrainz", secret=OTHER, enabled=True)
    mine, theirs = _ev(db), _ev(db, owner="player:7")
    assert lb.submit_play(db, mine) and lb.submit_play(db, theirs)
    assert [c[2]["Authorization"] for c in fake.calls] == [f"Token {TOKEN}", f"Token {OTHER}"]


def test_disabled_or_cleared_link_does_nothing(db, fake):
    i = _ev(db)
    db.set_link("admin", "listenbrainz", enabled=False)
    assert lb.submit_play(db, i) is False
    db.set_link("admin", "listenbrainz", enabled=True, secret="")
    assert lb.submit_play(db, i) is False
    assert fake.calls == [] and _state(db, i) is None


def test_bad_token_keeps_plays_and_records_the_error(db, fake):
    fake.status = [401]
    i = _ev(db)
    assert lb.submit_play(db, i) is False
    assert _state(db, i) == "pending"
    assert db.get_link("admin", "listenbrainz")["last_error"] == "ListenBrainz refused the token."
    fake.status = [200]
    assert lb.submit_play(db, _ev(db, ts=1_700_000_500)) is True
    assert db.get_link("admin", "listenbrainz")["last_error"] is None


def test_backfill_only_sends_that_accounts_plays(db, fake):
    db.set_link("player:7", "listenbrainz", secret=OTHER, enabled=True)
    _ev(db, owner="player:7")
    mine = _ev(db, ts=1_700_000_010)
    res = lb.run_backfill(db, "admin")
    assert res["sent"] == 1 and _state(db, mine) == "sent"
    assert all(c[2]["Authorization"] == f"Token {TOKEN}" for c in fake.calls)
    assert db.count_lb("player:7")["unsent"] == 1


def test_migrates_the_global_token_to_the_admin_once(tmp_path):
    d = BPMDatabase(str(tmp_path / "m.db"))
    cfg = {"listenbrainz_enabled": True, "listenbrainz_token": " tok-old ",
           "listenbrainz_owners": "all"}
    assert lb.migrate_global_token(d, cfg) is True
    link = d.get_link("admin", "listenbrainz")
    assert link["secret"] == "tok-old" and link["enabled"] == 1
    # Never again, even if the admin clears it later and the env still has one.
    d.set_link("admin", "listenbrainz", secret="")
    assert lb.migrate_global_token(d, cfg) is False
    assert d.get_link("admin", "listenbrainz")["secret"] == ""


def test_no_global_token_means_no_link(tmp_path):
    d = BPMDatabase(str(tmp_path / "n.db"))
    assert lb.migrate_global_token(d, {"listenbrainz_token": ""}) is False
    assert d.get_link("admin", "listenbrainz") is None


def test_backfill_batches_and_never_resends(db, fake, monkeypatch):
    monkeypatch.setattr(lb, "BATCH", 2)
    ids = [_ev(db, ts=1_700_000_000 + n) for n in range(5)]
    live = _ev(db, ts=1_700_001_000)
    lb.submit_play(db, live)                      # already sent live
    fake.calls.clear()
    res = lb.run_backfill(db, "admin")
    assert res["sent"] == 5 and res["error"] is None and not res["running"]
    assert [c[0] for c in fake.calls] == ["import"] * 3
    assert [len(c[1]) for c in fake.calls] == [2, 2, 1]
    assert all(_state(db, i) == "sent" for i in ids)
    fake.calls.clear()
    assert lb.run_backfill(db, "admin")["sent"] == 0 and fake.calls == []   # re-run is a no-op


def test_backfill_stops_when_offline_and_resumes(db, fake):
    ids = [_ev(db, ts=1_700_000_000 + n) for n in range(3)]
    fake.status = [503]
    res = lb.run_backfill(db, "admin")
    assert res["error"] and res["sent"] == 0
    assert all(_state(db, i) == "pending" for i in ids)
    fake.status = [200]
    assert lb.run_backfill(db, "admin")["sent"] == 3


def test_rejected_batch_falls_back_to_single_rows(db, fake):
    a, b = _ev(db, ts=1_700_000_000), _ev(db, ts=1_700_000_001)
    fake.status = [400, 200, 400]          # batch rejected, then a ok, b rejected
    res = lb.run_backfill(db, "admin")
    assert res["sent"] == 1 and res["skipped"] == 1 and res["error"] is None
    assert (_state(db, a), _state(db, b)) == ("sent", "skip")


def test_playing_now_payload_has_no_listened_at(db, fake, monkeypatch):
    class Inline:
        def __init__(self, target, **kw):
            self.target = target

        def start(self):
            self.target()
    monkeypatch.setattr(lb.threading, "Thread", Inline)
    lb.playing_now(db, {"title": "T", "artist": "A"}, "admin")
    lb.playing_now(db, {"title": "T", "artist": "A"}, "player:9")   # no token: nothing
    (lt, payload, _), = fake.calls
    assert lt == "playing_now" and "listened_at" not in payload[0]


# ── routes ────────────────────────────────────────────────────────────────────

def _login(client):
    assert client.post("/api/login", json={"password": "s3cret"}).status_code == 200
    return {"X-CSRF-Token": client.get("/api/me").get_json()["csrf_token"]}


def _seed(base_config):
    path = f"{base_config['music_dir']}/s.mp3"
    conn = sqlite3.connect(base_config["db_path"])
    conn.execute("INSERT INTO tracks (file_path, title, artist, album, status) "
                 "VALUES (?, 'S', 'Ar', 'Al', 'done')", (path,))
    conn.commit()
    conn.close()
    return path


def _enable(client, csrf, **extra):
    r = client.post("/api/account/listenbrainz", headers=csrf,
                    json={"enabled": True, "token": TOKEN, **extra})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


@pytest.fixture
def sync_submit(monkeypatch):
    monkeypatch.setattr(lb, "submit_play_async",
                        lambda db, i, owner=None: lb.submit_play(db, i))


def test_account_route_never_returns_the_token(client, base_config):
    csrf = _login(client)
    body = _enable(client, csrf)
    assert body["enabled"] is True and body["has_token"] is True
    resp = client.get("/api/account/listenbrainz")
    assert TOKEN not in resp.get_data(as_text=True)
    # saving the masked value back must not overwrite the real token
    client.post("/api/account/listenbrainz", headers=csrf, json={"token": "********"})
    db = BPMDatabase(base_config["db_path"])
    assert db.get_link("admin", "listenbrainz")["secret"] == TOKEN
    client.post("/api/account/listenbrainz", headers=csrf, json={"clear_token": True})
    assert db.get_link("admin", "listenbrainz")["secret"] == ""


def test_old_settings_routes_are_gone(client):
    csrf = _login(client)
    assert client.post("/api/settings/listenbrainz", headers=csrf, json={}).status_code in (404, 405)


def test_scrobble_route_submits_to_listenbrainz(client, base_config, fake, sync_submit):
    csrf = _login(client)
    _enable(client, csrf)
    path = _seed(base_config)
    r = client.post("/api/scrobble", json={"path": path, "duration_ms": 180000}, headers=csrf)
    assert r.status_code == 200 and r.get_json()["ok"] is True
    (lt, payload, _), = fake.calls
    assert lt == "single" and payload[0]["track_metadata"]["track_name"] == "S"


def test_scrobble_route_survives_listenbrainz_failure(client, base_config, fake, sync_submit):
    csrf = _login(client)
    _enable(client, csrf)
    fake.status = [500]
    path = _seed(base_config)
    r = client.post("/api/scrobble", json={"path": path}, headers=csrf)
    assert r.status_code == 200 and r.get_json()["ok"] is True


def test_scrobble_route_off_by_default(client, base_config, fake):
    csrf = _login(client)
    path = _seed(base_config)
    assert client.post("/api/scrobble", json={"path": path}, headers=csrf).status_code == 200
    assert fake.calls == []


def test_backfill_route(client, base_config, fake):
    csrf = _login(client)
    assert client.post("/api/account/listenbrainz/backfill", headers=csrf).status_code == 400
    path = _seed(base_config)
    # Played before ListenBrainz was turned on: recorded, never exported.
    client.post("/api/scrobble", json={"path": path}, headers=csrf)
    assert fake.calls == []
    _enable(client, csrf)
    assert client.post("/api/account/listenbrainz/backfill", headers=csrf).status_code == 200
    body = {}
    for _ in range(100):
        body = client.get("/api/account/listenbrainz/backfill").get_json()
        if not body["backfill"]["running"]:
            break
        time.sleep(0.05)
    assert not body["backfill"]["running"] and body["backfill"]["error"] is None
    assert body["counts"] == {"sent": 1, "pending": 0, "unsent": 0}
    assert [c[0] for c in fake.calls] == ["import"]


# ── accounts: members manage their own, the admin manages anyone's ───────────

def _member(app, base_config, name="mia", role="member"):
    from werkzeug.security import generate_password_hash
    db = app.extensions["state"].db
    pid = db.add_player(name, generate_password_hash("memberpw1"), full_access=True, role=role)
    c = app.test_client()
    assert c.post("/api/login", json={"username": name, "password": "memberpw1"}).status_code == 200
    return pid, c, {"X-CSRF-Token": c.get("/api/me").get_json()["csrf_token"]}


def test_member_sets_their_own_token(app, base_config, fake, sync_submit):
    pid, c, csrf = _member(app, base_config)
    body = c.post("/api/account/listenbrainz", headers=csrf,
                  json={"enabled": True, "token": OTHER}).get_json()
    assert body["owner"] == f"player:{pid}" and body["has_token"]
    db = app.extensions["state"].db
    assert db.link_secret(f"player:{pid}", "listenbrainz") == OTHER
    assert db.get_link("admin", "listenbrainz") is None
    path = _seed(base_config)
    c.post("/api/scrobble", json={"path": path}, headers=csrf)
    (_, _, headers), = fake.calls
    assert headers["Authorization"] == f"Token {OTHER}"


def test_member_cannot_touch_another_account(app, base_config):
    _, c, csrf = _member(app, base_config)
    assert c.post("/api/account/listenbrainz", headers=csrf,
                  json={"owner": "admin", "token": "x"}).status_code == 403
    assert c.get("/api/account/listenbrainz?owner=admin").status_code == 403
    assert c.get("/api/account/listenbrainz/accounts").status_code == 403


def test_admin_manages_a_player_and_lists_accounts(app, base_config, client):
    pid, _, _ = _member(app, base_config, name="kiosk", role="player")
    csrf = _login(client)
    r = client.post("/api/account/listenbrainz", headers=csrf,
                    json={"owner": f"player:{pid}", "enabled": True, "token": OTHER})
    assert r.status_code == 200 and r.get_json()["owner"] == f"player:{pid}"
    assert client.post("/api/account/listenbrainz", headers=csrf,
                       json={"owner": "player:999", "token": "x"}).status_code == 404
    accounts = client.get("/api/account/listenbrainz/accounts").get_json()["accounts"]
    by = {a["owner"]: a for a in accounts}
    assert by[f"player:{pid}"]["has_token"] and by[f"player:{pid}"]["username"] == "kiosk"
    assert by["admin"]["has_token"] is False
    assert OTHER not in client.get("/api/account/listenbrainz/accounts").get_data(as_text=True)


def test_deleting_a_player_drops_its_link(app, base_config):
    pid, _, _ = _member(app, base_config, name="gone", role="player")
    db = app.extensions["state"].db
    db.set_link(f"player:{pid}", "listenbrainz", secret=OTHER, enabled=True)
    db.delete_player(pid)
    assert db.get_link(f"player:{pid}", "listenbrainz") is None
