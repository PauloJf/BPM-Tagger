"""OpenSubsonic extension bpmTaggerRun (web/subsonic/run.py): Run mode over /rest,
on the same engine as the web Run page (web/api/run.py build_queue)."""

import os

import pytest

from test_subsonic import _app, _flac, _insert, _json, _login
from test_subsonic_phase2 import _playlist


@pytest.fixture
def run(base_config):
    def make(**over):
        app = _app(base_config, run_presets=[{"name": "Tempo", "bpm": 170}],
                   run_stretch_limit_pct=5, run_octave_fold=True, **over)
        admin = app.test_client()
        csrf = _login(admin)
        music, db_path = base_config["music_dir"], base_config["db_path"]
        paths, tids = {}, {}
        for name, bpm, lufs in (("fast", 171.0, -9.0), ("half", 86.0, None),
                                ("slow", 120.0, None), ("edge", 175.0, None)):
            path = os.path.join(music, "A", "B", f"{name}.flac")
            _flac(path)
            paths[name] = path
            tids[name] = _insert(db_path, path, title=name, artist="A", album="B",
                                 album_artist="A", bpm=bpm, duration_ms=200000,
                                 loudness_lufs=lufs)
        mine = _playlist(db_path, "Mine", [paths["fast"], paths["slow"]])
        st = app.extensions["state"]
        player_id = st.db.add_player("jogger", "x", playlist_ids=[mine])
        keys = {o: admin.post(f"/api/subsonic/accounts/{o}/api-key", headers=csrf)
                .get_json()["api_key"] for o in ("admin", f"player:{player_id}")}
        client = app.test_client()

        def call(method, as_="admin", params=()):
            owner = "admin" if as_ == "admin" else f"player:{player_id}"
            qs = [("apiKey", keys[owner]), ("f", "json"), *(
                params.items() if isinstance(params, dict) else params)]
            return _json(client.get(f"/rest/{method}", query_string=qs))

        return {"app": app, "st": st, "call": call, "ids": tids, "paths": paths,
                "mine": mine, "player": f"player:{player_id}", "db_path": db_path, "admin": admin, "csrf": csrf}
    return make


def _ids(entries):
    return {e["id"] for e in entries}


# ── Advertising and the toggle ────────────────────────────────────────────────

def test_extension_is_advertised(run):
    e = run()
    exts = {x["name"]: x["versions"] for x in e["call"]("getOpenSubsonicExtensions")["openSubsonicExtensions"]}
    assert exts["bpmTaggerRun"] == [1]


def test_off_hides_the_extension_and_its_methods(run):
    e = run(subsonic_run_api=False)
    names = {x["name"] for x in e["call"]("getOpenSubsonicExtensions")["openSubsonicExtensions"]}
    assert "bpmTaggerRun" not in names
    body = e["call"]("getRunQueue", params={"targetBpm": 170})
    assert body["status"] == "failed" and body["error"]["code"] == 0


def test_admin_toggle_is_saved_and_reported(run):
    e = run()
    r = e["admin"].post("/api/subsonic/settings", json={"subsonic_run_api": False}, headers=e["csrf"])
    assert r.get_json()["run_api"] is False
    assert e["st"].config["subsonic_run_api"] is False


# ── Settings ──────────────────────────────────────────────────────────────────

def test_get_run_settings(run):
    s = run()["call"]("getRunSettings")["runSettings"]
    assert s["preset"][0] == {"index": 0, "name": "Tempo", "bpm": 170}
    assert len(s["preset"]) == 1          # as configured; at most 4
    assert s["stretchLimitPct"] == 5 and s["octaveFold"] is True
    assert (s["minBpm"], s["maxBpm"]) == (30, 300)


def test_player_settings_are_its_own(run):
    e = run()
    s = e["call"]("updateRunSettings", as_="player", params=[
        ("presetName", "Easy"), ("presetBpm", "150"), ("stretchLimitPct", "12"),
        ("octaveFold", "false")])["runSettings"]
    assert s["preset"][0] == {"index": 0, "name": "Easy", "bpm": 150}
    assert s["stretchLimitPct"] == 12 and s["octaveFold"] is False
    # The admin's (install-wide) settings are untouched.
    a = e["call"]("getRunSettings")["runSettings"]
    assert a["preset"][0]["name"] == "Tempo" and a["stretchLimitPct"] == 5


def test_admin_settings_are_the_install_wide_ones(run):
    e = run()
    e["call"]("updateRunSettings", params={"stretchLimitPct": "20"})
    assert e["st"].config["run_stretch_limit_pct"] == 20
    assert e["call"]("getRunSettings", as_="player")["runSettings"]["stretchLimitPct"] == 20


def test_unpaired_presets_are_rejected(run):
    body = run()["call"]("updateRunSettings", params=[("presetName", "A")])
    assert body["status"] == "failed" and body["error"]["code"] == 0


# ── Queue ─────────────────────────────────────────────────────────────────────

def test_queue_matches_the_cadence(run):
    e = run()
    q = e["call"]("getRunQueue", params={"targetBpm": 170, "count": 10})["runQueue"]
    ids = e["ids"]
    # 171 and 86 (×2 = 172) are within 5 %; 120 and 175 (2.9 %) … 175 is too.
    assert _ids(q["entry"]) == {f"tr-{ids['fast']}", f"tr-{ids['half']}", f"tr-{ids['edge']}"}
    half = next(x for x in q["entry"] if x["id"] == f"tr-{ids['half']}")
    assert half["runBpm"] == 172.0 and half["rate"] == round(170 / 172, 4)
    assert half["fromPlaylist"] is False and half["bpm"] == 86
    assert q["targetBpm"] == 170 and q["stretchLimitPct"] == 5 and q["octaveFold"] is True


def test_max_stretch_only_tightens(run):
    e = run()
    q = e["call"]("getRunQueue", params={"targetBpm": 170, "maxStretchPct": 1.5})["runQueue"]
    assert _ids(q["entry"]) == {f"tr-{e['ids']['fast']}", f"tr-{e['ids']['half']}"}
    q = e["call"]("getRunQueue", params={"targetBpm": 170, "maxStretchPct": 50})["runQueue"]
    assert q["stretchLimitPct"] == 5


def test_exclude_then_recycle(run):
    e = run()
    ids = e["ids"]
    every = [("excludeId", f"tr-{ids[k]}") for k in ("fast", "half", "edge")]
    q = e["call"]("getRunQueue", params=[("targetBpm", 170), *every[:2]])["runQueue"]
    assert _ids(q["entry"]) == {f"tr-{ids['edge']}"} and q["recycled"] is False
    q = e["call"]("getRunQueue", params=[("targetBpm", 170), *every])["runQueue"]
    assert len(q["entry"]) == 3 and q["recycled"] is True


def test_playlist_first_then_topped_up(run):
    e = run()
    q = e["call"]("getRunQueue", params={"targetBpm": 170, "count": 3,
                                         "playlistId": f"pl-{e['mine']}"})["runQueue"]
    fast = f"tr-{e['ids']['fast']}"
    assert q["playlistId"] == f"pl-{e['mine']}" and q["toppedUp"] is True
    assert {x["id"] for x in q["entry"] if x["fromPlaylist"]} == {fast}
    assert len(q["entry"]) == 3


def test_dislike_excludes_from_the_queue_for_that_account_only(run):
    e = run()
    fast = f"tr-{e['ids']['fast']}"
    assert e["call"]("setDislike", params={"id": fast, "disliked": "true"})["status"] == "ok"
    assert fast not in _ids(e["call"]("getRunQueue", params={"targetBpm": 170})["runQueue"]["entry"])
    song = e["call"]("getSong", params={"id": fast})["song"]
    assert song["disliked"] is True
    # The player's own view is unaffected.
    assert "disliked" not in e["call"]("getSong", as_="player", params={"id": fast})["song"]
    e["call"]("setDislike", params={"id": fast, "disliked": "false"})
    assert "disliked" not in e["call"]("getSong", params={"id": fast})["song"]


def test_set_dislike_needs_its_params(run):
    e = run()
    assert e["call"]("setDislike", params={"disliked": "true"})["error"]["code"] == 10
    assert e["call"]("setDislike", params={"id": f"tr-{e['ids']['fast']}"})["error"]["code"] == 10
    assert e["call"]("setDislike", params={"id": "tr-99999", "disliked": "true"})["error"]["code"] == 70


def test_player_is_scoped_to_its_playlists(run):
    e = run()
    q = e["call"]("getRunQueue", as_="player", params={"targetBpm": 170})["runQueue"]
    assert _ids(q["entry"]) == {f"tr-{e['ids']['fast']}"}


def test_player_cannot_run_a_playlist_it_cannot_see(run):
    e = run()
    other = _playlist(e["db_path"], "Other", [e["paths"]["edge"]])
    body = e["call"]("getRunQueue", as_="player", params={"targetBpm": 170, "playlistId": f"pl-{other}"})
    assert body["error"]["code"] == 70


def test_queue_validates_target(run):
    e = run()
    assert e["call"]("getRunQueue")["error"]["code"] == 10
    assert e["call"]("getRunQueue", params={"targetBpm": 20})["error"]["code"] == 0
    assert e["call"]("getRunQueue", params={"targetBpm": "fast"})["error"]["code"] == 0


# ── Runnable songs and readiness ─────────────────────────────────────────────

def test_runnable_songs_closest_first_and_paged(run):
    e = run()
    body = e["call"]("getRunnableSongs", params={"targetBpm": 170, "size": 2})["runnableSongs"]
    assert body["totalCount"] == 3
    assert [x["id"] for x in body["entry"]] == [f"tr-{e['ids']['fast']}", f"tr-{e['ids']['half']}"]
    rest = e["call"]("getRunnableSongs", params={"targetBpm": 170, "size": 2, "offset": 2})
    assert [x["id"] for x in rest["runnableSongs"]["entry"]] == [f"tr-{e['ids']['edge']}"]


def test_readiness_counts_presets_and_playlists(run):
    e = run()
    r = e["call"]("getRunReadiness", params={"targetBpm": 120})["runReadiness"]
    lib = {c["bpm"]: c["count"] for c in r["library"]["counts"]}
    assert lib[170] == 3 and lib[120] == 1
    mine = next(p for p in r["playlist"] if p["id"] == f"pl-{e['mine']}")
    assert {c["bpm"]: c["count"] for c in mine["counts"]}[170] == 1


# ── Reporting and history ────────────────────────────────────────────────────

def test_report_run_opens_and_closes_a_journal_run(run):
    e = run()
    rep = e["call"]("reportRun", params=[
        ("wallMs", 20000), ("shiftedMs", 15000), ("nativeMs", 5000),
        ("cadenceWeighted", 170 * 20000), ("tracksPlayed", 1),
        ("cadenceBin", 170), ("cadenceBinMs", 20000),
        ("source", f"pl-{e['mine']}"), ("targetBpm", 170)])["runReport"]
    run_id = rep["runId"]
    row = e["st"].db.get_run(run_id)
    assert row["owner"] == "admin" and row["source"] == f"playlist:{e['mine']}"
    assert row["target_bpm"] == 170

    # A scrobble during the run is attributed to it.
    e["call"]("scrobble", params={"id": f"tr-{e['ids']['fast']}", "runSource": f"pl-{e['mine']}",
                                  "runTargetBpm": 170})
    hist = e["call"]("getRunHistory", params={"id": run_id})["runHistory"]["run"][0]
    assert [x["id"] for x in hist["entry"]] == [f"tr-{e['ids']['fast']}"]
    assert hist["source"] == f"pl-{e['mine']}" and hist["sourceName"] == "Mine"
    assert hist["avgCadence"] == 170.0 and hist["open"] is True

    assert e["call"]("reportRun", params={"end": "true"})["runReport"] == {}
    assert e["st"].db.get_run(run_id)["ended_at"] is not None


def test_history_is_the_callers_own(run):
    e = run()
    run_id = e["call"]("reportRun", params={"wallMs": 1000, "source": "library",
                                            "targetBpm": 160})["runReport"]["runId"]
    assert [r["id"] for r in e["call"]("getRunHistory")["runHistory"]["run"]] == [run_id]
    assert e["call"]("getRunHistory", as_="player").get("runHistory", {}).get("run", []) == []
    assert e["call"]("getRunHistory", as_="player", params={"id": run_id})["error"]["code"] == 70


def test_report_run_rejects_unpaired_bins(run):
    body = run()["call"]("reportRun", params=[("cadenceBin", 170)])
    assert body["error"]["code"] == 0


def test_plain_scrobble_opens_no_run(run):
    e = run()
    e["call"]("scrobble", params={"id": f"tr-{e['ids']['fast']}"})
    assert e["st"].db.list_runs(owner="admin") == []


# ── Song fields ───────────────────────────────────────────────────────────────

def test_song_carries_replay_gain_when_measured(run):
    e = run()
    assert e["call"]("getSong", params={"id": f"tr-{e['ids']['fast']}"})["song"]["replayGain"] == {
        "trackGain": -9.0}
    assert "replayGain" not in e["call"]("getSong", params={"id": f"tr-{e['ids']['slow']}"})["song"]


def test_admins_dislike_does_not_hide_a_song_from_another_accounts_queue(run):
    e = run()
    fast = f"tr-{e['ids']['fast']}"
    e["call"]("setDislike", params={"id": fast, "disliked": "true"})
    q = e["call"]("getRunQueue", as_="player", params={"targetBpm": 170})["runQueue"]
    assert fast in _ids(q["entry"])
