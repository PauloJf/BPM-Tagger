"""CORS on the Subsonic API: browser clients (Feishin web, …) call /rest from
their own origin. Only /rest answers cross-origin; the web UI's /api does not."""

import hashlib

from test_subsonic import _get, env  # noqa: F401  (pytest fixture)

ORIGIN = "http://feishin.lan:9180"


def test_preflight_answers_without_credentials(env):  # noqa: F811
    r = env["client"].options("/rest/ping.view", headers={
        "Origin": ORIGIN,
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "content-type",
    })
    assert r.status_code == 204
    assert r.headers["Access-Control-Allow-Origin"] == "*"
    assert "GET" in r.headers["Access-Control-Allow-Methods"]
    assert r.headers["Access-Control-Allow-Headers"] == "content-type"
    assert "Access-Control-Allow-Credentials" not in r.headers


def test_token_auth_response_is_cross_origin_readable(env):  # noqa: F811
    salt = "abc123"
    token = hashlib.md5((env["pw"] + salt).encode()).hexdigest()
    r = env["client"].get("/rest/ping.view", headers={"Origin": ORIGIN}, query_string={
        "u": "admin", "t": token, "s": salt, "v": "1.13.0", "c": "Feishin", "f": "json"})
    assert r.get_json()["subsonic-response"]["status"] == "ok"
    assert r.headers["Access-Control-Allow-Origin"] == "*"


def test_errors_and_streams_carry_cors_too(env):  # noqa: F811
    bad = env["client"].get("/rest/ping", query_string={"u": "admin", "p": "nope", "f": "json"})
    assert bad.headers["Access-Control-Allow-Origin"] == "*"
    s = _get(env, "stream", id=f"tr-{env['t1']}")
    assert s.status_code == 200
    assert s.headers["Access-Control-Allow-Origin"] == "*"
    assert "Content-Range" in s.headers["Access-Control-Expose-Headers"]


def test_web_api_stays_same_origin(env):  # noqa: F811
    r = env["admin"].get("/api/me", headers={"Origin": ORIGIN})
    assert "Access-Control-Allow-Origin" not in r.headers
