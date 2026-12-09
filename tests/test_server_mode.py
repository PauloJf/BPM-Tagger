"""Companion vs standalone server mode (docs/plans/users-and-libraries.md, step 1).

``auto`` resolves to companion when Navidrome credentials are set and to
standalone otherwise. Standalone ignores stored credentials: no rescans, no
syncs, no scrobble forwarding, no Navidrome playlist source.
"""

import pytest

try:  # needs rapidfuzz; the core-only CI job runs only the core test here
    import bpm_tagger.integrations.navidrome as nav
except ImportError:
    nav = None
from bpm_tagger import hooks
from bpm_tagger.config import effective_server_mode, navidrome_active

CREDS = {
    "navidrome_url": "http://navidrome:4533",
    "navidrome_user": "admin",
    "navidrome_pass": "pw",
}


# ── Pure resolution (core) ──────────────────────────────────────────────────

@pytest.mark.core
@pytest.mark.parametrize("cfg, mode, active", [
    ({}, "standalone", False),
    ({**CREDS}, "companion", True),
    ({**CREDS, "server_mode": "auto"}, "companion", True),
    ({**CREDS, "server_mode": "standalone"}, "standalone", False),
    ({"server_mode": "companion"}, "companion", False),     # chosen, not yet configured
    ({**CREDS, "server_mode": "COMPANION "}, "companion", True),
    ({**CREDS, "server_mode": "bogus"}, "companion", True),  # unknown → auto
    ({**CREDS, "navidrome_pass": "  "}, "standalone", False),
])
def test_effective_mode(cfg, mode, active):
    assert effective_server_mode(cfg) == mode
    assert navidrome_active(cfg) is active


# ── Gating ──────────────────────────────────────────────────────────────────

@pytest.fixture
def requests_seen(monkeypatch):
    seen = []

    class _Resp:
        status_code = 200

        @staticmethod
        def json():
            return {"subsonic-response": {"status": "ok"}}

    def fake_get(url, params=None, timeout=None):
        seen.append(url)
        return _Resp()

    monkeypatch.setattr(nav.requests, "get", fake_get)
    return seen


def test_standalone_never_rescans(requests_seen):
    hooks.library_changed({**CREDS, "server_mode": "standalone"})
    nav._trigger_navidrome_rescan({**CREDS, "server_mode": "standalone"})
    assert requests_seen == []


def test_companion_rescans(requests_seen):
    hooks.library_changed({**CREDS})
    assert len(requests_seen) == 1 and requests_seen[0].endswith("/rest/startScan")


@pytest.mark.parametrize("module, func", [
    ("bpm_tagger.integrations.play_sync", "pull_play_counts"),
    ("bpm_tagger.integrations.star_sync", "sync_stars"),
    ("bpm_tagger.integrations.rating_sync", "sync_ratings"),
])
def test_manual_syncs_refuse_in_standalone(module, func, requests_seen):
    import importlib
    fn = getattr(importlib.import_module(module), func)
    result = fn(db=None, config={**CREDS, "server_mode": "standalone"})
    assert result["ok"] is False and "Standalone" in result["error"]
    assert requests_seen == []


def test_navidrome_playlist_source_off_in_standalone():
    from bpm_tagger.integrations.navidrome_playlists import navidrome_configured
    assert navidrome_configured({**CREDS})
    assert not navidrome_configured({**CREDS, "server_mode": "standalone"})


def test_scrobble_not_forwarded_in_standalone(requests_seen):
    from types import SimpleNamespace

    from bpm_tagger.web.api.media import forward_scrobble
    st = SimpleNamespace(config={**CREDS, "navidrome_scrobble": True, "server_mode": "standalone"})
    assert forward_scrobble(st, {"file_path": "/music/a.mp3"}) == (False, None)
    assert requests_seen == []


# ── Settings API ────────────────────────────────────────────────────────────

def _login(client, **body):
    r = client.post("/api/login", json=body or {"password": "s3cret"})
    assert r.status_code == 200, r.get_json()
    return {"X-CSRF-Token": client.get("/api/me").get_json()["csrf_token"]}


def test_settings_get_reports_effective_mode(client):
    _login(client)
    s = client.get("/api/settings").get_json()["settings"]
    assert s["server_mode"] == "auto"
    assert s["server_mode_effective"] == "standalone"
    assert s["navidrome_credentials_set"] is False


def test_settings_post_saves_mode(client, app):
    csrf = _login(client)
    app.extensions["state"].config.update(CREDS)
    r = client.post("/api/settings/server-mode", json={"server_mode": "standalone"}, headers=csrf)
    assert r.status_code == 200
    assert r.get_json()["server_mode_effective"] == "standalone"
    s = client.get("/api/settings").get_json()["settings"]
    assert s["server_mode"] == "standalone" and s["navidrome_credentials_set"] is True

    r = client.post("/api/settings/server-mode", json={"server_mode": "auto"}, headers=csrf)
    assert r.get_json()["server_mode_effective"] == "companion"


def test_settings_post_rejects_bad_mode_and_needs_csrf(client):
    csrf = _login(client)
    assert client.post("/api/settings/server-mode", json={"server_mode": "x"},
                       headers=csrf).status_code == 400
    assert client.post("/api/settings/server-mode",
                       json={"server_mode": "standalone"}).status_code == 403
