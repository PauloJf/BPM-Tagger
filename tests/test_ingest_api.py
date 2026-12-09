"""Step 10 of docs/plans/users-and-libraries.md: the ingest API and its keys.
The scanner is a stand-in that records the file as analysed; linking is the
real one (ISRC + length)."""

import io
import os

import numpy as np
import pytest
import soundfile as sf
from conftest import _make_app
from mutagen.flac import FLAC

from bpm_tagger.bpm.tags import get_file_hash


def _flac_bytes(tmp_path, name="src.flac", seconds=1, **tags):
    p = tmp_path / name
    sr = 8000
    y = (0.1 * np.sin(2 * np.pi * 220 * np.arange(sr * seconds) / sr)).astype("float32")
    sf.write(str(p), y, sr, format="FLAC")
    if tags:
        f = FLAC(str(p))
        for k, v in tags.items():
            f[k] = v
        f.save()
    return p.read_bytes()


class FakeTagger:
    def __init__(self, db):
        self.db, self.seen = db, []

    def process_file(self, path, force=False):
        self.seen.append(path)
        self.db.upsert_track(path, get_file_hash(path), 128.0, None, None, 128.0, 0.9, "librosa", "done")
        return {"status": "tagged", "bpm": 128.0}

    def link_copies(self):
        return self.db.run_linking(use_fingerprints=False)


@pytest.fixture
def app(base_config):
    base_config["extensions"] = {".flac", ".mp3"}
    app = _make_app(base_config)
    st = app.extensions["state"]
    st.tagger = FakeTagger(st.db)
    return app


def _admin(app):
    c = app.test_client()
    assert c.post("/api/login", json={"password": "s3cret"}).status_code == 200
    return c, {"X-CSRF-Token": c.get("/api/me").get_json()["csrf_token"]}


def _key(app, scopes=("ingest",)):
    c, csrf = _admin(app)
    r = c.post("/api/api-keys", json={"name": "Music Grabber", "scopes": list(scopes)}, headers=csrf)
    assert r.status_code == 201
    return r.get_json()["secret"]


def _post(app, key, data, **form):
    c = app.test_client()
    body = {**form}
    if data is not None:
        body["file"] = (io.BytesIO(data), form.pop("filename", "upload.flac"))
        body.pop("filename", None)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return c.post("/api/v1/ingest", data=body, headers=headers, content_type="multipart/form-data")


def test_keys_are_admin_only_shown_once_and_revocable(app, tmp_path):
    c, csrf = _admin(app)
    r = c.post("/api/api-keys", json={"name": "MG", "scopes": ["ingest"]}, headers=csrf)
    secret, row = r.get_json()["secret"], r.get_json()["key"]
    assert secret.startswith("bpt_") and row["prefix"] == secret[:10]
    listed = c.get("/api/api-keys").get_json()["keys"]
    assert secret not in str(listed) and listed[0]["scopes"] == ["ingest"]
    assert c.post("/api/api-keys", json={"name": "x", "scopes": ["admin"]}, headers=csrf).status_code == 400
    data = _flac_bytes(tmp_path, title="T", artist="A")
    assert _post(app, secret, data).status_code == 201
    c.post(f"/api/api-keys/{row['id']}/revoke", headers=csrf)
    assert _post(app, secret, data).status_code == 401
    assert _post(app, None, data).status_code == 401
    assert _post(app, "bpt_wrong", data).status_code == 401
    # a member can't manage keys
    c.post("/api/players", json={"username": "ana", "password": "longpass1", "role": "member"}, headers=csrf)
    m = app.test_client()
    m.post("/api/login", json={"username": "ana", "password": "longpass1"})
    assert m.get("/api/api-keys").status_code == 403


def test_ingest_places_the_file_and_adds_it_for_the_owner(app, base_config, tmp_path):
    key = _key(app)
    c, csrf = _admin(app)
    c.post("/api/players", json={"username": "ana", "password": "longpass1", "role": "member"}, headers=csrf)
    data = _flac_bytes(tmp_path)                      # no tags: the form supplies them
    r = _post(app, key, data, title="Run Song", artist="Pacer", album="Miles", track_no="3", for_owner="ana")
    assert r.status_code == 201, r.get_json()
    out = r.get_json()
    assert out["path"] == "Pacer/Miles/03 - Run Song.flac" and out["linked"] is False
    assert out["track_id"] == out["canonical_id"] and out["bpm"] == 128.0
    dest = os.path.join(base_config["music_dir"], "Pacer", "Miles", "03 - Run Song.flac")
    assert FLAC(dest)["TITLE"] == ["Run Song"]
    st = app.extensions["state"]
    pid = st.db.get_player_by_username("ana")["id"]
    with st.db._connect() as conn:
        row = conn.execute("SELECT state, via FROM library_items WHERE owner = ? AND track_id = ?",
                           (f"player:{pid}", out["track_id"])).fetchone()
        t = conn.execute("SELECT norm_title, norm_artist FROM tracks WHERE id = ?", (out["track_id"],)).fetchone()
    assert tuple(row) == ("added", "upload") and tuple(t) == ("run song", "pacer")
    # The same name again gets " (2)".
    r2 = _post(app, key, data, title="Run Song", artist="Pacer", album="Miles", track_no="3")
    assert r2.get_json()["path"] == "Pacer/Miles/03 - Run Song (2).flac"


def test_a_strong_match_becomes_a_copy_of_the_existing_song(app, tmp_path):
    key = _key(app)
    first = _post(app, key, _flac_bytes(tmp_path, "a.flac", title="Same", artist="Act", isrc="GBXXX2400001"))
    second = _post(app, key, _flac_bytes(tmp_path, "b.flac", title="Same (copy)", artist="Act", isrc="GBXXX2400001"))
    a, b = first.get_json(), second.get_json()
    assert b["linked"] is True and b["canonical_id"] == a["track_id"]


def test_refusals(app, tmp_path):
    key = _key(app)
    assert _post(app, key, None).status_code == 400
    assert _post(app, key, b"abc", filename="notes.txt").get_json()["error"] == "unsupported"
    assert _post(app, key, _flac_bytes(tmp_path)).get_json()["error"] == "no_metadata"
    r = _post(app, key, _flac_bytes(tmp_path, title="T", artist="A"), for_owner="nobody")
    assert r.status_code == 400 and r.get_json()["error"] == "unknown_owner"
    app.extensions["state"].config["ingest_max_mb"] = 0.00001
    assert _post(app, key, _flac_bytes(tmp_path, title="T", artist="A")).status_code == 413
    # Nothing half-written is left behind.
    tmp_dir = os.path.join(os.path.dirname(app.extensions["state"].config["db_path"]), "ingest-tmp")
    assert os.listdir(tmp_dir) == []
