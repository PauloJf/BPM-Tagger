"""Several music folders feed one pool (docs/plans/users-and-libraries.md, step 3)."""

import os
import sqlite3

import pytest
try:  # the Subsonic test needs Flask; the core-only CI job has none
    from test_subsonic import env  # noqa: F401  (pytest fixture)
except ImportError:
    pass

from bpm_tagger.db import BPMDatabase


def _touch(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"x")
    return path


def _row(db, path):
    return db.get_track(path)


def _insert(db, path, status="done"):
    conn = sqlite3.connect(db.db_path)
    conn.execute("INSERT INTO tracks (file_path, status) VALUES (?, ?)", (path, status))
    conn.commit()
    conn.close()


@pytest.fixture
def roots(tmp_path):
    a, b = tmp_path / "music", tmp_path / "more"
    _touch(str(a / "x" / "1.mp3"))
    _touch(str(b / "y" / "2.mp3"))
    return str(a), str(b)


@pytest.fixture
def db(tmp_path, roots):
    d = BPMDatabase(str(tmp_path / "t.db"))
    d.ensure_main_folder(roots[0])
    return d


# ── core ─────────────────────────────────────────────────────────────────────

@pytest.mark.core
def test_music_dir_is_folder_one_and_main(db, roots):
    (f,) = db.list_folders()
    assert (f["id"], f["name"], f["path"], f["is_main"]) == (1, "Music", roots[0], 1)


@pytest.mark.core
def test_folder_id_follows_the_path(db, roots):
    f2 = db.add_folder("More", roots[1])
    p1, p2 = os.path.join(roots[0], "x", "1.mp3"), os.path.join(roots[1], "y", "2.mp3")
    _insert(db, p1)
    _insert(db, p2)
    assert _row(db, p1)["folder_id"] == 1 and _row(db, p2)["folder_id"] == f2["id"]
    db.move_track_path(p2, os.path.join(roots[0], "x", "2.mp3"))
    assert _row(db, os.path.join(roots[0], "x", "2.mp3"))["folder_id"] == 1


@pytest.mark.core
def test_folders_must_be_disjoint_and_exist(db, roots, tmp_path):
    with pytest.raises(ValueError, match="Overlaps"):
        db.add_folder("inner", os.path.join(roots[0], "x"))
    with pytest.raises(ValueError, match="Overlaps"):
        db.add_folder("outer", str(tmp_path))
    with pytest.raises(ValueError, match="does not exist"):
        db.add_folder("nope", str(tmp_path / "nope"))
    with pytest.raises(ValueError, match="absolute"):
        db.add_folder("rel", "music")


@pytest.mark.core
def test_disable_hides_and_enable_restores_without_reanalysis(db, roots):
    f2 = db.add_folder("More", roots[1])
    p2 = os.path.join(roots[1], "y", "2.mp3")
    _insert(db, p2, "done")
    db.set_folder_enabled(f2["id"], False)
    assert _row(db, p2)["status"] == "deleted"
    assert db.count_deleted() == 0            # hidden, not missing
    assert db.purge_deleted() == 0 and _row(db, p2) is not None
    db.set_folder_enabled(f2["id"], True)
    assert _row(db, p2)["status"] == "done" and _row(db, p2)["hidden_status"] is None


@pytest.mark.core
def test_main_folder_rules(db, roots):
    f2 = db.add_folder("More", roots[1])
    with pytest.raises(ValueError):
        db.set_folder_enabled(1, False)       # the main folder stays on
    db.set_main_folder(f2["id"])
    assert db.main_folder()["id"] == f2["id"]
    db.set_folder_enabled(1, False)
    with pytest.raises(ValueError):
        db.set_main_folder(1)                 # a disabled folder can't be main
    with pytest.raises(ValueError):
        db.forget_folder(f2["id"])            # nor can the main one be forgotten


@pytest.mark.core
def test_forget_makes_tracks_missing(db, roots):
    f2 = db.add_folder("More", roots[1])
    p2 = os.path.join(roots[1], "y", "2.mp3")
    _insert(db, p2)
    db.set_folder_enabled(f2["id"], False)
    assert db.forget_folder(f2["id"]) == 1
    row = _row(db, p2)
    assert row["status"] == "deleted" and row["hidden_status"] is None and row["folder_id"] is None
    assert db.count_deleted() == 1 and db.get_folder(f2["id"]) is None


@pytest.mark.core
def test_offline_root_is_reported(db, roots, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    f3 = db.add_folder("Empty", str(empty))
    by = {f["id"]: f for f in db.scan_roots()}
    assert by[1]["online"] == 1 and by[f3["id"]]["online"] == 0


@pytest.mark.core
def test_music_dir_change_moves_folder_one(db, roots):
    db.ensure_main_folder(roots[0] + "/")
    assert db.get_folder(1)["path"] == roots[0]
    db.ensure_main_folder(roots[1])
    assert db.get_folder(1)["path"] == roots[1]


# ── scanner ──────────────────────────────────────────────────────────────────

def test_scanner_walks_every_folder_and_spares_offline_ones(tmp_path, roots, monkeypatch):
    from bpm_tagger.config import build_config
    from bpm_tagger.scan.scanner import BPMTagger
    monkeypatch.setenv("MUSIC_DIR", roots[0])
    monkeypatch.setenv("DB_PATH", str(tmp_path / "s.db"))
    cfg = build_config()
    tagger = BPMTagger(cfg)
    f2 = tagger.db.add_folder("More", roots[1])
    monkeypatch.setattr(tagger, "_process_files_parallel", lambda q, force=False: {})
    monkeypatch.setattr(tagger, "_finish_scan", lambda *a, **k: None)
    monkeypatch.setattr(tagger, "index_tags", lambda: 0)
    tagger.scan_directory()
    p2 = os.path.join(roots[1], "y", "2.mp3")
    assert tagger.db.get_track(p2)["folder_id"] == f2["id"]
    # Unmount the second folder: its tracks must survive the next scan.
    os.remove(p2)
    os.rmdir(os.path.dirname(p2))
    tagger.scan_directory()
    assert tagger.db.get_track(p2)["status"] != "deleted"
    assert tagger.db.get_folder(f2["id"])["online"] == 0


# ── API ──────────────────────────────────────────────────────────────────────

def _login(client):
    assert client.post("/api/login", json={"password": "s3cret"}).status_code == 200
    return {"X-CSRF-Token": client.get("/api/me").get_json()["csrf_token"]}


def test_api_add_toggle_forget_and_pool_guard(client, base_config, tmp_path):
    csrf = _login(client)
    more = tmp_path / "more"
    song = _touch(str(more / "s.mp3"))
    assert client.get("/audio", query_string={"path": song}).status_code == 403   # not in the pool yet
    r = client.post("/api/folders", headers=csrf, json={"name": "More", "path": str(more)})
    assert r.status_code == 200, r.get_json()
    fid = r.get_json()["folder"]["id"]
    assert client.get("/audio", query_string={"path": song}).status_code == 200
    bad = client.post("/api/folders", headers=csrf, json={"name": "x", "path": str(more / "sub")})
    assert bad.status_code == 400
    assert client.post(f"/api/folders/{fid}", headers=csrf, json={"enabled": False}).status_code == 200
    assert client.get("/audio", query_string={"path": song}).status_code == 403   # disabled: out of the pool
    assert client.post(f"/api/folders/{fid}/forget", headers=csrf, json={}).status_code == 400
    assert client.post(f"/api/folders/{fid}/forget", headers=csrf,
                       json={"confirm": True}).status_code == 200
    names = [f["name"] for f in client.get("/api/folders").get_json()["folders"]]
    assert names == ["Music"]


# ── Subsonic folder view ─────────────────────────────────────────────────────

def test_subsonic_lists_one_directory_per_folder(env, tmp_path):  # noqa: F811
    from test_subsonic import _flac, _get, _insert, _json
    st = env["app"].extensions["state"]
    one = _json(_get(env, "getIndexes"))["indexes"]
    assert [a["name"] for i in one["index"] for a in i["artist"]] == ["Artist"]  # unchanged
    more = tmp_path / "more"
    p = str(more / "Other" / "x.flac")
    _flac(p)
    st.db.add_folder("Extra", str(more))
    _insert(st.db.db_path, p, title="X", artist="Other")
    from bpm_tagger.web.subsonic.dirs import _roots_cache
    _roots_cache.clear()
    from bpm_tagger.web.subsonic.dirs import dir_index
    dir_index._cache.clear()
    idx = _json(_get(env, "getIndexes"))["indexes"]
    names = sorted(a["name"] for i in idx["index"] for a in i["artist"])
    assert names == ["Extra", "Music"]
    song = _json(_get(env, "getSong", id=f"tr-{st.db.track_id_for_path(p)}"))["song"]
    assert song["path"] == "Extra/Other/x.flac"
