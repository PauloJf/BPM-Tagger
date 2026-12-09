"""Step 11 of docs/plans/users-and-libraries.md (D8): per-account preferences
over the install-wide defaults, the per-account Can request music flag, the
theme following the account, and the classification of every config key."""

import pytest
from conftest import _make_app

from bpm_tagger.config import build_config
from bpm_tagger.web import prefs as pf


@pytest.fixture
def app(base_config):
    base_config.update(run_presets=[{"name": "Easy", "bpm": 155}], run_stretch_limit_pct=15.0,
                       run_octave_fold=True, normalize_playback=True, loudness_target_lufs=-14.0,
                       music_grabber_url="http://mg:8099", music_grabber_api_key="k")
    return _make_app(base_config)


def _login(app, **body):
    c = app.test_client()
    assert c.post("/api/login", json=body).status_code == 200
    return c, {"X-CSRF-Token": c.get("/api/me").get_json()["csrf_token"]}


def _accounts(app):
    admin, acsrf = _login(app, password="s3cret")
    for name, role in (("ana", "member"), ("kid", "player")):
        admin.post("/api/players", json={"username": name, "password": "longpass1", "role": role,
                                         "full_access": True}, headers=acsrf)
    ana, ncsrf = _login(app, username="ana", password="longpass1")
    kid, kcsrf = _login(app, username="kid", password="longpass1")
    db = app.extensions["state"].db
    return (admin, acsrf), (ana, ncsrf), (kid, kcsrf), \
        f"player:{db.get_player_by_username('ana')['id']}", f"player:{db.get_player_by_username('kid')['id']}"


def test_every_config_key_is_classified():
    known = set(pf.ACCOUNT_KEYS) | set(pf.PERMISSION_KEYS) | set(pf.DEVICE_KEYS) | pf.INSTALL_WIDE
    missing = sorted(set(build_config()) - known)
    assert missing == [], f"classify these in bpm_tagger/web/prefs.py: {missing}"
    overlap = (set(pf.ACCOUNT_KEYS) | set(pf.DEVICE_KEYS)) & pf.INSTALL_WIDE
    assert not overlap


def test_a_member_sets_their_own_and_inherits_the_rest(app):
    (admin, acsrf), (ana, ncsrf), _kid, ana_owner, _ = _accounts(app)
    r = ana.post("/api/account/prefs", headers=ncsrf, json={"values": {
        "run_presets": [{"name": "Jog", "bpm": 170}], "run_stretch_limit_pct": 99,
        "normalize_playback": False}})
    body = r.get_json()
    assert r.status_code == 200 and body["values"]["run_stretch_limit_pct"] == 50
    assert body["effective"]["run_presets"][0] == {"name": "Jog", "bpm": 170}
    assert body["effective"]["run_octave_fold"] is True               # inherited
    s = ana.get("/api/settings").get_json()["settings"]
    assert s["run_presets"][0]["bpm"] == 170 and s["run_stretch_limit_pct"] == 50
    assert ana.get("/api/me").get_json()["normalize_playback"] is False
    # The admin's view and the install-wide value are untouched.
    assert admin.get("/api/settings").get_json()["settings"]["run_stretch_limit_pct"] == 15.0
    assert app.extensions["state"].config["run_presets"][0]["bpm"] == 155
    # null goes back to the default.
    ana.post("/api/account/prefs", headers=ncsrf, json={"values": {"run_stretch_limit_pct": None}})
    assert ana.get("/api/settings").get_json()["settings"]["run_stretch_limit_pct"] == 15.0
    # Bad values and unknown keys are refused.
    assert ana.post("/api/account/prefs", headers=ncsrf, json={"values": {"theme": "pink"}}).status_code == 400
    assert ana.post("/api/account/prefs", headers=ncsrf, json={"values": {"ui_port": 1}}).status_code == 400
    # The Run readiness counts use her presets.
    assert "170" in ana.get("/api/run/readiness").get_json()["library"]


def test_players_preferences_are_set_by_the_admin(app):
    (admin, acsrf), (ana, ncsrf), (kid, kcsrf), ana_owner, kid_owner = _accounts(app)
    assert kid.post("/api/account/prefs", headers=kcsrf, json={"values": {"run_octave_fold": False}}).status_code == 403
    r = admin.post("/api/account/prefs", headers=acsrf, json={"owner": kid_owner, "values": {"run_octave_fold": False}})
    assert r.status_code == 200
    assert kid.get("/api/settings").get_json()["settings"]["run_octave_fold"] is False
    # A member can't touch someone else's.
    assert ana.post("/api/account/prefs", headers=ncsrf,
                    json={"owner": kid_owner, "values": {"run_octave_fold": True}}).status_code == 403
    # The admin's own preferences are the Settings page (only a theme is kept).
    assert admin.post("/api/account/prefs", headers=acsrf,
                      json={"values": {"run_octave_fold": False}}).status_code == 400
    # Deleting the account drops its preferences.
    pid = int(kid_owner.split(":")[1])
    admin.delete(f"/api/players/{pid}", headers=acsrf)
    assert app.extensions["state"].db.account_settings(kid_owner) == {}


def test_can_request_music_is_per_account_and_admin_only(app):
    (admin, acsrf), (ana, ncsrf), _kid, ana_owner, _ = _accounts(app)
    assert ana.get("/api/grabber/status").get_json()["can_request"] is True        # the default
    r = ana.post("/api/account/prefs", headers=ncsrf, json={"values": {"can_request": False}})
    assert r.status_code == 403
    admin.post("/api/account/prefs", headers=acsrf, json={"owner": ana_owner, "values": {"can_request": False}})
    assert ana.get("/api/grabber/status").get_json()["can_request"] is False
    assert ana.post("/api/grabber/request", json={"dz_id": "1"}, headers=ncsrf).status_code == 403
    # Her own flag wins over the default either way.
    app.extensions["state"].config["music_grabber_members_request"] = False
    admin.post("/api/account/prefs", headers=acsrf, json={"owner": ana_owner, "values": {"can_request": True}})
    assert ana.get("/api/grabber/status").get_json()["can_request"] is True


def test_theme_follows_the_account(app):
    (admin, acsrf), (ana, ncsrf), (kid, kcsrf), *_ = _accounts(app)
    assert ana.get("/api/me").get_json()["theme"] is None
    for c, h in ((ana, ncsrf), (kid, kcsrf), (admin, acsrf)):
        assert c.post("/api/account/theme", headers=h, json={"theme": "light"}).get_json()["persisted"] is True
        assert c.get("/api/me").get_json()["theme"] == "light"
    assert ana.post("/api/account/theme", headers=ncsrf, json={"theme": "x"}).status_code == 400


def test_the_subsonic_run_playlists_and_weights_read_the_callers_prefs(app):
    _a, (ana, ncsrf), _k, ana_owner, _ = _accounts(app)
    ana.post("/api/account/prefs", headers=ncsrf, json={"values": {"run_presets": [{"name": "Jog", "bpm": 170}]}})
    st = app.extensions["state"]

    class Who:
        owner = ana_owner
    from bpm_tagger.web.subsonic.handlers import _run_presets
    st.config["subsonic_run_playlists"] = True
    assert _run_presets(st, Who())[0] == {"name": "Jog", "bpm": 170}
    assert _run_presets(st)[0]["bpm"] == 155
