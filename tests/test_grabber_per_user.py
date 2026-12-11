"""Step 9 of docs/plans/users-and-libraries.md: the Music Grabber flow per
account. The pool is checked before anything is requested, and a finished
request joins the library of every account that asked for it."""

import os
import sqlite3

from test_music_grabber_link import _account, _admin, _missing_rows, fake, linked, make_app  # noqa: F401

from bpm_tagger.integrations import music_grabber as mg
from bpm_tagger.text import normalize_artist, normalize_title


def _add_track(db_path, path, title, artist, isrc=None):
    conn = sqlite3.connect(db_path)
    tid = conn.execute(
        "INSERT INTO tracks (file_path, title, artist, norm_artist, norm_title, isrc, status) "
        "VALUES (?, ?, ?, ?, ?, ?, 'done')",
        (path, title, artist, normalize_artist(artist), normalize_title(title), isrc)).lastrowid
    conn.commit()
    conn.close()
    return tid


def _library_items(db_path, owner):
    conn = sqlite3.connect(db_path)
    rows = conn.execute("SELECT track_id, state, via FROM library_items WHERE owner = ?", (owner,)).fetchall()
    conn.close()
    return rows


def _owner(client):
    name = client.get("/api/me").get_json()["username"]
    conn = sqlite3.connect(client.application.extensions["state"].db.db_path)
    (pid,) = conn.execute("SELECT id FROM players WHERE username = ?", (name,)).fetchone()
    conn.close()
    return f"player:{pid}"


def test_a_song_already_in_the_pool_is_added_not_requested(make_app, linked, fake):  # noqa: F811
    app = make_app(linked)
    admin, acsrf = _admin(app)
    m, mcsrf = _account(app, admin, acsrf, "ana", "member")
    tid = _add_track(linked["db_path"], f"{linked['music_dir']}/A/x.mp3", "Song (Remastered)", "Band feat. X")
    r = m.post("/api/grabber/request", json={"dz_id": "77", "title": "Song", "artist": "Band"}, headers=mcsrf)
    assert r.status_code == 200
    state = r.get_json()["requests"]["dz:77"]
    assert state["status"] == "in_pool" and state["active"] is False
    assert [c for c in fake.calls if c[0] == "POST"] == []
    assert _library_items(linked["db_path"], _owner(m)) == [(tid, "added", "request")]


def test_isrc_finds_the_pool_copy_and_marks_the_playlist_row(make_app, linked, fake):  # noqa: F811
    app = make_app(linked)
    c, csrf = _admin(app)
    [pt] = _missing_rows(linked["db_path"], 1)          # row 0 carries ISRC GBAAA0000000
    path = f"{linked['music_dir']}/Other/name.mp3"
    _add_track(linked["db_path"], path, "Different title", "Someone", isrc="GBAAA0000000")
    r = c.post("/api/grabber/request", json={"playlist_track_ids": [pt]}, headers=csrf)
    assert r.get_json()["requests"][f"pt:{pt}"]["status"] == "in_pool"
    assert fake.calls == []
    conn = sqlite3.connect(linked["db_path"])
    row = conn.execute("SELECT match_status, matched_file_path FROM playlist_tracks WHERE id=?", (pt,)).fetchone()
    conn.close()
    assert row == ("have", path)
    # The admin's own library records it too (it matters once they narrow it).
    assert [(r[1], r[2]) for r in _library_items(linked["db_path"], "admin")] == [("added", "request")]


def test_a_finished_request_joins_every_requesters_library_once(make_app, linked, fake):  # noqa: F811
    app = make_app(linked)
    admin, acsrf = _admin(app)
    ana, acs = _account(app, admin, acsrf, "ana", "member")
    bo, bcs = _account(app, admin, acsrf, "bo", "member")
    ana.post("/api/grabber/request", json={"dz_id": "5", "title": "New", "artist": "Act"}, headers=acs)
    bo.post("/api/grabber/request", json={"dz_id": "5", "title": "New", "artist": "Act"}, headers=bcs)
    assert len([c for c in fake.calls if c[0] == "POST"]) == 1      # in flight: not sent twice
    full = os.path.realpath(os.path.join(linked["music_dir"], "Act", "New.mp3"))
    tid = _add_track(linked["db_path"], full, "New", "Act")
    fake.items[1].update(status="done", path="Act/New.mp3")
    st = app.extensions["state"]
    assert mg.refresh_active(st.db, st.config) == 1
    for client in (ana, bo):
        assert _library_items(linked["db_path"], _owner(client)) == [(tid, "added", "request")]
    # Ana removes it; settling again never puts it back.
    st.db.set_library_items(_owner(ana), [tid], "removed")
    mg.refresh(st.db, st.config, ["dz:5"], force=True)
    assert mg.refresh_active(st.db, st.config) == 0
    assert _library_items(linked["db_path"], _owner(ana)) == [(tid, "removed", "manual")]
    # A third account asking for a finished ref just gets it.
    cy, ccs = _account(app, admin, acsrf, "cy", "member")
    r = cy.post("/api/grabber/request", json={"dz_id": "5"}, headers=ccs)
    assert r.get_json()["requests"]["dz:5"]["status"] == "done"
    assert _library_items(linked["db_path"], _owner(cy)) == [(tid, "added", "request")]
    assert len([c for c in fake.calls if c[0] == "POST"]) == 1


def test_no_pool_hit_on_a_different_song(make_app, linked, fake):  # noqa: F811
    app = make_app(linked)
    c, csrf = _admin(app)
    _add_track(linked["db_path"], f"{linked['music_dir']}/A/x.mp3", "Song", "Other Band")
    r = c.post("/api/grabber/request", json={"dz_id": "8", "title": "Song", "artist": "Band"}, headers=csrf)
    assert r.get_json()["requests"]["dz:8"]["status"] == "pending"
    assert len([x for x in fake.calls if x[0] == "POST"]) == 1
