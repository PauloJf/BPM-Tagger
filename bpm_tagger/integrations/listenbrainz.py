"""Direct ListenBrainz scrobbling, independent of Navidrome.

Every real play recorded in ``play_events`` (built-in player or Subsonic
``scrobble``) can be submitted to ListenBrainz. Export state lives on the row
(``play_events.lb_state``): NULL = never exported (the backfill's input),
``pending`` = live submission failed or is in flight (the outbox, retried after
the next successful live submission and by the backfill), ``sent``, or ``skip``
(nothing submittable: no artist/title, or ListenBrainz rejected that one row).

All sending happens under one lock and re-reads the row's state inside it, so a
live submission and a backfill can never send the same play twice. Failures never
propagate to the caller: scrobbling and the local count are unaffected.

The token is a secret: it only ever appears in the Authorization header and is
never logged.
"""

import logging
import threading
import time
from datetime import datetime, timezone
from typing import Optional

import requests

from .. import config as _config

log = logging.getLogger(__name__)

API = "https://api.listenbrainz.org/1"
BATCH = 500            # ListenBrainz accepts up to 1000 listens per request
_TIMEOUT = 15
_LOCK = threading.RLock()

_backfill = {"running": False, "sent": 0, "skipped": 0, "total": 0, "error": None}
_backfill_lock = threading.Lock()


def _version() -> str:
    return str(getattr(_config, "__version__", "dev"))


def configured(cfg: dict) -> bool:
    return bool(cfg.get("listenbrainz_enabled") and str(cfg.get("listenbrainz_token", "")).strip())


def owner_filter(cfg: dict) -> Optional[str]:
    """'admin' → only the admin's plays; None → every owner."""
    return None if cfg.get("listenbrainz_owners") == "all" else "admin"


def _eligible(cfg: dict, owner: str) -> bool:
    f = owner_filter(cfg)
    return f is None or owner == f


def _headers(token: str) -> dict:
    return {"Authorization": f"Token {token.strip()}", "Content-Type": "application/json",
            "User-Agent": f"BPM-Tagger/{_version()}"}


def _epoch(iso: str) -> Optional[int]:
    try:
        dt = datetime.fromisoformat(str(iso))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def build_listen(row: dict, with_time: bool = True) -> Optional[dict]:
    """One ListenBrainz listen from a play-event row joined with its track tags;
    None when there is nothing to submit (no artist or title)."""
    artist = str(row.get("artist") or "").strip()
    title = str(row.get("title") or "").strip()
    if not (artist and title):
        return None
    info = {"submission_client": "BPM Tagger", "submission_client_version": _version()}
    if row.get("duration_ms"):
        info["duration_ms"] = int(row["duration_ms"])
    if row.get("isrc"):
        info["isrc"] = str(row["isrc"])
    for key in ("recording_mbid", "release_mbid"):
        if row.get(key):
            info[key] = str(row[key])
    meta = {"artist_name": artist, "track_name": title, "additional_info": info}
    if row.get("album"):
        meta["release_name"] = str(row["album"])
    listen = {"track_metadata": meta}
    if with_time:
        ts = _epoch(row.get("played_at"))
        if ts is None:
            return None
        listen["listened_at"] = ts
    return listen


def _post(token: str, listen_type: str, payload: list) -> tuple[str, Optional[float]]:
    """POST to submit-listens. Returns ('ok'|'rejected'|'retry', retry_after).
    'rejected' = the payload itself is invalid (4xx other than auth/rate limit)."""
    try:
        r = requests.post(f"{API}/submit-listens", headers=_headers(token), timeout=_TIMEOUT,
                          json={"listen_type": listen_type, "payload": payload})
    except requests.RequestException as exc:
        log.debug("ListenBrainz unreachable: %s", type(exc).__name__)
        return "retry", None
    if r.status_code == 200:
        return "ok", None
    if r.status_code == 429:
        try:
            return "retry", float(r.headers.get("Retry-After", ""))
        except ValueError:
            return "retry", None
    log.warning("ListenBrainz answered HTTP %s", r.status_code)
    if r.status_code in (400, 413):
        return "rejected", None
    return "retry", None  # 401 (bad token), 5xx: keep the rows for later


def validate_token(token: str) -> tuple[bool, str]:
    """(valid, user_name or error message)."""
    if not token.strip():
        return False, "No token."
    try:
        r = requests.get(f"{API}/validate-token", headers=_headers(token), timeout=_TIMEOUT)
        data = r.json()
    except (requests.RequestException, ValueError):
        return False, "Could not reach ListenBrainz."
    if data.get("valid"):
        return True, str(data.get("user_name", ""))
    return False, str(data.get("message") or "Invalid token.")


def _send_rows(db, token: str, rows: list[dict], listen_type: str) -> tuple[int, int, bool]:
    """Submit ``rows`` as one batch, falling back to row-by-row when the batch is
    rejected (so one bad row cannot block the rest). Marks states in the DB.
    Returns (sent, skipped, ok) — ok False means stop (offline / auth / rate)."""
    listens, ids = [], []
    sent = skipped = 0
    for r in rows:
        li = build_listen(r)
        if li is None:
            db.set_lb_state([r["id"]], "skip")
            skipped += 1
        else:
            listens.append(li)
            ids.append(r["id"])
    if not listens:
        return sent, skipped, True
    res, retry_after = _post(token, listen_type, listens)
    if res == "ok":
        db.set_lb_state(ids, "sent")
        return sent + len(ids), skipped, True
    if res == "retry":
        db.set_lb_state(ids, "pending")
        if retry_after:
            time.sleep(min(retry_after, 60))
        return sent, skipped, False
    if len(listens) == 1:
        db.set_lb_state(ids, "skip")
        return sent, skipped + 1, True
    for li, i in zip(listens, ids):
        res, _ = _post(token, listen_type, [li])
        if res == "ok":
            db.set_lb_state([i], "sent")
            sent += 1
        elif res == "rejected":
            db.set_lb_state([i], "skip")
            skipped += 1
        else:
            db.set_lb_state([i], "pending")
            return sent, skipped, False
    return sent, skipped, True


def _flush_pending(db, cfg: dict, limit: int = BATCH) -> None:
    rows = db.list_lb_candidates(("pending",), owner_filter(cfg), limit)
    if rows:
        _send_rows(db, str(cfg["listenbrainz_token"]), rows, "import")


def submit_play(db, cfg: dict, event_id: Optional[int]) -> bool:
    """Submit one freshly recorded play. Never raises. True when it was sent."""
    if not event_id or not configured(cfg):
        return False
    try:
        with _LOCK:
            row = _one(db, event_id)
            if row is None or row["lb_state"] is not None or not _eligible(cfg, row["owner"]):
                return False
            token = str(cfg["listenbrainz_token"])
            if build_listen(row) is None:
                db.set_lb_state([event_id], "skip")
                return False
            db.set_lb_state([event_id], "pending")      # claim before the network call
            res, _ = _post(token, "single", [build_listen(row)])
            if res == "ok":
                db.set_lb_state([event_id], "sent")
                _flush_pending(db, cfg)                  # online again: drain the outbox
                return True
            if res == "rejected":
                db.set_lb_state([event_id], "skip")
            return False
    except Exception as exc:  # never break a scrobble
        log.debug("ListenBrainz submit failed: %s", type(exc).__name__)
        return False


def _one(db, event_id: int) -> Optional[dict]:
    ev = db.get_play_event(event_id)
    if ev is None:
        return None
    t = db.get_track(ev["file_path"]) or {}
    return {**ev, "title": t.get("title"), "artist": t.get("artist"),
            "album": t.get("album"), "isrc": t.get("isrc")}


def submit_play_async(db, cfg: dict, event_id: Optional[int]) -> None:
    """Fire-and-forget wrapper used by the request handlers."""
    if event_id and configured(cfg):
        threading.Thread(target=submit_play, args=(db, dict(cfg), event_id),
                         name="listenbrainz-submit", daemon=True).start()


def playing_now(cfg: dict, track: dict, owner: str) -> None:
    """Best-effort now-playing report (Subsonic ``submission=false``)."""
    if not configured(cfg) or not _eligible(cfg, owner):
        return

    def run():
        li = build_listen({**track}, with_time=False)
        if li:
            _post(str(cfg["listenbrainz_token"]), "playing_now", [li])

    threading.Thread(target=run, name="listenbrainz-now", daemon=True).start()


# ── Backfill ──────────────────────────────────────────────────────────────────
def backfill_status() -> dict:
    return dict(_backfill)


def start_backfill(db, cfg: dict) -> bool:
    """Start the background export of every not-yet-exported play. False when
    one is already running."""
    with _backfill_lock:
        if _backfill["running"]:
            return False
        _backfill["running"] = True
    threading.Thread(target=run_backfill, args=(db, dict(cfg)), name="listenbrainz-backfill",
                     daemon=True).start()
    return True


def run_backfill(db, cfg: dict) -> dict:
    """Export pending + never-exported plays as ``import`` listens, oldest first,
    in batches. Re-running only sends what is left."""
    _backfill.update(running=True, error=None, sent=0, skipped=0, total=0)
    try:
        if not configured(cfg):
            _backfill["error"] = "ListenBrainz is not enabled or has no token."
            return backfill_status()
        owners = owner_filter(cfg)
        counts = db.count_lb(owners)
        _backfill["total"] = counts["unsent"] + counts["pending"]
        token = str(cfg["listenbrainz_token"])
        while True:
            with _LOCK:
                rows = db.list_lb_candidates(("pending", None), owners, BATCH)
                if not rows:
                    break
                sent, skipped, ok = _send_rows(db, token, rows, "import")
            _backfill["sent"] += sent
            _backfill["skipped"] += skipped
            if not ok:
                _backfill["error"] = "ListenBrainz did not accept the request (offline, bad token or rate limit). Run it again later."
                break
    except Exception as exc:
        log.warning("ListenBrainz backfill failed: %s", type(exc).__name__)
        _backfill["error"] = "Backfill failed; see the log."
    finally:
        _backfill["running"] = False
    return backfill_status()
