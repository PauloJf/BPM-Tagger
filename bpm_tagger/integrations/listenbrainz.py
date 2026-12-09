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

Tokens are per account (docs/plans/users-and-libraries.md, D7): each play is
sent with its owner's own token, from ``account_links`` (service
``listenbrainz``). An account without an enabled token sends nothing; the shared
guest login has no account and never sends. The old install-wide token is moved
to the admin once (``migrate_global_token``).

A token is a secret: it only ever appears in the Authorization header and is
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

SERVICE = "listenbrainz"
_MIGRATED = "lb_links_migrated"

# Export progress per account: owner -> status dict.
_backfills: dict[str, dict] = {}
_backfill_lock = threading.Lock()


def _idle() -> dict:
    return {"running": False, "sent": 0, "skipped": 0, "total": 0, "error": None}


def _version() -> str:
    return str(getattr(_config, "__version__", "dev"))


def token_for(db, owner: str) -> str:
    """The owner's enabled token, or '' (no link, switched off, or the guest)."""
    if not owner or owner == "guest":
        return ""
    try:
        return db.link_secret(owner, SERVICE)
    except Exception:  # a DB hiccup must never break a scrobble
        return ""


def configured(db, owner: str) -> bool:
    return bool(token_for(db, owner))


def _note(db, owner: str, res: str) -> None:
    """Remember the last outcome on the link, for the Settings readout."""
    error = {"ok": None, "auth": "ListenBrainz refused the token.",
             "retry": "ListenBrainz could not be reached; plays wait and are retried."}.get(res)
    if res in ("ok", "auth", "retry"):
        try:
            db.note_link_result(owner, SERVICE, error)
        except Exception:
            pass


def migrate_global_token(db, cfg: dict) -> bool:
    """Once per database: move the old install-wide token (LISTENBRAINZ_TOKEN /
    settings.json) to the admin's own link. True when something was moved."""
    if db.marker_set(_MIGRATED):
        return False
    token = str(cfg.get("listenbrainz_token") or "").strip()
    moved = False
    if token and db.get_link("admin", SERVICE) is None:
        db.set_link("admin", SERVICE, secret=token, enabled=bool(cfg.get("listenbrainz_enabled")))
        moved = True
        log.info("ListenBrainz: the install-wide token now belongs to the admin account.")
        if cfg.get("listenbrainz_owners") == "all":
            log.warning("ListenBrainz: 'Whose plays' was set to all accounts, so other accounts' "
                        "plays went to the admin's ListenBrainz profile. Tokens are per account "
                        "now: each account sends only with its own token.")
    db.set_marker(_MIGRATED)
    return moved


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
    if r.status_code in (401, 403):
        return "auth", None  # bad token: keep the rows for when it is fixed
    return "retry", None     # 5xx: keep the rows for later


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
    if res in ("retry", "auth"):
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


def _flush_pending(db, owner: str, token: str, limit: int = BATCH) -> None:
    rows = db.list_lb_candidates(("pending",), owner, limit)
    if rows:
        _send_rows(db, token, rows, "import")


def submit_play(db, event_id: Optional[int]) -> bool:
    """Submit one freshly recorded play with its owner's token. Never raises.
    True when it was sent."""
    if not event_id:
        return False
    try:
        with _LOCK:
            row = _one(db, event_id)
            if row is None or row["lb_state"] is not None:
                return False
            token = token_for(db, row["owner"])
            if not token:
                return False                             # stays NULL: exportable later
            if build_listen(row) is None:
                db.set_lb_state([event_id], "skip")
                return False
            db.set_lb_state([event_id], "pending")      # claim before the network call
            res, _ = _post(token, "single", [build_listen(row)])
            _note(db, row["owner"], res)
            if res == "ok":
                db.set_lb_state([event_id], "sent")
                _flush_pending(db, row["owner"], token)  # online again: drain the outbox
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


def submit_play_async(db, event_id: Optional[int], owner: Optional[str] = None) -> None:
    """Fire-and-forget wrapper used by the request handlers. ``owner``, when the
    caller knows it, skips the thread for accounts without a token."""
    if not event_id or (owner is not None and not configured(db, owner)):
        return
    threading.Thread(target=submit_play, args=(db, event_id),
                     name="listenbrainz-submit", daemon=True).start()


def playing_now(db, track: dict, owner: str) -> None:
    """Best-effort now-playing report (Subsonic ``submission=false``), with the
    playing account's own token."""
    token = token_for(db, owner)
    if not token:
        return

    def run():
        li = build_listen({**track}, with_time=False)
        if li:
            _post(token, "playing_now", [li])

    threading.Thread(target=run, name="listenbrainz-now", daemon=True).start()


# ── Backfill ──────────────────────────────────────────────────────────────────
def backfill_status(owner: str) -> dict:
    return dict(_backfills.get(owner) or _idle())


def start_backfill(db, owner: str) -> bool:
    """Start the background export of this account's not-yet-exported plays.
    False when one is already running for it."""
    with _backfill_lock:
        cur = _backfills.get(owner)
        if cur and cur["running"]:
            return False
        _backfills[owner] = {**_idle(), "running": True}
    threading.Thread(target=run_backfill, args=(db, owner), name="listenbrainz-backfill",
                     daemon=True).start()
    return True


def run_backfill(db, owner: str) -> dict:
    """Export this account's pending + never-exported plays as ``import``
    listens, oldest first, in batches. Re-running only sends what is left."""
    st = _backfills.setdefault(owner, _idle())
    st.update(running=True, error=None, sent=0, skipped=0, total=0)
    try:
        token = token_for(db, owner)
        if not token:
            st["error"] = "ListenBrainz is not enabled or has no token."
            return backfill_status(owner)
        counts = db.count_lb(owner)
        st["total"] = counts["unsent"] + counts["pending"]
        while True:
            with _LOCK:
                rows = db.list_lb_candidates(("pending", None), owner, BATCH)
                if not rows:
                    break
                sent, skipped, ok = _send_rows(db, token, rows, "import")
            st["sent"] += sent
            st["skipped"] += skipped
            if not ok:
                st["error"] = ("ListenBrainz did not accept the request (offline, bad token "
                               "or rate limit). Run it again later.")
                break
    except Exception as exc:
        log.warning("ListenBrainz backfill failed: %s", type(exc).__name__)
        st["error"] = "Backfill failed; see the log."
    finally:
        st["running"] = False
    return backfill_status(owner)
