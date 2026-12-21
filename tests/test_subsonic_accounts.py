# ruff: noqa: F811  (the shared `lib` fixture is a test parameter throughout)
"""Subsonic bookmarks, internet radio, search (1.x), getAvatar and user
management (getUsers, createUser, updateUser, deleteUser, changePassword)."""

import hashlib

from test_subsonic import _json
from test_subsonic_phase2 import lib  # noqa: F401  (fixture)


def _body(r):
    return _json(r)


def _ok(r):
    body = _body(r)
    assert body["status"] == "ok", body
    return body


def _err(r):
    body = _body(r)
    assert body["status"] == "failed", body
    return body["error"]["code"]


def _token_ping(lib, user, pw):
    return _body(lib["app"].test_client().get("/rest/ping", query_string={
        "u": user, "t": hashlib.md5((pw + "s1").encode()).hexdigest(), "s": "s1", "f": "json"}))


def _manage(lib, on=True):
    lib["admin"].post("/api/subsonic/settings", json={"subsonic_user_management": on},
                      headers=lib["csrf"])


# ── Bookmarks ─────────────────────────────────────────────────────────────────

def test_bookmark_roundtrip(lib):
    sid = f"tr-{lib['ids']['run']}"
    _ok(lib["call"]("createBookmark", id=sid, position="61000", comment="hill"))
    _ok(lib["call"]("createBookmark", id=sid, position="62000", comment="top"))   # upsert
    marks = _ok(lib["call"]("getBookmarks"))["bookmarks"]["bookmark"]
    assert len(marks) == 1
    m = marks[0]
    assert m["entry"]["id"] == sid and m["position"] == 62000 and m["comment"] == "top"
    assert m["username"] == "admin" and m["created"] and m["changed"]
    _ok(lib["call"]("deleteBookmark", id=sid))
    assert _ok(lib["call"]("getBookmarks"))["bookmarks"].get("bookmark", []) == []


def test_bookmarks_are_per_account_and_scoped(lib):
    _ok(lib["call"]("createBookmark", id=f"tr-{lib['ids']['run']}", position="1000"))
    # The player has none of the admin's bookmarks…
    assert _ok(lib["call"]("getBookmarks", as_="player"))["bookmarks"].get("bookmark", []) == []
    # …and can't bookmark a song outside its playlists.
    assert _err(lib["call"]("createBookmark", as_="player", id=f"tr-{lib['ids']['other']}",
                            position="1")) == 70


def test_bookmark_needs_position(lib):
    assert _err(lib["call"]("createBookmark", id=f"tr-{lib['ids']['run']}")) == 10


def test_deleting_a_player_drops_its_bookmarks(lib):
    _ok(lib["call"]("createBookmark", as_="player", id=f"tr-{lib['ids']['run']}",
                    position="5"))
    owner = f"player:{lib['player_id']}"
    assert lib["st"].db.list_subsonic_bookmarks(owner)
    lib["admin"].delete(f"/api/players/{lib['player_id']}", headers=lib["csrf"])
    assert lib["st"].db.list_subsonic_bookmarks(owner) == []


# ── Internet radio ────────────────────────────────────────────────────────────

def test_radio_station_crud(lib):
    _ok(lib["call"]("createInternetRadioStation", name="Jazz FM",
                    streamUrl="https://stream.example/jazz", homepageUrl="https://example.com"))
    stations = _ok(lib["call"]("getInternetRadioStations"))[
        "internetRadioStations"]["internetRadioStation"]
    assert [(s["name"], s["streamUrl"], s["homePageUrl"]) for s in stations] == [
        ("Jazz FM", "https://stream.example/jazz", "https://example.com")]
    sid = stations[0]["id"]
    _ok(lib["call"]("updateInternetRadioStation", id=sid, name="Smooth",
                    streamUrl="http://stream.example/smooth"))
    s = _ok(lib["call"]("getInternetRadioStations"))[
        "internetRadioStations"]["internetRadioStation"][0]
    assert (s["name"], s["streamUrl"], s.get("homePageUrl")) == (
        "Smooth", "http://stream.example/smooth", None)
    _ok(lib["call"]("deleteInternetRadioStation", id=sid))
    assert _ok(lib["call"]("getInternetRadioStations"))[
        "internetRadioStations"].get("internetRadioStation", []) == []
    assert _err(lib["call"]("deleteInternetRadioStation", id=sid)) == 70


def test_radio_players_read_only(lib):
    _ok(lib["call"]("createInternetRadioStation", name="A", streamUrl="https://a.example/s"))
    assert len(_ok(lib["call"]("getInternetRadioStations", as_="player"))[
        "internetRadioStations"]["internetRadioStation"]) == 1
    assert _err(lib["call"]("createInternetRadioStation", as_="player", name="B",
                            streamUrl="https://b.example/s")) == 50


def test_radio_rejects_non_http_urls(lib):
    for url in ("javascript:alert(1)", "file:///etc/passwd", "ftp://x.example/a", "not a url"):
        assert _err(lib["call"]("createInternetRadioStation", name="X", streamUrl=url)) == 0
    assert _err(lib["call"]("createInternetRadioStation", name="X")) == 10


# ── search (1.x) ──────────────────────────────────────────────────────────────

def test_search_v1_fields_and_paging(lib):
    res = _ok(lib["call"]("search", artist="Pacer"))["searchResult"]
    assert res["totalHits"] == 2 and {m["title"] for m in res["match"]} == {"Run", "Walk"}
    res = _ok(lib["call"]("search", artist="Pacer", title="walk"))["searchResult"]
    assert [m["title"] for m in res["match"]] == ["Walk"]
    res = _ok(lib["call"]("search", any="else"))["searchResult"]        # album "Elsewhere"
    assert [m["title"] for m in res["match"]] == ["Other"]
    res = _ok(lib["call"]("search", count="1", offset="1"))["searchResult"]
    assert res["offset"] == 1 and res["totalHits"] == 3 and len(res["match"]) == 1


def test_search_v1_respects_scope(lib):
    res = _ok(lib["call"]("search", as_="player", any="Other"))["searchResult"]
    assert res["totalHits"] == 0


# ── Avatar ────────────────────────────────────────────────────────────────────

def test_avatar_is_a_png(lib):
    r = lib["call"]("getAvatar", username="jogger")
    assert r.mimetype == "image/png" and r.data[:8] == b"\x89PNG\r\n\x1a\n"
    assert _err(lib["call"]("getAvatar", username="nobody")) == 70


# ── Users ─────────────────────────────────────────────────────────────────────

def test_get_users_admin_only(lib):
    users = _ok(lib["call"]("getUsers"))["users"]["user"]
    assert [(u["username"], u["adminRole"]) for u in users] == [("admin", True), ("jogger", False)]
    assert _err(lib["call"]("getUsers", as_="player")) == 50


def test_get_user_admin_may_look_up_others(lib):
    assert _ok(lib["call"]("getUser", username="jogger"))["user"]["username"] == "jogger"
    assert _err(lib["call"]("getUser", as_="player", username="admin")) == 50
    assert _ok(lib["call"]("getUser", as_="player"))["user"]["adminRole"] is False


def test_change_own_password(lib):
    _ok(lib["call"]("changePassword", as_="player", username="jogger", password="new-secret-1"))
    assert _token_ping(lib, "jogger", "new-secret-1")["status"] == "ok"
    # Only the Subsonic password: the web login hash is untouched.
    assert lib["st"].db.get_player(lib["player_id"])["password_hash"] == "x"


def test_change_password_enc_and_rules(lib):
    hexpw = "enc:" + "hex-pass-99".encode().hex()
    _ok(lib["call"]("changePassword", username="admin", password=hexpw))
    assert _token_ping(lib, "admin", "hex-pass-99")["status"] == "ok"
    assert _err(lib["call"]("changePassword", username="admin", password="short")) == 0


def test_changing_someone_else_needs_the_setting(lib):
    assert _err(lib["call"]("changePassword", as_="player", username="admin",
                            password="hijacked-123")) == 50
    assert _err(lib["call"]("changePassword", username="jogger", password="reset-pass-1")) == 50
    _manage(lib)
    _ok(lib["call"]("changePassword", username="jogger", password="reset-pass-1"))
    assert _token_ping(lib, "jogger", "reset-pass-1")["status"] == "ok"


def test_user_management_is_off_by_default(lib):
    for method, params in (("createUser", {"username": "new", "password": "password-1",
                                           "email": "n@example.com"}),
                           ("updateUser", {"username": "jogger"}),
                           ("deleteUser", {"username": "jogger"})):
        assert _err(lib["call"](method, **params)) == 50


def test_create_update_delete_user(lib):
    _manage(lib)
    _ok(lib["call"]("createUser", username="Runner2", password="password-1",
                    email="r@example.com"))
    row = lib["st"].db.get_player_by_username("runner2")
    assert row and row["role"] == "member"
    # The password works for both the app and the web login.
    assert _token_ping(lib, "runner2", "password-1")["status"] == "ok"
    from werkzeug.security import check_password_hash
    assert check_password_hash(row["password_hash"], "password-1")
    assert _err(lib["call"]("createUser", username="runner2", password="password-1",
                            email="x@example.com")) == 0
    assert _err(lib["call"]("createUser", username="boss", password="password-1",
                            email="b@example.com", adminRole="true")) == 50

    _ok(lib["call"]("updateUser", username="runner2", password="password-2"))
    assert _token_ping(lib, "runner2", "password-2")["status"] == "ok"
    assert _err(lib["call"]("updateUser", username="admin", password="password-3")) == 50

    _ok(lib["call"]("deleteUser", username="runner2"))
    assert lib["st"].db.get_player_by_username("runner2") is None
    assert _token_ping(lib, "runner2", "password-2")["status"] == "failed"
    assert _err(lib["call"]("deleteUser", username="admin")) == 50
    assert _err(lib["call"]("deleteUser", username="ghost")) == 70


def test_players_cannot_manage_users_even_when_on(lib):
    _manage(lib)
    assert _err(lib["call"]("createUser", as_="player", username="z", password="password-1",
                            email="z@example.com")) == 50
    assert _err(lib["call"]("deleteUser", as_="player", username="jogger")) == 50


def test_setting_shows_in_status(lib):
    assert lib["admin"].get("/api/subsonic").get_json()["user_management"] is False
    _manage(lib)
    assert lib["admin"].get("/api/subsonic").get_json()["user_management"] is True
