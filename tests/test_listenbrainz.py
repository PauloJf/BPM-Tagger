"""Direct ListenBrainz scrobbling: live submission, outbox, backfill, settings.

Every HTTP call is mocked; nothing here touches the network."""

import json
import sqlite3
import time
from datetime import datetime, timezone

import pytest

from bpm_tagger.db import BPMDatabase
from bpm_tagger.integrations import listenbrainz as lb

TOKEN = "tok-123"
CFG = {"listenbrainz_enabled": True, "listenbrainz_token": TOKEN, "listenbrainz_owners": "admin"}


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
    return d


def _ev(db, path="/m/a.mp3", owner="admin", ts=1_700_000_000):
    when = datetime.fromtimestamp(ts, tz=timezone.utc)
    return db.record_play_event(owner, path, duration_ms=200_000, now=when)


def _state(db, i):
    return db.get_play_event(i)["lb_state"]


def test_live_submission_payload(db, fake):
    i = _ev(db)
    assert lb.submit_play(db, CFG, i) is True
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
    assert lb.submit_play(db, CFG, i) is True
    assert lb.submit_play(db, CFG, i) is False
    assert len(fake.calls) == 1


def test_failure_keeps_play_pending_and_next_success_drains_outbox(db, fake):
    fake.status = [503]
    first = _ev(db, ts=1_700_000_000)
    assert lb.submit_play(db, CFG, first) is False
    assert _state(db, first) == "pending"
    fake.status = [200]
    second = _ev(db, ts=1_700_000_100)
    assert lb.submit_play(db, CFG, second) is True
    assert [c[0] for c in fake.calls[1:]] == ["single", "import"]
    assert _state(db, first) == "sent" and _state(db, second) == "sent"


def test_network_error_never_raises(db, monkeypatch):
    def boom(*a, **k):
        raise lb.requests.ConnectionError("down")
    monkeypatch.setattr(lb.requests, "post", boom)
    i = _ev(db)
    assert lb.submit_play(db, CFG, i) is False
    assert _state(db, i) == "pending"


def test_untagged_and_other_owner_not_submitted(db, fake):
    untagged = _ev(db, "/m/untagged.mp3")
    guest = _ev(db, owner="guest")
    assert lb.submit_play(db, CFG, untagged) is False and _state(db, untagged) == "skip"
    assert lb.submit_play(db, CFG, guest) is False and _state(db, guest) is None
    assert fake.calls == []
    assert lb.submit_play(db, {**CFG, "listenbrainz_owners": "all"}, guest) is True


def test_disabled_does_nothing(db, fake):
    i = _ev(db)
    assert lb.submit_play(db, {**CFG, "listenbrainz_enabled": False}, i) is False
    assert lb.submit_play(db, {**CFG, "listenbrainz_token": ""}, i) is False
    assert fake.calls == [] and _state(db, i) is None


def test_backfill_batches_and_never_resends(db, fake, monkeypatch):
    monkeypatch.setattr(lb, "BATCH", 2)
    ids = [_ev(db, ts=1_700_000_000 + n) for n in range(5)]
    live = _ev(db, ts=1_700_001_000)
    lb.submit_play(db, CFG, live)                      # already sent live
    fake.calls.clear()
    res = lb.run_backfill(db, CFG)
    assert res["sent"] == 5 and res["error"] is None and not res["running"]
    assert [c[0] for c in fake.calls] == ["import"] * 3
    assert [len(c[1]) for c in fake.calls] == [2, 2, 1]
    assert all(_state(db, i) == "sent" for i in ids)
    fake.calls.clear()
    assert lb.run_backfill(db, CFG)["sent"] == 0 and fake.calls == []   # re-run is a no-op


def test_backfill_stops_when_offline_and_resumes(db, fake):
    ids = [_ev(db, ts=1_700_000_000 + n) for n in range(3)]
    fake.status = [503]
    res = lb.run_backfill(db, CFG)
    assert res["error"] and res["sent"] == 0
    assert all(_state(db, i) == "pending" for i in ids)
    fake.status = [200]
    assert lb.run_backfill(db, CFG)["sent"] == 3


def test_rejected_batch_falls_back_to_single_rows(db, fake):
    a, b = _ev(db, ts=1_700_000_000), _ev(db, ts=1_700_000_001)
    fake.status = [400, 200, 400]          # batch rejected, then a ok, b rejected
    res = lb.run_backfill(db, CFG)
    assert res["sent"] == 1 and res["skipped"] == 1 and res["error"] is None
    assert (_state(db, a), _state(db, b)) == ("sent", "skip")


def test_playing_now_payload_has_no_listened_at(fake, monkeypatch):
    class Inline:
        def __init__(self, target, **kw):
            self.target = target

        def start(self):
            self.target()
    monkeypatch.setattr(lb.threading, "Thread", Inline)
    lb.playing_now(CFG, {"title": "T", "artist": "A"}, "admin")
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


def _enable(client, csrf):
    r = client.post("/api/settings/listenbrainz", headers=csrf,
                    json={"listenbrainz_enabled": True, "listenbrainz_token": TOKEN})
    assert r.status_code == 200


@pytest.fixture
def sync_submit(monkeypatch):
    monkeypatch.setattr(lb, "submit_play_async", lambda db, cfg, i: lb.submit_play(db, cfg, i))


def test_settings_mask_token_and_keep_it(client, base_config):
    csrf = _login(client)
    _enable(client, csrf)
    resp = client.get("/api/settings")
    s = resp.get_json()["settings"]
    assert s["listenbrainz_enabled"] is True and s["listenbrainz_token"] == "********"
    assert TOKEN not in resp.get_data(as_text=True)
    # saving the masked value back must not overwrite the real token
    client.post("/api/settings/listenbrainz", headers=csrf,
                json={"listenbrainz_enabled": True, "listenbrainz_token": "********"})
    settings_file = base_config["db_path"].replace("bpm_tagger.db", "settings.json")
    with open(settings_file) as f:
        assert json.load(f)["listenbrainz_token"] == TOKEN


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
    assert client.post("/api/settings/listenbrainz/backfill", headers=csrf).status_code == 400
    path = _seed(base_config)
    # Played before ListenBrainz was turned on: recorded, never exported.
    client.post("/api/scrobble", json={"path": path}, headers=csrf)
    assert fake.calls == []
    _enable(client, csrf)
    assert client.post("/api/settings/listenbrainz/backfill", headers=csrf).status_code == 200
    body = {}
    for _ in range(100):
        body = client.get("/api/settings/listenbrainz/backfill").get_json()
        if not body["running"]:
            break
        time.sleep(0.05)
    assert not body["running"] and body["error"] is None
    assert body["counts"] == {"sent": 1, "pending": 0, "unsent": 0}
    assert [c[0] for c in fake.calls] == ["import"]
