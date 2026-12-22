"""Bookmarks, internet radio and the old ``search`` call.

* **Bookmarks** are per account: a saved position (and comment) in one song.
  A song that later leaves the account's scope drops out of ``getBookmarks``.
* **Internet radio stations** are one list shared by every account. The server
  only stores it: apps play ``streamUrl`` straight from the station, so no
  audio passes through here. Only the admin may change the list.
* **search** (Subsonic 1.x) answers older clients; ``search2``/``search3`` are
  the current calls.
"""

from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlparse

from flask import request

from . import ids, views
from .envelope import E_GENERIC, E_NOT_FOUND, SubsonicError, ok
from .handlers import _int, _require_admin, _req, _song_or_404, _songs

MAX_URL = 2000
MAX_NAME = 200


# ── Bookmarks ─────────────────────────────────────────────────────────────────

def _bookmark_track_id(raw: str) -> int:
    tid = ids.parse_song_id(raw)
    if tid is None:
        raise SubsonicError(E_NOT_FOUND, "Bookmarks can only be set on songs.")
    return tid


def get_bookmarks(st, who):
    marks = st.db.list_subsonic_bookmarks(who.owner)
    visible = st.db.subsonic_tracks_by_ids([m["track_id"] for m in marks], who.scope)
    out = []
    for m in marks:
        track = visible.get(m["track_id"])
        if not track:
            continue
        out.append({
            "position": m["position_ms"] or 0, "username": who.username,
            "comment": m.get("comment") or None,
            "created": views.iso(m.get("created_at")),
            "changed": views.iso(m.get("changed_at")),
            "entry": _songs(st, who, [track])[0],
        })
    return ok(bookmarks={"bookmark": out})


def create_bookmark(st, who):
    track = _song_or_404(st, who, _req("id"))
    try:
        position = int(_req("position"))
    except ValueError:
        raise SubsonicError(E_GENERIC, "position must be a number of milliseconds.")
    st.db.save_subsonic_bookmark(who.owner, track["id"], position,
                                 request.values.get("comment"))
    return ok()


def delete_bookmark(st, who):
    st.db.delete_subsonic_bookmark(who.owner, _bookmark_track_id(_req("id")))
    return ok()


# ── Internet radio ────────────────────────────────────────────────────────────

def _station_view(row: dict) -> dict:
    return {"id": str(row["id"]), "name": row["name"], "streamUrl": row["stream_url"],
            "homePageUrl": row.get("home_page_url") or None}


def _http_url(raw: Optional[str], name: str, required: bool) -> Optional[str]:
    url = (raw or "").strip()
    if not url:
        if required:
            _req(name)          # raises the standard "missing parameter" error
        return None
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or len(url) > MAX_URL:
        raise SubsonicError(E_GENERIC, f"{name} must be an http(s) address.")
    return url


def _station_fields() -> tuple[str, str, Optional[str]]:
    name = _req("name").strip()[:MAX_NAME]
    stream = _http_url(request.values.get("streamUrl"), "streamUrl", required=True)
    # The spec spells it homepageUrl; accept the response's spelling too.
    home = _http_url(request.values.get("homepageUrl") or request.values.get("homePageUrl"),
                     "homepageUrl", required=False)
    return name, stream, home


def _station_or_404(st, raw: str) -> dict:
    row = st.db.get_radio_station(int(raw)) if raw.isdigit() else None
    if not row:
        raise SubsonicError(E_NOT_FOUND, "Radio station not found.")
    return row


def get_internet_radio_stations(st, who):
    return ok(internetRadioStations={
        "internetRadioStation": [_station_view(r) for r in st.db.list_radio_stations()]})


def create_internet_radio_station(st, who):
    _require_admin(who, "Only the admin can change radio stations.")
    st.db.add_radio_station(*_station_fields())
    return ok()


def update_internet_radio_station(st, who):
    _require_admin(who, "Only the admin can change radio stations.")
    row = _station_or_404(st, _req("id"))
    st.db.update_radio_station(row["id"], *_station_fields())
    return ok()


def delete_internet_radio_station(st, who):
    _require_admin(who, "Only the admin can change radio stations.")
    row = _station_or_404(st, _req("id"))
    st.db.delete_radio_station(row["id"])
    return ok()


# ── search (Subsonic 1.x) ─────────────────────────────────────────────────────

def search(st, who):
    fields = {k: (request.values.get(k) or "").strip()
              for k in ("artist", "album", "title", "any")}
    newer = None
    ms = request.values.get("newerThan")
    if ms and ms.lstrip("-").isdigit():
        newer = datetime.fromtimestamp(int(ms) / 1000, timezone.utc).isoformat()
    count, offset = _int("count", 20, 0, 1000), _int("offset", 0, 0, 10_000_000)
    rows, total = st.db.subsonic_search_v1(fields, newer, count, offset, who.scope)
    return ok(searchResult={"offset": offset, "totalHits": total,
                            "match": _songs(st, who, rows)})


METHODS = {
    "getBookmarks": get_bookmarks, "createBookmark": create_bookmark,
    "deleteBookmark": delete_bookmark,
    "getInternetRadioStations": get_internet_radio_stations,
    "createInternetRadioStation": create_internet_radio_station,
    "updateInternetRadioStation": update_internet_radio_station,
    "deleteInternetRadioStation": delete_internet_radio_station,
    "search": search,
}
