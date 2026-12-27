"""How long a sign-in lasts, and that signing out really ends it."""

import time

import pytest
from werkzeug.security import generate_password_hash

from tests.conftest import _make_app

DAY = 86400


def _sign_in(app, **body):
    c = app.test_client()
    assert c.post("/api/login", json=body).status_code == 200
    return c


def _cookie(c):
    return c.get_cookie("session").value


def _me(c):
    return c.get("/api/me").get_json()["authenticated"]


def _csrf(c):
    return {"X-CSRF-Token": c.get("/api/me").get_json()["csrf_token"]}


@pytest.fixture
def later(monkeypatch):
    """Move the clock the session cookie is signed and checked with."""
    import itsdangerous.timed as timed
    offset = {"s": 0}
    real = time.time

    class _Clock:
        time = staticmethod(lambda: real() + offset["s"])
    monkeypatch.setattr(timed, "time", _Clock)
    return lambda seconds: offset.__setitem__("s", seconds)


@pytest.fixture
def sam(app):
    app.extensions["state"].db.add_player("sam", generate_password_hash("runs-far"))
    return {"username": "sam", "password": "runs-far"}


def test_a_cookie_sent_back_after_signing_out_is_worthless(app):
    """A response still under way when Sign out is pressed re-sends the old
    cookie, which used to sign the browser straight back in."""
    c = _sign_in(app, password="s3cret")
    old = _cookie(c)
    assert c.post("/api/logout", headers=_csrf(c)).status_code == 200
    c.set_cookie("session", old)
    assert _me(c) is False
    c.set_cookie("session", old)
    assert c.get("/api/tracks").status_code == 401


def test_signing_out_holds_after_a_restart(base_config):
    app = _make_app(base_config)
    c = _sign_in(app, password="s3cret")
    old = _cookie(c)
    c.post("/api/logout", headers=_csrf(c))
    again = _make_app(base_config).test_client()
    again.set_cookie("session", old)
    assert _me(again) is False


def test_signing_out_leaves_other_devices_alone(app):
    one, two = _sign_in(app, password="s3cret"), _sign_in(app, password="s3cret")
    one.post("/api/logout", headers=_csrf(one))
    assert _me(two) is True
    assert _me(_sign_in(app, password="s3cret")) is True


def test_a_player_stays_signed_in_for_the_player_session_length(app, sam, later):
    c = _sign_in(app, **sam)
    later(5 * DAY)
    assert _me(c) is True


def test_a_player_session_does_end(app, sam, later):
    c = _sign_in(app, **sam)
    later(31 * DAY)
    assert _me(c) is False


def test_an_admin_session_keeps_its_own_shorter_length(app, later):
    c = _sign_in(app, password="s3cret")
    later(2 * DAY)
    assert _me(c) is False
