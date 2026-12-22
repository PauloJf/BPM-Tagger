"""How responses travel (web/transport.py): gzip, asset caching, body limits; and
the login's bounded state."""

import gzip

import pytest

from bpm_tagger.web import app as app_mod
from bpm_tagger.web import auth, transport


@pytest.fixture
def dist(tmp_path, monkeypatch):
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "assets" / "index-abc123.js").write_text("console.log('hello');\n" * 200)
    (root / "assets" / "pic-abc123.png").write_bytes(b"\x89PNG" + b"\0" * 5000)
    (root / "index.html").write_text("<!doctype html>" + " " * 2000)
    monkeypatch.setattr(app_mod, "_FRONTEND_DIST", root)
    return root


def _login(client):
    assert client.post("/api/login", json={"password": "s3cret"}).status_code == 200


def test_assets_are_compressed_and_cached_for_good(client, dist):
    r = client.get("/assets/index-abc123.js", headers={"Accept-Encoding": "gzip"})
    assert r.headers["Content-Encoding"] == "gzip" and "immutable" in r.headers["Cache-Control"]
    assert gzip.decompress(r.data) == (dist / "assets" / "index-abc123.js").read_bytes()
    assert "javascript" in r.mimetype
    plain = client.get("/assets/index-abc123.js")
    assert "Content-Encoding" not in plain.headers and "Accept-Encoding" in plain.headers["Vary"]
    png = client.get("/assets/pic-abc123.png", headers={"Accept-Encoding": "gzip"})
    assert "Content-Encoding" not in png.headers and "immutable" in png.headers["Cache-Control"]


def test_a_publicly_cached_asset_never_carries_a_session(client, dist):
    _login(client)
    assert client.get("/api/tracks").headers.getlist("Set-Cookie")      # the sliding session
    r = client.get("/assets/index-abc123.js")
    assert not r.headers.getlist("Set-Cookie") and "Cookie" not in r.headers["Vary"]


def test_missing_and_outside_assets_are_404(client, dist):
    assert client.get("/assets/nope.js").status_code == 404
    assert client.get("/assets/../index.html").status_code in (200, 404)
    assert client.get("/assets/%2e%2e/index.html").status_code == 404


def test_the_shell_is_not_cached_for_good(client, dist):
    r = client.get("/run")
    assert r.status_code == 200 and "immutable" not in r.headers.get("Cache-Control", "")


def test_json_is_compressed_when_large_and_accepted(client, app):
    _login(client)
    db = app.extensions["state"].db
    for i in range(20):
        db.upsert_track(f"/music/{i:03}.mp3", "1:1", 120.0, None, None, 120.0, 0.9, "librosa", "done")
    r = client.get("/api/tracks", headers={"Accept-Encoding": "gzip"})
    assert r.headers["Content-Encoding"] == "gzip"
    assert int(r.headers["Content-Length"]) == len(r.data)
    assert r.data.startswith(b"\x1f\x8b") and gzip.decompress(r.data) == client.get("/api/tracks").data


def test_the_csrf_token_response_is_never_compressed(client, monkeypatch):
    monkeypatch.setattr(transport, "MIN_GZIP_BYTES", 1)
    assert "Content-Encoding" not in client.get("/api/me", headers={"Accept-Encoding": "gzip"}).headers


def test_oversized_bodies_are_refused_unread(client):
    r = client.post("/api/login", data=b"x" * (transport.MAX_LOGIN_BODY + 1))
    assert r.status_code == 413
    _login(client)
    r = client.post("/api/settings/scan", data=b"{}",
                    environ_overrides={"CONTENT_LENGTH": str(transport.MAX_BODY + 1)})
    assert r.status_code == 413


def test_csp_closes_the_directives_default_src_does_not_cover(client):
    csp = client.get("/healthz").headers["Content-Security-Policy"]
    for part in ("object-src 'none'", "base-uri 'self'", "form-action 'self'", "frame-ancestors 'none'"):
        assert part in csp


# ── login state ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("body", ["[1]", '"x"', "nonsense", '{"password": ["a"]}'])
def test_login_survives_odd_bodies(client, body):
    assert client.post("/api/login", data=body).status_code == 401


def test_login_attempts_do_not_pile_up(app):
    st = app.extensions["state"]
    for i in range(100):
        now = 1000.0 + i * 100             # each one outside the last one's window
        assert not st.login_locked(f"10.0.0.{i}", f"user{i}", now)
        st.login_failed(f"10.0.0.{i}", f"user{i}", now)
    assert len(st.login_attempts) == len(st.account_attempts) == 1
    assert not st.login_lockout_until and not st.account_lockout_until


def test_a_long_username_is_not_kept_whole(client, app):
    client.post("/api/login", json={"username": "u" * 5000, "password": "x"})
    assert max(map(len, app.extensions["state"].account_attempts)) <= 256


def test_unknown_usernames_cost_a_hash_check_too(app, monkeypatch):
    seen = []
    monkeypatch.setattr("werkzeug.security.check_password_hash", lambda h, c: seen.append(h) or False)
    with app.test_request_context():
        assert auth.verify_player("nobody", "guess") is None
    assert seen == [auth._decoy_hash()]
