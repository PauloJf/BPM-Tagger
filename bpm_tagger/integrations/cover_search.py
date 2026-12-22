"""Find album covers on Deezer (keyless) for the "fill missing covers" job.

A search returns candidates; ``pick_confident`` takes one only when its album
title and artist clearly match the tracks', so the job can embed it unattended.
Anything less sure is kept for the admin to choose from (Settings → Covers).
"""

import logging

import requests
from rapidfuzz import fuzz

from ..text import normalize_artist, normalize_title
from .ratelimit import deezer_limiter

log = logging.getLogger(__name__)

SEARCH_LIMIT = 8
MATCH = 90          # rapidfuzz score both the album and the artist need


class LookupFailed(Exception):
    """Deezer did not answer (timeout, error, rate limit): not a miss."""


def _search(kind: str, query: str) -> list[dict]:
    deezer_limiter.acquire()
    try:
        resp = requests.get(f"https://api.deezer.com/search/{kind}",
                            params={"q": query, "limit": SEARCH_LIMIT}, timeout=8)
        resp.raise_for_status()
        body = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise LookupFailed(str(exc)) from exc
    if isinstance(body, dict) and body.get("error"):
        raise LookupFailed(str(body["error"]))
    return body.get("data") or []


def search(artist: str, album: str = "", title: str = "") -> list[dict]:
    """Cover candidates [{album, artist, image_url, thumb_url}], deduped. Searches
    albums when there is an album name, else the track's own album."""
    out: list[dict] = []
    seen: set[str] = set()

    def add(al: dict, artist_name: str):
        url = al.get("cover_xl") or al.get("cover_big") or ""
        if url and url not in seen:
            seen.add(url)
            out.append({"album": al.get("title", ""), "artist": artist_name,
                        "image_url": url, "thumb_url": al.get("cover_medium") or url})

    if album:
        for al in _search("album", f"{artist} {album}".strip()):
            add(al, (al.get("artist") or {}).get("name", ""))
    elif title:
        for t in _search("track", f"{artist} {title}".strip()):
            add(t.get("album") or {}, (t.get("artist") or {}).get("name", ""))
    return out


def pick_confident(candidates: list[dict], artist: str, album: str):
    """The one candidate whose album and artist both clearly match, else None.
    Several different covers that all match (a deluxe and a plain edition) are
    still a match: the first, Deezer's best, is taken."""
    if not album:
        return None
    want_album, want_artist = normalize_title(album), normalize_artist(artist)
    for c in candidates:
        if (fuzz.ratio(normalize_title(c["album"]), want_album) >= MATCH
                and fuzz.token_set_ratio(normalize_artist(c["artist"]), want_artist) >= MATCH):
            return c
    return None
