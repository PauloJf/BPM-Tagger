"""The optional MCP server (POST /api/mcp): off by default, API-key auth with the
mcp / mcp:write scopes, the JSON-RPC handshake, and the tools reusing the SPA's
write paths (path checks, tag writing, ratings) with dry runs."""

import numpy as np
import pytest
import soundfile as sf
from conftest import _make_app
from mutagen.flac import FLAC

from bpm_tagger.bpm.tags import get_file_hash


@pytest.fixture
def app(base_config):
    app = _make_app(base_config)
    app.extensions["state"].config["mcp_enabled"] = True
    return app


def _flac(path, **tags):
    path.parent.mkdir(parents=True, exist_ok=True)
    sr = 8000
    y = (0.1 * np.sin(2 * np.pi * 220 * np.arange(sr) / sr)).astype("float32")
    sf.write(str(path), y, sr, format="FLAC")
    f = FLAC(str(path))
    for k, v in tags.items():
        f[k] = v
    f.save()
    return str(path)


@pytest.fixture
def library(app, base_config, tmp_path):
    """Two indexed tracks: one confident, one waiting for review."""
    from pathlib import Path
    db = app.extensions["state"].db
    music = Path(base_config["music_dir"])
    a = _flac(music / "A" / "one.flac", title="One", artist="Alpha", genre="Rock")
    b = _flac(music / "B" / "two.flac", title="Two", artist="Beta")
    db.upsert_track(a, get_file_hash(a), 128.0, None, 127.9, 128.1, 0.9, "essentia", "done")
    db.upsert_track(b, get_file_hash(b), 87.0, None, 87.0, 174.0, 0.2, "librosa", "done", needs_review=True)
    db.update_track_tags(a, {"title": "One", "artist": "Alpha", "genre": "Rock"}, get_file_hash(a))
    db.update_track_tags(b, {"title": "Two", "artist": "Beta"}, get_file_hash(b))
    return a, b


def _admin(app):
    c = app.test_client()
    assert c.post("/api/login", json={"password": "s3cret"}).status_code == 200
    return c, {"X-CSRF-Token": c.get("/api/me").get_json()["csrf_token"]}


def _key(app, scopes):
    c, csrf = _admin(app)
    r = c.post("/api/api-keys", json={"name": "Claude", "scopes": list(scopes)}, headers=csrf)
    assert r.status_code == 201, r.get_json()
    return r.get_json()["secret"]


def _rpc(app, key, method, params=None, mid=1, **headers):
    msg = {"jsonrpc": "2.0", "method": method}
    if mid is not None:
        msg["id"] = mid
    if params is not None:
        msg["params"] = params
    return app.test_client().post("/api/mcp", json=msg,
                                  headers={"Authorization": f"Bearer {key}", **headers})


def _call(app, key, name, **args):
    r = _rpc(app, key, "tools/call", {"name": name, "arguments": args})
    assert r.status_code == 200, r.data
    return r.get_json()


def _ok(app, key, name, **args):
    body = _call(app, key, name, **args)
    res = body["result"]
    assert res["isError"] is False, res["content"][0]["text"]
    return res["structuredContent"]


def _err(app, key, name, **args):
    res = _call(app, key, name, **args)["result"]
    assert res["isError"] is True
    return res["content"][0]["text"]


# ── switch, auth, protocol ───────────────────────────────────────────────────

def test_off_by_default_and_the_admin_toggle(base_config):
    app = _make_app(base_config)
    key = _key(app, ["mcp"])
    assert _rpc(app, key, "ping").status_code == 404
    c, csrf = _admin(app)
    r = c.post("/api/settings/mcp", json={"enabled": True}, headers=csrf)
    assert r.get_json() == {"ok": True, "enabled": True}
    assert _rpc(app, key, "ping").get_json()["result"] == {}
    assert c.get("/api/settings").get_json()["settings"]["mcp_enabled"] is True


def test_toggle_needs_csrf_and_a_login(base_config):
    app = _make_app(base_config)
    assert app.test_client().post("/api/settings/mcp", json={"enabled": True}).status_code in (401, 403)
    c, _ = _admin(app)
    assert c.post("/api/settings/mcp", json={"enabled": True}).status_code in (400, 403)


def test_needs_an_mcp_key(app):
    assert app.test_client().post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 401
    assert _rpc(app, _key(app, ["ingest"]), "ping").status_code == 401
    assert _rpc(app, "bpt_not-a-real-key", "ping").status_code == 401
    assert _rpc(app, _key(app, ["mcp"]), "ping").status_code == 200


def test_revoked_key_stops_working(app):
    key = _key(app, ["mcp"])
    c, csrf = _admin(app)
    kid = c.get("/api/api-keys").get_json()["keys"][0]["id"]
    c.post(f"/api/api-keys/{kid}/revoke", json={}, headers=csrf)
    assert _rpc(app, key, "ping").status_code == 401


def test_cross_origin_browser_requests_are_refused(app):
    key = _key(app, ["mcp"])
    assert _rpc(app, key, "ping", Origin="https://evil.example").status_code == 403
    assert _rpc(app, key, "ping", Origin="http://localhost").status_code == 200


def test_initialize_and_notifications(app):
    key = _key(app, ["mcp"])
    r = _rpc(app, key, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                      "clientInfo": {"name": "test", "version": "0"}})
    res = r.get_json()["result"]
    assert res["protocolVersion"] == "2025-03-26"
    assert res["serverInfo"]["name"] == "bpm-tagger"
    assert "tools" in res["capabilities"]
    assert "read-only" in res["instructions"]
    unknown = _rpc(app, key, "initialize", {"protocolVersion": "1999-01-01"}).get_json()["result"]
    assert unknown["protocolVersion"] == "2025-06-18"
    n = _rpc(app, key, "notifications/initialized", mid=None)
    assert n.status_code == 202 and n.data == b""
    assert _rpc(app, key, "nope").get_json()["error"]["code"] == -32601
    bad = app.test_client().post("/api/mcp", data="{", content_type="application/json",
                                 headers={"Authorization": f"Bearer {key}"})
    assert bad.status_code == 400 and bad.get_json()["error"]["code"] == -32700
    assert app.test_client().get("/api/mcp", headers={"Authorization": f"Bearer {key}"}).status_code == 405


def test_read_keys_see_only_read_tools(app):
    read = {t["name"] for t in _rpc(app, _key(app, ["mcp"]), "tools/list").get_json()["result"]["tools"]}
    full = _rpc(app, _key(app, ["mcp:write"]), "tools/list").get_json()["result"]["tools"]
    names = {t["name"] for t in full}
    assert {"search_tracks", "get_track", "library_stats"} <= read
    assert "set_bpm" not in read and {"set_bpm", "edit_tags", "rate_track"} <= names
    set_bpm = next(t for t in full if t["name"] == "set_bpm")
    assert "dry_run" in set_bpm["inputSchema"]["properties"]
    assert set_bpm["annotations"]["readOnlyHint"] is False
    r = _rpc(app, _key(app, ["mcp"]), "tools/call", {"name": "set_bpm", "arguments": {"path": "x", "bpm": 120}})
    assert r.get_json()["error"]["code"] == -32602


# ── read tools ───────────────────────────────────────────────────────────────

def test_search_filters(app, library):
    a, b = library
    key = _key(app, ["mcp"])
    assert _ok(app, key, "search_tracks")["total"] == 2
    review = _ok(app, key, "search_tracks", filter="review")
    assert [t["file_path"] for t in review["tracks"]] == [b]
    assert [t["file_path"] for t in _ok(app, key, "search_tracks", missing="genre")["tracks"]] == [b]
    assert [t["file_path"] for t in _ok(app, key, "search_tracks", genre="rock")["tracks"]] == [a]
    assert [t["file_path"] for t in _ok(app, key, "search_tracks", artist="alp")["tracks"]] == [a]
    assert _ok(app, key, "search_tracks", bpm=172, bpm_tolerance=3, cadence=True)["tracks"][0]["file_path"] == b
    assert _ok(app, key, "search_tracks", max_confidence=0.5)["total"] == 1
    page = _ok(app, key, "search_tracks", limit=1)
    assert page["count"] == 1 and page["has_more"] is True
    assert "filter must be" in _err(app, key, "search_tracks", filter="bogus")
    assert "Unknown argument" in _err(app, key, "search_tracks", colour="red")


def test_get_track_and_stats(app, library):
    a, _ = library
    key = _key(app, ["mcp"])
    t = _ok(app, key, "get_track", path=a)
    assert t["bpm_es"] == 127.9 and t["bpm_lb"] == 128.1 and t["bpm_confidence"] == 0.9
    assert t["genres"] == ["Rock"] and t["mark"]["rating"] is None
    assert "waveform_peaks" not in t and "file_hash" not in t and t["file_exists"] is True
    assert "No track" in _err(app, key, "get_track", path=a + ".missing")
    stats = _ok(app, key, "library_stats")
    assert stats["summary"]["total"] == 2 and stats["missing"]["genre"] == 1
    assert stats["top_genres"][0]["genre"] == "Rock"


def test_paths_outside_the_music_folders_are_refused(app, library, tmp_path):
    outside = _flac(tmp_path / "elsewhere" / "x.flac", title="X")
    assert "Not inside an enabled music folder" in _err(app, _key(app, ["mcp"]), "get_track", path=outside)


# ── write tools ──────────────────────────────────────────────────────────────

def test_set_bpm_dry_run_then_for_real(app, library):
    _, b = library
    key = _key(app, ["mcp:write"])
    db = app.extensions["state"].db
    preview = _ok(app, key, "set_bpm", path=b, bpm=174, dry_run=True)
    assert preview["dry_run"] is True and preview["bpm"] == [87.0, 174.0]
    assert db.get_track(b)["bpm"] == 87.0 and not db.get_track(b)["locked"]
    _ok(app, key, "set_bpm", path=b, bpm=174)
    row = db.get_track(b)
    assert row["bpm"] == 174.0 and row["locked"] == 1
    assert "between" in _err(app, key, "set_bpm", path=b, bpm=5)
    _ok(app, key, "unlock_bpm", path=b)
    assert not db.get_track(b)["locked"]


def test_mark_reviewed(app, library):
    _, b = library
    key = _key(app, ["mcp:write"])
    assert _ok(app, key, "mark_reviewed", paths=[b])["review_count"] == 0
    assert _ok(app, key, "search_tracks", filter="review")["total"] == 0


def test_edit_tags_writes_the_file_and_the_index(app, library):
    _, b = library
    key = _key(app, ["mcp:write"])
    db = app.extensions["state"].db
    preview = _ok(app, key, "edit_tags", path=b, genre="Drum & Bass; Jungle", year=1995, dry_run=True)
    assert preview["changes"] == {"year": [None, 1995], "genre": [None, "Drum & Bass; Jungle"]}
    assert "genre" not in FLAC(b)
    _ok(app, key, "edit_tags", path=b, genre="Drum & Bass; Jungle", year=1995)
    f = FLAC(b)
    assert f["genre"] == ["Drum & Bass; Jungle"] and f["title"] == ["Two"]
    row = db.get_track(b)
    assert row["genre"] == "Drum & Bass; Jungle" and row["year"] == 1995 and row["title"] == "Two"
    assert row["file_hash"] == get_file_hash(b)          # the watcher won't re-analyse it
    assert _ok(app, key, "search_tracks", genre="jungle")["tracks"][0]["file_path"] == b
    assert "Invalid ISRC" in _err(app, key, "edit_tags", path=b, isrc="nope")
    assert "can't be cleared" in _err(app, key, "edit_tags", path=b, title=" ")


def test_spa_tag_edit_leaves_genre_alone(app, library):
    a, _ = library
    c, csrf = _admin(app)
    r = c.put("/api/track/tags", json={"file_path": a, "title": "One!", "artist": "Alpha"}, headers=csrf)
    assert r.get_json()["ok"] is True
    assert app.extensions["state"].db.get_track(a)["genre"] == "Rock"


def test_rate_track_is_the_admins(app, library):
    a, _ = library
    key = _key(app, ["mcp:write"])
    db = app.extensions["state"].db
    assert _ok(app, key, "rate_track", path=a, rating=5, dry_run=True)["after"]["rating"] == 5
    assert db.get_mark("admin", a)["rating"] is None
    out = _ok(app, key, "rate_track", path=a, rating=5, disliked=True)
    assert out["after"] == {"rating": 5, "disliked": True, "starred": True}
    assert db.get_mark("admin", a)["rating"] == 5
    assert _ok(app, key, "search_tracks", filter="rated5")["tracks"][0]["rating"] == 5
    _ok(app, key, "rate_track", path=a, rating=0)
    assert db.get_mark("admin", a)["rating"] is None


def test_add_to_playlist(app, library):
    a, b = library
    key = _key(app, ["mcp:write"])
    assert _ok(app, key, "add_to_playlist", paths=[a], new_playlist_name="Tempo", dry_run=True)["dry_run"]
    assert _ok(app, key, "list_playlists")["playlists"] == []
    made = _ok(app, key, "add_to_playlist", paths=[a, b], new_playlist_name="Tempo")
    pid = made["playlist"]["id"]
    assert _ok(app, key, "search_tracks", playlist_id=pid)["total"] == 2
    again = _ok(app, key, "add_to_playlist", paths=[a], playlist_id=pid)
    assert again["counts"]["already_present"] == 1
    assert "either" in _err(app, key, "add_to_playlist", paths=[a])
    tracks = _ok(app, key, "get_playlist_tracks", playlist_id=pid)
    assert tracks["total"] == 2


def test_reanalyze_needs_a_tagger(app, library):
    a, _ = library
    app.extensions["state"].tagger = None
    assert "not available" in _err(app, _key(app, ["mcp:write"]), "reanalyze_track", path=a)


# ── the same tools as plain REST (/api/v1/tools) ─────────────────────────────

def _rest(app, key, name=None, body=None, **headers):
    c = app.test_client()
    h = {"Authorization": f"Bearer {key}", **headers}
    if name is None:
        return c.get("/api/v1/tools", headers=h)
    return c.post(f"/api/v1/tools/{name}", json=body if body is not None else {}, headers=h)


def test_rest_lists_what_the_key_may_call(app):
    read = _rest(app, _key(app, ["mcp"])).get_json()
    assert read["can_write"] is False
    assert "search_tracks" in {t["name"] for t in read["tools"]}
    assert "set_bpm" not in {t["name"] for t in read["tools"]}
    full = _rest(app, _key(app, ["mcp:write"])).get_json()
    assert full["can_write"] is True and "set_bpm" in {t["name"] for t in full["tools"]}


def test_rest_auth_and_switch(app, base_config):
    assert app.test_client().get("/api/v1/tools").status_code == 401
    assert _rest(app, _key(app, ["ingest"])).status_code == 401
    assert _rest(app, _key(app, ["mcp"]), Origin="https://evil.example").status_code == 403
    off = _make_app({**base_config, "mcp_enabled": False, "db_path": base_config["db_path"] + ".off"})
    assert _rest(off, _key(off, ["mcp"])).status_code == 404


def test_rest_calls_tools(app, library):
    a, b = library
    read, write = _key(app, ["mcp"]), _key(app, ["mcp:write"])
    r = _rest(app, read, "search_tracks", {"filter": "review"})
    assert r.status_code == 200 and [t["file_path"] for t in r.get_json()["tracks"]] == [b]
    assert _rest(app, read, "library_stats", None).get_json()["summary"]["total"] == 2
    denied = _rest(app, read, "set_bpm", {"path": b, "bpm": 174})
    assert denied.status_code == 403 and denied.get_json()["error"] == "forbidden"
    assert _rest(app, read, "nope").status_code == 404
    bad = _rest(app, read, "get_track", {"path": a + ".missing"})
    assert bad.status_code == 400 and "No track" in bad.get_json()["message"]
    assert _rest(app, read, "search_tracks", ["not", "an", "object"]).status_code == 400
    preview = _rest(app, write, "set_bpm", {"path": b, "bpm": 174, "dry_run": True}).get_json()
    assert preview["dry_run"] is True and app.extensions["state"].db.get_track(b)["bpm"] == 87.0
    assert _rest(app, write, "set_bpm", {"path": b, "bpm": 174}).get_json()["ok"] is True
    assert app.extensions["state"].db.get_track(b)["bpm"] == 174.0


def test_rest_needs_no_session_or_csrf(app, library):
    # A bare client with only the key: no login cookie, no CSRF header.
    a, _ = library
    c = app.test_client()
    r = c.post("/api/v1/tools/rate_track", json={"path": a, "rating": 4},
               headers={"Authorization": f"Bearer {_key(app, ['mcp:write'])}"})
    assert r.status_code == 200 and r.get_json()["after"]["rating"] == 4
    assert "Set-Cookie" not in r.headers


def test_keys_can_expire(app, library):
    import sqlite3
    c, csrf = _admin(app)
    r = c.post("/api/api-keys", json={"name": "1h", "scopes": ["mcp"], "expires_in_hours": 1}, headers=csrf)
    assert r.status_code == 201 and r.get_json()["key"]["expires_at"]
    key, kid = r.get_json()["secret"], r.get_json()["key"]["id"]
    assert _rest(app, key).status_code == 200
    with sqlite3.connect(app.extensions["state"].db.db_path) as conn:
        conn.execute("UPDATE api_keys SET expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (kid,))
    assert _rest(app, key).status_code == 401
    assert _rpc(app, key, "ping").status_code == 401
    assert c.get("/api/api-keys").get_json()["keys"][-1]["expired"] is True
    bad = c.post("/api/api-keys", json={"name": "x", "scopes": ["mcp"], "expires_in_hours": 0}, headers=csrf)
    assert bad.status_code == 400 and "expires_in_hours" in bad.get_json()["message"]


def test_tools_find_a_track_whatever_the_accent_encoding(app, base_config):
    """Accented names stored decomposed (NFD) must be found from the composed
    (NFC) spelling an assistant sends back, and the other way round."""
    import unicodedata
    from pathlib import Path
    db = app.extensions["state"].db
    music = Path(base_config["music_dir"])
    nfd = _flac(music / "C" / unicodedata.normalize("NFD", "Dói-me a Cabeça.flac"), title="Dói")
    db.upsert_track(nfd, get_file_hash(nfd), 100.0, None, 100.0, 100.0, 0.9, "essentia", "done")
    key = _key(app, ["mcp:write"])
    nfc = unicodedata.normalize("NFC", nfd)
    assert nfc != nfd
    res = _ok(app, key, "edit_tags", path=nfc, genre="Portuguese Folk")
    assert res["path"] == nfd
    assert db.get_track(nfd)["genre"] == "Portuguese Folk"
    assert FLAC(nfd)["genre"] == ["Portuguese Folk"]


def test_tools_find_a_track_whose_path_mixes_accent_encodings(app, base_config):
    """A folder stored decomposed holding a file stored composed matches
    neither whole-path form; the lookup compares normalized paths instead."""
    import unicodedata
    from pathlib import Path
    db = app.extensions["state"].db
    music = Path(base_config["music_dir"])
    folder = unicodedata.normalize("NFD", "Se Dançar É Só Depois")
    mixed = _flac(music / folder / unicodedata.normalize("NFC", "01 - Só.flac"), title="Só")
    db.upsert_track(mixed, get_file_hash(mixed), 100.0, None, 100.0, 100.0, 0.9, "essentia", "done")
    key = _key(app, ["mcp:write"])
    for form in ("NFC", "NFD"):
        asked = unicodedata.normalize(form, mixed)
        assert asked != mixed
        res = _ok(app, key, "edit_tags", path=asked, genre="Portuguese Folk", dry_run=True)
        assert res["path"] == mixed


def test_edit_tags_rewrites_the_file_when_the_library_already_agrees(app, library):
    """A failed file write used to leave the library updated and every retry a
    no-op ("changes": {}), so the file never caught up."""
    a, _ = library                       # library says genre=Rock
    f = FLAC(a)
    del f["genre"]
    f.save()                             # the file lost it
    key = _key(app, ["mcp:write"])
    res = _ok(app, key, "edit_tags", path=a, genre="Rock")
    assert res["changes"] == {}
    assert FLAC(a)["genre"] == ["Rock"]
