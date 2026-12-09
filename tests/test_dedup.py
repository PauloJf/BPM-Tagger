"""Logical dedup (docs/plans/users-and-libraries.md, step 4): fingerprints,
automatic links on strong evidence only, repointing, undo, swaps and healing."""

import sqlite3

import numpy as np
import pytest

from bpm_tagger.bpm import fingerprint as fp
from bpm_tagger.db import BPMDatabase

pytestmark = pytest.mark.core

RNG = np.random.default_rng(7)


def _print(n=900, base=None, flip=0.0, shift=0):
    raw = base.copy() if base is not None else RNG.integers(0, 2**32, n, dtype=np.uint64).astype(np.uint32)
    if flip:
        mask = RNG.random((len(raw), 32)) < flip
        bits = (mask * (1 << np.arange(32, dtype=np.uint64))).sum(axis=1).astype(np.uint32)
        raw = np.bitwise_xor(raw, bits)
    if shift:
        raw = raw[shift:]
    return raw


def _add(db, path, **cols):
    cols = {"status": "done", "file_hash": "h", **cols}
    conn = sqlite3.connect(db.db_path)
    keys = ["file_path", *cols]
    cur = conn.execute(f"INSERT INTO tracks ({', '.join(keys)}) VALUES ({', '.join('?' * len(keys))})",
                       [path, *cols.values()])
    conn.commit()
    conn.close()
    return cur.lastrowid


def _get(db, tid):
    conn = sqlite3.connect(db.db_path)
    conn.row_factory = sqlite3.Row
    row = dict(conn.execute("SELECT * FROM tracks WHERE id = ?", (tid,)).fetchone())
    conn.close()
    return row


@pytest.fixture
def db(tmp_path):
    return BPMDatabase(str(tmp_path / "t.db"))


# ── fingerprint maths ────────────────────────────────────────────────────────

def test_bit_error_rate():
    a = _print()
    enc = fp.encode(a)
    assert fp.decode(enc).tolist() == a.tolist()
    assert fp.bit_error_rate(enc, enc) == 0.0
    assert fp.same_recording(enc, fp.encode(_print(base=a, flip=0.05)))     # another encode
    assert fp.same_recording(enc, fp.encode(_print(base=a, shift=3)))       # a little offset
    unrelated = fp.bit_error_rate(enc, fp.encode(_print()))
    assert 0.4 < unrelated < 0.6 and not fp.same_recording(enc, fp.encode(_print()))
    assert fp.bit_error_rate(enc, fp.encode(a[:10])) is None                 # too short


def test_fingerprint_file_reads_fpcalc(monkeypatch):
    monkeypatch.setattr(fp, "_run_fpcalc", lambda p: {"duration": 201.5, "fingerprint": [1, 2, 3]})
    enc, dur = fp.fingerprint_file("x.mp3")
    assert fp.decode(enc).tolist() == [1, 2, 3] and dur == 201.5
    monkeypatch.setattr(fp, "_run_fpcalc", lambda p: None)
    assert fp.fingerprint_file("x.mp3") is None


# ── linking ──────────────────────────────────────────────────────────────────

def test_same_isrc_close_durations_link_and_lossless_wins(db):
    mp3 = _add(db, "/m/a.mp3", isrc="USX1", duration_ms=200_000, title="A")
    flac = _add(db, "/m/a.flac", isrc="usx1", duration_ms=201_500)
    far = _add(db, "/m/a-edit.mp3", isrc="USX1", duration_ms=150_000)
    db.set_rating("player:1", "/m/a.mp3", 5)
    db.set_rating("player:1", "/m/a.flac", 3)
    db.record_play_event("player:1", "/m/a.mp3")
    res = db.run_linking()
    assert res["linked"] == 1
    c = _get(db, mp3)
    assert c["canonical_id"] == flac and c["status"] == "deleted" and c["hidden_status"] == "done"
    assert _get(db, far)["canonical_id"] is None                 # 50 s shorter: a different cut
    assert db.owner_marks("player:1") == {"/m/a.flac": (5, False)}  # higher rating kept
    assert db.list_play_events()[0]["track_id"] == flac
    assert db.resolve_track_id(mp3) == flac
    assert db.run_linking()["linked"] == 0                      # idempotent


def test_artist_and_title_alone_never_link(db):
    _add(db, "/m/a.mp3", norm_artist="x", norm_title="song", duration_ms=200_000)
    _add(db, "/m/b.mp3", norm_artist="x", norm_title="song", duration_ms=200_000)
    assert db.run_linking(use_fingerprints=True)["linked"] == 0


def test_fingerprints_link_close_copies_and_flag_different_cuts(db):
    base = _print()
    a = _add(db, "/m/a.mp3", norm_artist="x", norm_title="song", duration_ms=200_000,
             fingerprint=fp.encode(base), fingerprint_hash="h")
    b = _add(db, "/m/b.m4a", norm_artist="x", norm_title="song", duration_ms=200_900,
             fingerprint=fp.encode(_print(base=base, flip=0.04)), fingerprint_hash="h")
    c = _add(db, "/m/c.mp3", norm_artist="x", norm_title="song", duration_ms=380_000,
             fingerprint=fp.encode(_print(base=base, flip=0.03)), fingerprint_hash="h")
    assert db.run_linking(use_fingerprints=False)["linked"] == 0
    res = db.run_linking(use_fingerprints=True)
    assert res["linked"] == 1 and res["review"] >= 1
    linked = {_get(db, a)["canonical_id"], _get(db, b)["canonical_id"]}
    assert linked in ({None, a}, {None, b})
    assert _get(db, c)["canonical_id"] is None


def test_stale_fingerprints_are_ignored(db):
    base = _print()
    _add(db, "/m/a.mp3", duration_ms=1000, norm_title="s", fingerprint=fp.encode(base),
         fingerprint_hash="old")
    _add(db, "/m/b.mp3", duration_ms=1000, norm_title="s", fingerprint=fp.encode(base),
         fingerprint_hash="h")
    assert db.run_linking(use_fingerprints=True)["linked"] == 0


# ── undo, swap, heal, and staying hidden ─────────────────────────────────────

def test_unlink_restores_the_copy(db):
    a = _add(db, "/m/a.mp3", isrc="I", duration_ms=1000)
    b = _add(db, "/m/b.flac", isrc="I", duration_ms=1000)
    db.run_linking()
    assert db.unlink_copy(a) is True
    row = _get(db, a)
    assert row["canonical_id"] is None and row["status"] == "done" and row["hidden_status"] is None
    assert db.resolve_track_id(a) == a and _get(db, b)["canonical_id"] is None
    assert db.unlink_copy(a) is False


def test_make_canonical_swaps_and_is_pinned(db):
    a = _add(db, "/m/a.mp3", isrc="I", duration_ms=1000)
    b = _add(db, "/m/b.flac", isrc="I", duration_ms=1000)
    c = _add(db, "/m/c.ogg", isrc="I", duration_ms=1000)
    db.run_linking()
    assert _get(db, a)["canonical_id"] == b
    db.make_canonical(a)
    assert _get(db, a)["canonical_id"] is None and _get(db, a)["status"] == "done"
    assert _get(db, b)["canonical_id"] == a and _get(db, c)["canonical_id"] == a
    assert db.resolve_track_id(b) == a and db.resolve_track_id(c) == a
    db.run_linking()                                  # the pin survives a later pass
    assert _get(db, a)["canonical_id"] is None


def test_a_missing_song_falls_back_to_its_copy(db, tmp_path):
    mp3 = tmp_path / "a.mp3"
    mp3.write_bytes(b"x")
    a = _add(db, str(mp3), isrc="I", duration_ms=1000)
    b = _add(db, "/m/b.flac", isrc="I", duration_ms=1000)
    db.run_linking()
    assert _get(db, a)["canonical_id"] == b
    db.mark_deleted("/m/b.flac")
    assert db.run_linking()["healed"] == 1
    assert _get(db, a)["canonical_id"] is None and _get(db, a)["status"] == "done"
    assert _get(db, b)["canonical_id"] == a


def test_a_copy_whose_file_is_gone_does_not_take_over(db):
    _add(db, "/gone/a.mp3", isrc="I", duration_ms=1000)
    _add(db, "/gone/b.flac", isrc="I", duration_ms=1000)
    db.run_linking()
    db.mark_deleted("/gone/b.flac")
    assert db.run_linking()["healed"] == 0


def test_scans_and_folder_toggles_leave_copies_hidden(db, tmp_path):
    a = _add(db, "/m/a.mp3", isrc="I", duration_ms=1000, file_hash="1")
    _add(db, "/m/b.flac", isrc="I", duration_ms=1000)
    db.run_linking()
    db.bulk_register_pending([("/m/a.mp3", "2")])
    assert _get(db, a)["status"] == "deleted"
    db.upsert_track("/m/a.mp3", "3", 120, None, None, None, 1.0, "x", "done")
    row = _get(db, a)
    assert row["status"] == "deleted" and row["hidden_status"] == "done"


# ── scanner and API ──────────────────────────────────────────────────────────

def test_scanner_fingerprints_and_links(tmp_path, monkeypatch):
    from bpm_tagger.config import build_config
    from bpm_tagger.scan.scanner import BPMTagger
    monkeypatch.setenv("MUSIC_DIR", str(tmp_path))
    monkeypatch.setenv("DB_PATH", str(tmp_path / "s.db"))
    tagger = BPMTagger(build_config())
    base = _print()
    prints = {"/m/a.mp3": fp.encode(base), "/m/b.mp3": fp.encode(_print(base=base, flip=0.02))}
    monkeypatch.setattr(fp, "available", lambda: True)
    monkeypatch.setattr(fp, "fingerprint_file", lambda p: (prints[p], 200.0) if p in prints else None)
    for p in prints:
        _add(tagger.db, p, norm_title="t", duration_ms=200_000)
    assert tagger.fingerprint_pending() == 2
    assert tagger.db.fingerprint_counts() == {"done": 2, "left": 0}
    assert tagger.link_copies()["linked"] == 1


def _login(client):
    assert client.post("/api/login", json={"password": "s3cret"}).status_code == 200
    return {"X-CSRF-Token": client.get("/api/me").get_json()["csrf_token"]}


@pytest.mark.no_core
def test_api_manual_link_unlink_and_list(client, base_config):
    csrf = _login(client)
    db = BPMDatabase(base_config["db_path"])
    a = _add(db, "/m/a.mp3")
    b = _add(db, "/m/b.mp3")
    r = client.post("/api/dedup/link", headers=csrf, json={"keep": "/m/b.mp3", "paths": ["/m/a.mp3", "/m/b.mp3"]})
    assert r.status_code == 200 and r.get_json()["linked"] == 1
    body = client.get("/api/dedup").get_json()
    assert [c["id"] for c in body["copies"]] == [a] and body["copies"][0]["canonical_id"] == b
    assert "available" in body["fingerprints"]
    assert client.post("/api/dedup/unlink", headers=csrf, json={"copy_id": a}).status_code == 200
    assert client.get("/api/dedup").get_json()["copies"] == []
    assert client.post("/api/dedup/run", headers=csrf).get_json()["ok"] is True
