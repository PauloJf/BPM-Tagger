"""Regressions from the 2026-12 security review: each test is a request that
used to do the wrong thing."""

import time

import pytest
from werkzeug.security import generate_password_hash

from bpm_tagger.web import totp
from tests.conftest import _make_app


def _login(app, **body):
    c = app.test_client()
    return c, c.post("/api/login", json=body)


def _csrf(c):
    return {"X-CSRF-Token": c.get("/api/me").get_json()["csrf_token"]}


def _code(secret):
    return totp._hotp(secret, int(time.time() // totp.PERIOD))


@pytest.fixture
def two_factor(app):
    st = app.extensions["state"]
    secret = totp.generate_secret()
    st.config.update(totp_enabled=True, totp_secret=secret, totp_recovery_hashes=[])
    return secret


def test_a_code_signs_in_once(app, two_factor):
    code = _code(two_factor)
    assert _login(app, password="s3cret", totp=code)[1].status_code == 200
    r = _login(app, password="s3cret", totp=code)[1]
    assert (r.status_code, r.get_json()["error"]) == (401, "totp_used")


def test_a_reused_code_does_not_count_towards_the_lockout(app, two_factor):
    code = _code(two_factor)
    _login(app, password="s3cret", totp=code)
    for _ in range(8):
        assert _login(app, password="s3cret", totp=code)[1].status_code == 401


def test_digits_of_another_script_are_just_a_wrong_code(app, two_factor):
    r = _login(app, password="s3cret", totp="١٢٣٤٥٦")[1]
    assert (r.status_code, r.get_json()["error"]) == (401, "totp_invalid")


def test_two_factor_cannot_be_replaced_while_it_is_on(app):
    c, _ = _login(app, password="s3cret")
    h = _csrf(c)
    st = app.extensions["state"]
    # A setup started before 2FA went on (a second tab) can't be finished either.
    pending = c.post("/api/settings/totp/setup", json={}, headers=h).get_json()["secret"]
    st.config.update(totp_enabled=True, totp_secret="ORIGINAL")
    assert c.post("/api/settings/totp/setup", json={}, headers=h).status_code == 409
    assert c.post("/api/settings/totp/confirm", json={"code": _code(pending)}, headers=h).status_code == 409
    assert st.config["totp_secret"] == "ORIGINAL"


def test_confirming_the_password_is_rate_limited_apart_from_the_login(app):
    c, _ = _login(app, password="s3cret")
    h = _csrf(c)
    codes = [c.post("/api/settings/totp/disable", json={"password": f"no{i}"}, headers=h).status_code
             for i in range(7)]
    assert codes[0] == 400 and codes[-1] == 429
    assert _login(app, password="s3cret")[1].status_code == 200


def test_non_ascii_passwords_work(base_config):
    app = _make_app({**base_config, "ui_password": "corrida-às-7"})
    assert _login(app, password="corrida-às-7")[1].status_code == 200
    assert _login(app, password="corrida-ás-7")[1].status_code == 401


def test_a_password_change_ends_old_admin_sessions_even_if_the_guest_shares_it(base_config):
    app = _make_app({**base_config, "ui_password": "samepass1", "run_password": "samepass1"})
    keep, _ = _login(app, password="samepass1")
    other, _ = _login(app, password="samepass1")
    r = keep.post("/api/settings/password", headers=_csrf(keep), json={
        "current_password": "samepass1", "new_password": "brandnew99", "confirm_password": "brandnew99"})
    assert r.status_code == 200
    assert keep.get("/api/settings").status_code == 200
    assert other.get("/api/settings").status_code == 401


def test_the_cookie_stamp_of_a_plaintext_password_is_keyed():
    from bpm_tagger.web.auth import password_stamp
    assert password_stamp("", "pw", "a") != password_stamp("", "pw", "b")
    hashed = generate_password_hash("pw")
    assert password_stamp(hashed, "", "a") == password_stamp(hashed, "", "b")


@pytest.mark.parametrize("path,body,status", [
    ("/api/settings/ntfy", {"ntfy_batch_size": "abc", "ntfy_min_interval": None}, 200),
    ("/api/settings/ntfy", ["not", "an", "object"], 200),
    ("/api/settings/scan", {"bpm_min": 200, "bpm_max": 60}, 400),
])
def test_bad_settings_input_is_not_a_server_error(app, path, body, status):
    c, _ = _login(app, password="s3cret")
    assert c.post(path, json=body, headers=_csrf(c)).status_code == status


def test_a_lockout_says_how_long_it_lasts(app):
    for _ in range(20):
        r = _login(app, password="wrong")[1]
        if r.status_code == 429:
            break
    wait = r.get_json()["retry_after"]
    assert r.status_code == 429
    assert wait > 0
    assert r.headers["Retry-After"] == str(wait)


def test_admin_is_a_name_for_the_admin_until_someone_else_has_it(app):
    st = app.extensions["state"]
    assert _login(app, username="Admin", password="s3cret")[1].get_json()["role"] == "admin"
    st.db.add_player("admin", generate_password_hash("theirs-now"))
    assert _login(app, username="admin", password="s3cret")[1].status_code == 401
    assert _login(app, username="admin", password="theirs-now")[1].get_json()["role"] == "player"
    # Leaving it blank is always the admin.
    assert _login(app, password="s3cret")[1].get_json()["role"] == "admin"


def test_admin_stops_being_a_name_once_another_is_set(app):
    app.extensions["state"].config["ui_username"] = "runner"
    app.config["UI_USERNAME"] = "runner"
    assert _login(app, username="admin", password="s3cret")[1].status_code == 401
    assert _login(app, username="runner", password="s3cret")[1].status_code == 200
