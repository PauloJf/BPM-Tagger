"""The cheaper versions of hot paths give the answers of the ones they replaced."""

import io
import os

import pytest

from bpm_tagger.db import BPMDatabase
from bpm_tagger.web import covers

PEAKS = '{"peaks": [0.25]}'


@pytest.fixture
def web(client, app):
    client.post("/api/login", json={"password": "s3cret"})
    st = app.extensions["state"]
    os.makedirs(st.music_dir, exist_ok=True)
    return client, st


def _add(st, name="a.mp3", bpm=120.0, data=b"\0", **kw):
    path = os.path.join(st.music_dir, name)
    with open(path, "wb") as f:
        f.write(data)
    st.db.upsert_track(path, "1:1", bpm, None, None, bpm, 0.9, "librosa", "done",
                       waveform_peaks=PEAKS, **kw)
    st.db.update_track_tags(path, {"title": name, "artist": "Ana", "album": "One",
                                   "album_artist": "Ana", "norm_artist": "ana", "norm_title": name}, "1:1")
    return path


def test_listings_leave_the_waveform_out(web):
    client, st = web
    path = _add(st)
    for url in ("/api/tracks", "/api/artist?name=Ana", "/api/album?album=One"):
        rows = client.get(url).get_json()["tracks"]
        assert len(rows) == 1 and "waveform_peaks" not in rows[0] and rows[0]["title"] == "a.mp3"
    assert "waveform_peaks" not in client.get("/api/track", query_string={"path": path}).get_json()["track"]
    assert client.get("/api/waveform", query_string={"path": path}).get_json()["peaks"] == [0.25]


def test_review_count_matches_the_full_stats(web):
    client, st = web
    a = _add(st, "a.mp3", needs_review=True)
    _add(st, "b.mp3", needs_review=True)
    _add(st, "c.mp3")
    assert st.db.count_needs_review() == st.db.get_stats()["needs_review"] == 2
    st.db.approve_track(a)
    assert st.db.count_needs_review() == client.get("/api/me").get_json()["review_count"] == 1


def test_indexes_are_replaced_on_an_existing_database(tmp_path):
    db = BPMDatabase(str(tmp_path / "t.db"))
    with db._connect() as conn:
        conn.execute("CREATE INDEX idx_path ON tracks(file_path)")
        conn.execute("CREATE INDEX idx_review ON tracks(needs_review)")
    db = BPMDatabase(str(tmp_path / "t.db"))
    with db._connect() as conn:
        names = {r[1] for r in conn.execute("PRAGMA index_list(tracks)")}
        plan = " ".join(r[3] for r in conn.execute(
            "EXPLAIN QUERY PLAN SELECT * FROM tracks WHERE status != 'deleted' "
            "ORDER BY analyzed_at DESC LIMIT 50"))
    assert not {"idx_path", "idx_review"} & names and "idx_tracks_review" in names
    assert "idx_tracks_analyzed" in plan and "TEMP B-TREE" not in plan


def test_playlist_counts_in_one_pass(web):
    _client, st = web
    a, b = _add(st, "a.mp3"), _add(st, "b.mp3", bpm=None)
    p1, p2 = st.db.add_local_playlist("P1"), st.db.add_local_playlist("P2")
    for p in (a, b):
        st.db.add_track_to_local_playlist(p1, p)
    with st.db._connect() as conn:
        conn.execute("INSERT INTO playlist_tracks (playlist_id, position, title, match_status, is_new) "
                     "VALUES (?, 9, 'gone', 'missing', 1)", (p1,))
        conn.execute("INSERT INTO playlist_tracks (playlist_id, position, title, match_status, removed_at) "
                     "VALUES (?, 10, 'old', 'have', '2026-01-01')", (p1,))
    listed = {p["id"]: p for p in st.db.list_playlists()}
    keys = ("have_count", "missing_count", "new_count", "removed_count", "indexed_count", "queued_count")
    assert [listed[p1][k] for k in keys] == [2, 1, 1, 1, 3, 0]
    assert [listed[p2][k] for k in keys] == [0] * 6
    assert {k: st.db.get_playlist(p1, with_counts=True)[k] for k in keys} == {k: listed[p1][k] for k in keys}
    assert st.db.count_run_candidates_by_playlist() == {p1: st.db.count_run_candidates(p1)} == {p1: 1}


def test_preset_counts_agree_with_the_queue_rule():
    from bpm_tagger.web.api.run import _eligible, preset_counts
    cands = [{"bpm": b} for b in (60, 80, 80, 82.5, 100, 120, 155, 160, 160, 190)]
    presets = [{"bpm": b} for b in (120, 155, 165, 180)]
    for octave in (True, False):
        assert preset_counts(cands, presets, octave, 0.1) == {
            str(p["bpm"]): len(_eligible(cands, p["bpm"], octave, 0.1)) for p in presets}


def test_stats_summary_only(web):
    client, st = web
    _add(st)
    assert client.get("/api/stats?part=summary").get_json() == {
        "summary": client.get("/api/stats").get_json()["summary"]}
    assert client.get("/api/stats?part=bpm").get_json() == {
        "bpm_distribution": client.get("/api/stats").get_json()["bpm_distribution"]}


# ── whose dislikes shape a run ───────────────────────────────────────────────

def test_a_run_drops_the_accounts_own_dislikes_not_the_admins(web, app):
    admin, st = web
    hated_by_admin, hated_by_member = _add(st, "a.mp3", 165.0), _add(st, "b.mp3", 165.0)
    csrf = {"X-CSRF-Token": admin.get("/api/me").get_json()["csrf_token"]}
    admin.post("/api/players", headers=csrf,
               json={"username": "mia", "password": "runrunrun", "role": "member"})
    member = app.test_client()
    assert member.post("/api/login", json={"username": "mia", "password": "runrunrun"}).status_code == 200
    mcsrf = {"X-CSRF-Token": member.get("/api/me").get_json()["csrf_token"]}
    pid = st.db.add_local_playlist("Shared", shared=True)
    for p in (hated_by_admin, hated_by_member):
        st.db.add_track_to_local_playlist(pid, p)
    for c, headers, path in ((admin, csrf, hated_by_admin), (member, mcsrf, hated_by_member)):
        assert c.post("/api/track/dislike", json={"path": path, "disliked": True},
                      headers=headers).status_code == 200
    for source in ("", f"&playlist={pid}"):
        paths = lambda c: [t["path"] for t in c.get("/api/run/queue?bpm=165" + source).get_json()["tracks"]]  # noqa: E731
        assert paths(admin) == [hated_by_member]
        assert paths(member) == [hated_by_admin]


# ── what /audio serves ───────────────────────────────────────────────────────

def test_audio_serves_audio_files_only(web):
    client, st = web
    path = _add(st)
    assert client.get("/audio", query_string={"path": path}).status_code == 200
    for name in ("page.html", ".env", "cover.svg"):
        other = os.path.join(st.music_dir, name)
        with open(other, "w") as f:
            f.write("<script>alert(1)</script>")
        assert client.get("/audio", query_string={"path": other}).status_code == 404


# ── sized covers ─────────────────────────────────────────────────────────────

def _jpeg(px=900):
    Image = pytest.importorskip("PIL.Image")
    out = io.BytesIO()
    Image.new("RGB", (px, px), (200, 40, 40)).save(out, format="JPEG")
    return out.getvalue()


def _px(data):
    from PIL import Image
    return max(Image.open(io.BytesIO(data)).size)


def test_track_cover_is_resized_and_falls_back_to_the_folder_image(web):
    client, st = web
    path = _add(st)
    covers._no_art.clear()
    with open(os.path.join(st.music_dir, "cover.jpg"), "wb") as f:
        f.write(_jpeg())
    small = client.get("/api/track/cover", query_string={"path": path, "size": 80})
    assert small.status_code == 200 and _px(small.data) == 96       # the next size kept
    full = client.get("/api/track/cover", query_string={"path": path})
    assert _px(full.data) == 900 and full.headers["ETag"] != small.headers["ETag"]
    again = client.get("/api/track/cover", query_string={"path": path, "size": 80},
                       headers={"If-None-Match": small.headers["ETag"]})
    assert again.status_code == 304


def test_a_cover_sent_unresized_under_load_is_not_cached(web, monkeypatch):
    import threading
    client, st = web
    path = _add(st)
    covers._no_art.clear()
    with open(os.path.join(st.music_dir, "cover.jpg"), "wb") as f:
        f.write(_jpeg())
    busy = threading.BoundedSemaphore(1)
    busy.acquire()
    monkeypatch.setattr(covers, "_render_slots", busy)
    monkeypatch.setattr(covers, "WAIT_S", 0.05)
    r = client.get("/api/track/cover", query_string={"path": path, "size": 80})
    assert _px(r.data) == 900 and r.headers["Cache-Control"] == "private, no-cache" and "ETag" not in r.headers


def test_thumbnails_wait_for_a_render_slot(web, monkeypatch):
    import threading
    client, st = web
    path = _add(st)
    covers._no_art.clear()
    with open(os.path.join(st.music_dir, "cover.jpg"), "wb") as f:
        f.write(_jpeg())
    slots = threading.BoundedSemaphore(1)
    slots.acquire()
    monkeypatch.setattr(covers, "_render_slots", slots)
    threading.Timer(0.1, slots.release).start()
    r = client.get("/api/track/cover", query_string={"path": path, "size": 80})
    assert _px(r.data) == 96 and "ETag" in r.headers


def test_artist_image_is_resized(web):
    client, st = web
    _add(st)
    with open(os.path.join(st.music_dir, "artist.jpg"), "wb") as f:
        f.write(_jpeg())
    r = client.get("/api/artist/image", query_string={"name": "Ana", "size": 300})
    assert r.status_code == 200 and _px(r.data) == 320


# ── version check ────────────────────────────────────────────────────────────

def test_version_check_asks_github_once_an_hour(web, monkeypatch):
    from bpm_tagger.web.api import media
    client, _st = web
    monkeypatch.setattr(media, "_version", {"checked": 0.0, "latest": None})
    calls = []
    monkeypatch.setattr(media.urllib.request, "urlopen",
                        lambda *a, **k: calls.append(1) or io.BytesIO(b'{"tag_name": "v9.9.9"}'))
    for _ in range(3):
        assert client.get("/api/version/check").get_json() == {"latest": "v9.9.9"}
    assert len(calls) == 1
