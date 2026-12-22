"""Bulk jobs (missing lyrics / ISRCs / loudness / waveforms): what is remembered between runs, outages vs
misses, the schedules, and the API-key endpoints."""

import time
from datetime import datetime, timedelta, timezone

import pytest
from zoneinfo import ZoneInfo

from bpm_tagger.db import BPMDatabase
from bpm_tagger.integrations import bulk_fill, isrc, job_schedule, lrclib, metadata, musicbrainz
from tests.conftest import _make_app

CAND = {"source": "deezer", "isrc": "USAAA0000001", "title": "T", "artist": "A", "duration_ms": 200_000, "url": ""}
OTHER = {**CAND, "isrc": "USAAA0000002"}


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(bulk_fill, "LYRICS_PAUSE_S", 0)
    monkeypatch.setattr(bulk_fill, "ISRC_PAUSE_S", 0)
    monkeypatch.setattr(bulk_fill, "read_lyrics", lambda p: None)
    monkeypatch.setattr(bulk_fill, "write_track_tags", lambda *a, **k: None)
    monkeypatch.setattr(bulk_fill, "get_file_hash", lambda p: "h")


@pytest.fixture
def db(tmp_path):
    return BPMDatabase(str(tmp_path / "bpm.db"))


def _add(db, name, title="T", artist="A", duration_ms=200_000):
    path = f"/music/{name}"
    db.upsert_track(path, "h", 120.0, None, None, 120.0, 0.9, "librosa", "done")
    db.update_track_tags(path, {"title": title, "artist": artist, "duration_ms": duration_ms}, "h")
    return path


def _run(job, db, config=None, **kw):
    assert job.start(db, config if config is not None else {}, **kw)
    _wait(job)
    return job.snapshot()


def _wait(job):
    deadline = time.time() + 10
    while job.running and time.time() < deadline:
        time.sleep(0.01)
    assert not job.running


def _answers(monkeypatch, fn):
    """Replace the ISRC sources; ``fn(title)`` -> (candidates, failed sources)."""
    asked = []

    def gather(artist, title, errors=None):
        asked.append(title)
        cands, failed = fn(title)
        errors.extend(failed)
        return cands
    monkeypatch.setattr(isrc, "gather_candidates", gather)
    return asked


# ── ISRC misses are remembered ───────────────────────────────────────────────

def test_isrc_fill_remembers_what_it_could_not_settle(db, monkeypatch):
    sure, unclear, missing = (_add(db, n, title=n) for n in ("sure", "unclear", "missing"))
    by_title = {"sure": [CAND], "unclear": [CAND, OTHER], "missing": []}
    asked = _answers(monkeypatch, lambda t: (by_title[t], []))

    s = _run(bulk_fill.ISRCS, db)
    assert (s["total"], s["filled"], s["ambiguous"], s["not_found"], s["failed"]) == (3, 1, 1, 1, 0)
    assert db.get_track(sure)["isrc"] == "USAAA0000001"
    assert db.isrc_lookup_counts() == {"ambiguous": 1, "not_found": 1}
    review = db.get_ambiguous_isrcs()
    assert [r["file_path"] for r in review] == [unclear]
    assert [c["isrc"] for c in review[0]["candidates"]] == ["USAAA0000001", "USAAA0000002"]

    # The next run leaves them alone, so it reaches tracks nobody looked at yet.
    asked.clear()
    assert _run(bulk_fill.ISRCS, db)["total"] == 0 and asked == []
    # Asked to, it looks again; new tracks come before earlier misses.
    _add(db, "new", title="new")
    by_title["new"] = []
    assert [t["title"] for t in db.get_tracks_missing_isrc(retry_not_found=True)][0] == "new"
    assert _run(bulk_fill.ISRCS, db, retry_not_found=True)["total"] == 3
    assert db.get_track(missing)["isrc"] is None


def test_isrc_fill_reaches_past_2000_unresolved_tracks(db):
    """The old job always took the newest 2000, so older tracks were never tried."""
    with db._connect() as conn:
        conn.executemany(
            "INSERT INTO tracks (file_path, status, title, artist, analyzed_at) VALUES (?, 'done', ?, 'A', ?)",
            [(f"/music/{i}", f"t{i}", f"2026-01-01T00:00:{i:05d}") for i in range(2100)])
        conn.execute("INSERT INTO isrc_lookups (track_id, status, checked_at, artist, title) "
                     "SELECT id, 'not_found', '2026-01-02', artist, title FROM tracks "
                     "ORDER BY analyzed_at DESC LIMIT 2000")
        conn.commit()
    assert len(db.get_tracks_missing_isrc()) == 100


def test_editing_the_tags_makes_it_a_new_lookup(db):
    path = _add(db, "a", title="Tpyo")
    db.note_isrc_lookup(path, [CAND, OTHER])
    assert db.get_tracks_missing_isrc() == []
    db.update_track_metadata(path, path, {"title": "Typo", "artist": "A"}, "h")
    assert [t["title"] for t in db.get_tracks_missing_isrc()] == ["Typo"]
    assert db.get_ambiguous_isrcs() == []         # candidates for the old title are stale


def test_choosing_an_isrc_takes_the_track_off_the_review_list(db):
    path = _add(db, "a")
    db.note_isrc_lookup(path, [CAND, OTHER])
    assert bulk_fill.write_isrc(db, {}, path, "USAAA0000002")
    assert db.get_ambiguous_isrcs() == [] and db.isrc_lookup_counts()["ambiguous"] == 0


def test_tracks_without_artist_or_title_are_not_looked_up(db):
    _add(db, "a", title=None)
    _add(db, "b", artist="")
    assert db.get_tracks_missing_isrc() == []


def test_old_misses_are_due_again_after_the_retry_days(db):
    path = _add(db, "a")
    db.note_isrc_lookup(path, [])
    db.set_lyrics_state(path, "not_found")
    assert bulk_fill.retry_cutoff({"fill_retry_days": 0}) is None
    cutoff = bulk_fill.retry_cutoff({"fill_retry_days": 30})
    assert db.get_tracks_missing_isrc(retry_before=cutoff) == []
    assert db.get_tracks_missing_lyrics(retry_before=cutoff) == []
    with db._connect() as conn:
        conn.execute("UPDATE isrc_lookups SET checked_at = '2020-01-01T00:00:00+00:00'")
        conn.execute("UPDATE tracks SET lyrics_checked_at = NULL")      # a miss from before v2.26
        conn.commit()
    assert len(db.get_tracks_missing_isrc(retry_before=cutoff)) == 1
    assert len(db.get_tracks_missing_lyrics(retry_before=cutoff)) == 1
    assert db.get_tracks_missing_lyrics() == []


# ── an outage is not a miss ──────────────────────────────────────────────────

def test_a_lyrics_outage_marks_nothing_and_stops_the_run(db, monkeypatch):
    for i in range(30):
        _add(db, str(i), title=f"t{i}")

    def down(*a, **k):
        raise lrclib.LookupFailed("timeout")
    monkeypatch.setattr(lrclib, "fetch_lyrics", down)
    s = _run(bulk_fill.LYRICS, db)
    assert s["done"] == s["failed"] == bulk_fill.MAX_FAILURES and s["not_found"] == 0
    assert db.get_job_state("lyrics-fill")["status"] == "stopped"
    assert len(db.get_tracks_missing_lyrics()) == 30


def test_lyrics_fill_counts_every_track(db, monkeypatch):
    """Tracks with lyrics already on disk used to be left out of ``done``."""
    _add(db, "has", title="has")
    _add(db, "none", title="none")
    monkeypatch.setattr(bulk_fill, "read_lyrics", lambda p: ("la la", "embedded") if p.endswith("has") else None)
    monkeypatch.setattr(lrclib, "fetch_lyrics", lambda *a, **k: None)
    s = _run(bulk_fill.LYRICS, db)
    assert (s["total"], s["done"], s["filled"], s["not_found"]) == (2, 2, 1, 1)


def test_one_isrc_source_down_records_no_miss_but_keeps_going(db, monkeypatch):
    for i in range(15):
        _add(db, str(i), title=f"t{i}")
    _answers(monkeypatch, lambda t: ([], ["musicbrainz"]))
    s = _run(bulk_fill.ISRCS, db)
    assert s["done"] == s["failed"] == 15
    assert db.isrc_lookup_counts() == {"ambiguous": 0, "not_found": 0}


def test_both_isrc_sources_down_stops_the_run(db, monkeypatch):
    for i in range(15):
        _add(db, str(i), title=f"t{i}")
    _answers(monkeypatch, lambda t: ([], ["deezer", "musicbrainz"]))
    assert _run(bulk_fill.ISRCS, db)["done"] == bulk_fill.MAX_FAILURES


class _Resp:
    def __init__(self, body, status=200):
        self._body, self.status_code = body, status

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_gather_candidates_reports_the_sources_that_failed(monkeypatch):
    monkeypatch.setattr(musicbrainz.musicbrainz_limiter, "acquire", lambda: None)
    # Deezer sends its quota error with a 200; MusicBrainz answers 503.
    monkeypatch.setattr(metadata.requests, "get", lambda url, **k: (
        _Resp({"error": {"message": "Quota limit exceeded"}}) if "deezer" in url else _Resp({}, 503)))
    errors = []
    assert isrc.gather_candidates("A", "T", errors) == []
    assert errors == ["deezer", "musicbrainz"]
    assert isrc.gather_candidates("A", "T") == []          # callers that don't ask still get a list
    # Both answered and know nothing: a real miss.
    monkeypatch.setattr(metadata.requests, "get", lambda url, **k: _Resp({"data": [], "recordings": []}))
    errors = []
    assert isrc.gather_candidates("A", "T", errors) == [] and errors == []


# ── schedules ────────────────────────────────────────────────────────────────

NOW = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)


def _last(status="done", started=1, finished=1):
    return {"status": status, "started_at": (NOW - timedelta(days=started)).isoformat(),
            "finished_at": finished is not None and (NOW - timedelta(days=finished)).isoformat() or None}


@pytest.mark.parametrize("schedule, last, due", [
    ("off", None, None),
    ("nonsense", None, None),
    ("weekly", None, NOW),                                       # never ran: now
    ("weekly", _last(), NOW + timedelta(days=6)),                # counted from the last run
    ("weekly", _last("cancelled"), NOW + timedelta(days=6)),     # cancelling doesn't restart it
    ("monthly", _last(), NOW + timedelta(days=29)),
    ("weekly", _last("running", finished=None), NOW),            # cut short by a restart
    ("weekly", _last("stopped", finished=0), NOW + timedelta(hours=6)),
])
def test_next_run(schedule, last, due):
    assert job_schedule.next_run({"isrc_fill_schedule": schedule}, "isrc-fill", last, NOW) == due


LISBON = ZoneInfo("Europe/Lisbon")     # UTC+0 in December, UTC+1 in summer


@pytest.mark.parametrize("text, normal", [
    ("off", None), ("", None), (None, None),
    ("weekly", "weekly"),
    ("daily 3:00", "daily 03:00"),
    ("WEEKLY Monday 03:00", "weekly mon 03:00"),
    ("monthly 28 23:59", "monthly 28 23:59"),
])
def test_parse_schedules(text, normal):
    parsed = job_schedule.parse(text)
    assert (str(parsed) if parsed else None) == normal


@pytest.mark.parametrize("text", ["hourly", "daily mon 03:00", "weekly 03:00", "monthly 03:00",
                                  "monthly 29 03:00", "daily 24:00", "daily 03:60", "0 3 * * 1"])
def test_parse_refuses(text):
    with pytest.raises(ValueError):
        job_schedule.parse(text)
    assert job_schedule.schedule_of({"isrc_fill_schedule": text}, "isrc-fill") == "off"


# NOW is Thursday 17 Dec 2026, 12:00 in Lisbon.
@pytest.mark.parametrize("schedule, last, due", [
    ("daily 03:00", None, datetime(2026, 12, 18, 3, tzinfo=LISBON)),                # never ran: next 03:00, not now
    ("daily 13:00", None, datetime(2026, 12, 17, 13, tzinfo=LISBON)),
    ("daily 03:00", _last(started=0.4, finished=0.4), datetime(2026, 12, 17, 3, tzinfo=LISBON)),  # a run that ended at 02:24 doesn't count for 03:00
    ("daily 03:00", _last(started=0.3, finished=0.3), datetime(2026, 12, 18, 3, tzinfo=LISBON)),  # one that ran over 03:00 does
    ("weekly mon 03:00", _last(started=3, finished=3), datetime(2026, 12, 21, 3, tzinfo=LISBON)),
    ("weekly thu 03:00", _last(started=7, finished=7), datetime(2026, 12, 17, 3, tzinfo=LISBON)),  # missed this morning: catch up
    ("weekly thu 03:00", _last(started=0.3, finished=0.25), datetime(2026, 12, 24, 3, tzinfo=LISBON)),
    ("monthly 1 03:00", _last(started=10, finished=10), datetime(2027, 1, 1, 3, tzinfo=LISBON)),
    ("monthly 20 03:00", _last(started=30, finished=30), datetime(2026, 11, 20, 3, tzinfo=LISBON)),  # overdue: due already
    ("daily 03:00", _last("running", finished=None), NOW),                         # cut short: carry on now
    ("daily 03:00", _last("stopped", started=0.4, finished=0.3), NOW - timedelta(days=0.3) + timedelta(hours=6)),
])
def test_next_run_at_a_time(schedule, last, due):
    assert job_schedule.next_run({"isrc_fill_schedule": schedule}, "isrc-fill", last, NOW, LISBON) == due


def test_timed_schedules_keep_the_wall_clock_across_dst():
    s = job_schedule.parse("weekly sun 03:00")
    before = datetime(2026, 3, 22, 4, tzinfo=LISBON)         # Lisbon moves to summer time on 29 March
    slot = job_schedule.next_slot(s, before, LISBON)
    assert slot.astimezone(LISBON) == datetime(2026, 3, 29, 3, tzinfo=LISBON)
    assert slot == datetime(2026, 3, 29, 2, tzinfo=timezone.utc)


def test_local_zone_reads_tz(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Lisbon")
    assert job_schedule.local_zone() == LISBON and job_schedule.zone_name() == "Europe/Lisbon"
    monkeypatch.setenv("TZ", "Not/AZone")
    assert job_schedule.local_zone() is not None


def test_tick_starts_what_is_due_once(db, monkeypatch):
    _add(db, "a")
    _answers(monkeypatch, lambda t: ([], []))
    sched = job_schedule.JobScheduler(db, {"isrc_fill_schedule": "weekly", "lyrics_fill_schedule": "off"})
    assert sched.tick() == ["isrc-fill"]
    _wait(bulk_fill.ISRCS)
    last = db.get_job_state("isrc-fill")
    assert (last["status"], last["started_by"], last["result"]["not_found"]) == ("done", "schedule", 1)
    assert sched.tick() == []          # a restart reads the same row: not due for a week


def test_scheduler_thread_only_exists_once_a_schedule_is_set(db, monkeypatch):
    monkeypatch.setattr(job_schedule, "_scheduler", None)
    job_schedule.ensure_started(db, {"isrc_fill_schedule": "off"})
    assert job_schedule._scheduler is None
    job_schedule.ensure_started(db, {"isrc_fill_schedule": "daily"})
    first = job_schedule._scheduler
    job_schedule.ensure_started(db, {"isrc_fill_schedule": "daily"})
    assert job_schedule._scheduler is first and first.is_alive()
    first.stop()


def test_scheduled_run_sends_a_summary_only_when_asked(db, monkeypatch):
    sent = []
    monkeypatch.setattr("bpm_tagger.notify.ntfy.NotificationManager.send_message",
                        lambda self, title, body: sent.append((title, body)))
    _answers(monkeypatch, lambda t: ([], []))
    cfg = {"ntfy_url": "http://ntfy", "ntfy_topic": "t", "fill_notify": True}
    job = bulk_fill.ISRCS
    result = {"total": 3, "done": 3, "filled": 1, "not_found": 1, "ambiguous": 1, "failed": 0}
    bulk_fill._notify({**cfg, "fill_notify": False}, job, "done", result)
    bulk_fill._notify(cfg, job, "done", {**result, "total": 0})      # nothing to do: quiet
    assert sent == []
    bulk_fill._notify(cfg, job, "done", result)
    assert sent == [("BPM Tagger: Fill missing ISRCs", "1 filled, 1 not found, 1 to review (3 of 3 checked)")]
    sent.clear()
    bulk_fill._notify(cfg, bulk_fill.LOUDNESS, "done", {"total": 4, "done": 4, "measured": 3, "tagged": 1, "failed": 0})
    assert sent == [("BPM Tagger: Measure missing loudness", "3 measured, 1 read from tags (4 of 4 checked)")]


# ── HTTP ─────────────────────────────────────────────────────────────────────

@pytest.fixture
def web(base_config, monkeypatch):
    monkeypatch.setattr(job_schedule, "ensure_started", lambda db, config: None)
    app = _make_app(base_config)
    st = app.extensions["state"]
    _, key = st.db.create_api_key("cron", ["jobs"])
    admin = app.test_client()
    admin.post("/api/login", json={"password": base_config["ui_password"]})
    csrf = {"X-CSRF-Token": admin.get("/api/me").get_json()["csrf_token"]}
    return app, st, {"Authorization": f"Bearer {key}"}, admin, csrf


def test_jobs_api_runs_a_job_with_a_key(web, monkeypatch):
    app, st, auth, _admin, _csrf = web
    _add(st.db, "a")
    _answers(monkeypatch, lambda t: ([], []))
    c = app.test_client()
    assert [j["name"] for j in c.get("/api/v1/jobs", headers=auth).get_json()["jobs"]] == [
        "lyrics-fill", "isrc-fill", "loudness-fill", "waveform-fill", "cover-fill"]
    r = c.post("/api/v1/jobs/isrc-fill", headers=auth)
    assert r.status_code == 202 and "Set-Cookie" not in r.headers
    _wait(bulk_fill.ISRCS)
    s = c.get("/api/v1/jobs/isrc-fill/status", headers=auth).get_json()
    assert s["running"] is False and s["last_run"]["started_by"] == "api"
    assert s["last_run"]["status"] == "done" and s["last_run"]["result"]["not_found"] == 1
    c.post("/api/v1/jobs/isrc-fill", headers=auth, json={"retry_not_found": True})
    _wait(bulk_fill.ISRCS)
    assert bulk_fill.ISRCS.snapshot()["total"] == 1


def test_jobs_api_refuses_a_second_start_and_can_cancel(web, monkeypatch):
    app, _st, auth, _admin, _csrf = web
    monkeypatch.setitem(bulk_fill.ISRCS._state, "running", True)
    c = app.test_client()
    assert c.post("/api/v1/jobs/isrc-fill", headers=auth).status_code == 409
    assert c.post("/api/v1/jobs/isrc-fill/cancel", headers=auth).status_code == 200
    assert bulk_fill.ISRCS.cancelled


def test_jobs_api_errors(web):
    app, st, auth, _admin, _csrf = web
    c = app.test_client()
    assert c.post("/api/v1/jobs/nope", headers=auth).status_code == 404
    assert c.post("/api/v1/jobs/isrc-fill", headers=auth, json=[1]).status_code == 400
    assert c.post("/api/v1/jobs/isrc-fill", headers=auth, json={"retry_not_found": "yes"}).status_code == 400
    # Another scope doesn't open it, and a jobs key opens nothing else.
    _, other = st.db.create_api_key("claude", ["mcp:write"])
    for path, method in (("/api/v1/jobs", "get"), ("/api/v1/jobs/isrc-fill", "post"),
                         ("/api/v1/jobs/isrc-fill/status", "get"), ("/api/v1/jobs/isrc-fill/cancel", "post")):
        assert getattr(c, method)(path).status_code == 401
        assert getattr(c, method)(path, headers={"Authorization": f"Bearer {other}"}).status_code == 401
    assert c.get("/api/v1/accounts", headers=auth).status_code == 401
    assert c.get("/api/jobs", headers=auth).status_code == 401


def test_settings_save_schedules_without_a_restart(web):
    app, st, _auth, admin, csrf = web
    assert admin.post("/api/settings/jobs", json={}).status_code == 403          # no CSRF token
    for bad in ("hourly", "weekly 03:00", "daily 25:00", "monthly 31 03:00", "weekly xyz 03:00"):
        r = admin.post("/api/settings/jobs", json={"isrc_fill_schedule": bad}, headers=csrf)
        assert r.status_code == 400 and "daily 03:00" in r.get_json()["error"]
    r = admin.post("/api/settings/jobs", headers=csrf, json={
        "isrc_fill_schedule": "weekly", "lyrics_fill_schedule": "off", "fill_retry_days": 9999, "fill_notify": True,
        "waveform_fill_schedule": " Weekly  Monday 3:05 "})
    body = r.get_json()
    jobs = {j["name"]: j for j in body["jobs"]}
    assert jobs["isrc-fill"]["schedule"] == "weekly" and jobs["isrc-fill"]["next_run"]
    assert jobs["lyrics-fill"]["next_run"] is None
    assert jobs["waveform-fill"]["schedule"] == "weekly mon 03:05" == st.config["waveform_fill_schedule"]
    assert jobs["loudness-fill"]["outcomes"][1] == ["tagged", "read from tags"]
    assert body["time_zone"]
    assert st.config["fill_retry_days"] == 365 and st.config["fill_notify"] is True


def test_a_run_cut_short_shows_as_interrupted(web):
    _app, st, _auth, admin, _csrf = web
    st.db.job_started("isrc-fill", "schedule")
    jobs = {j["name"]: j for j in admin.get("/api/jobs").get_json()["jobs"]}
    assert jobs["isrc-fill"]["last_run"]["status"] == "interrupted"


def test_isrc_review_list_is_paged(web):
    _app, st, _auth, admin, _csrf = web
    for i in range(3):
        st.db.note_isrc_lookup(_add(st.db, str(i), title=f"t{i}"), [CAND, OTHER])
    assert admin.get("/api/isrc/fill/status").get_json()["to_review"] == 3
    page = admin.get("/api/isrc/review?limit=2&offset=2").get_json()["tracks"]
    assert [t["title"] for t in page] == ["t2"] and len(page[0]["candidates"]) == 2


def test_fetching_lyrics_during_an_outage_marks_nothing(web, monkeypatch):
    _app, st, _auth, admin, csrf = web
    path = _add(st.db, "a")

    def down(*a, **k):
        raise lrclib.LookupFailed("timeout")
    monkeypatch.setattr("bpm_tagger.web.api.lyrics.fetch_lyrics", down)
    monkeypatch.setattr("bpm_tagger.web.api.lyrics._assert_in_music_dir", lambda p: None)
    r = admin.post("/api/track/lyrics/fetch", json={"file_path": path}, headers=csrf).get_json()
    assert r["ok"] is False and "didn't answer" in r["error"]
    assert st.db.get_track(path)["lyrics_status"] is None


# ── loudness and waveforms ───────────────────────────────────────────────────

def test_loudness_job_measures_what_is_missing(db, monkeypatch):
    a, b, c = _add(db, "a"), _add(db, "b"), _add(db, "c")
    db.save_loudness(c, -9.0, "measured")
    answers = {a: (-11.5, "measured"), b: (None, None)}
    monkeypatch.setattr(bulk_fill, "analyze_loudness", lambda p: answers[p])
    s = _run(bulk_fill.LOUDNESS, db, started_by="schedule")
    assert (s["total"], s["measured"], s["tagged"], s["failed"]) == (2, 1, 0, 1)
    assert db.get_track(a)["loudness_lufs"] == -11.5
    assert db.get_job_state("loudness-fill")["result"]["measured"] == 1


def test_waveform_job_builds_what_is_missing(db, monkeypatch):
    a = _add(db, "a")
    monkeypatch.setattr(bulk_fill, "compute_waveform_peaks", lambda p: '{"peaks": [1, 2]}')
    s = _run(bulk_fill.WAVEFORMS, db)
    assert (s["total"], s["filled"], s["failed"]) == (1, 1, 0)
    assert db.count_missing_waveforms() == 0 and db.get_track(a)["waveform_peaks"]


def test_jobs_api_starts_the_local_jobs(web, monkeypatch):
    app, st, auth, _admin, _csrf = web
    _add(st.db, "a")
    monkeypatch.setattr(bulk_fill, "compute_waveform_peaks", lambda p: None)
    c = app.test_client()
    assert c.post("/api/v1/jobs/waveform-fill", headers=auth).status_code == 202
    _wait(bulk_fill.WAVEFORMS)
    last = c.get("/api/v1/jobs/waveform-fill/status", headers=auth).get_json()["last_run"]
    assert last["started_by"] == "api" and last["result"]["failed"] == 1
