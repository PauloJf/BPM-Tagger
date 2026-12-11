"""Ingest API and its keys (step 10 of docs/plans/users-and-libraries.md).

``POST /api/v1/ingest`` takes a multipart ``file``, optional metadata fields
(title, artist, album, album_artist, track_no, disc_no, year, isrc) and an
optional ``for_owner`` (an account's username, ``player:<id>`` or ``admin``).
It authenticates with an API key that has the ``ingest`` scope, sent as
``Authorization: Bearer <key>``: no session, no CSRF token. The admin creates
and revokes keys in Settings (``/api/api-keys``); a key is shown once.

The same key also answers two calls that let an app such as Music Grabber
attribute music to an account without uploading anything:

* ``GET /api/v1/accounts``: who ``for_owner`` may name (username, role, owner).
* ``POST /api/v1/library-items``: add songs the pool already holds to an
  account's library, found by ``path`` (relative to the main folder), ``isrc``,
  or exact ``title`` + ``artist``. A song the account removed itself stays
  removed.
"""

import logging

from flask import Blueprint, jsonify, request, session

from ..auth import _check_csrf, login_required
from ..state import state

log = logging.getLogger(__name__)

ingest_bp = Blueprint("api_ingest", __name__)


def _bearer() -> str:
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.headers.get("X-API-Key", "").strip()


@ingest_bp.route("/api/v1/ingest", methods=["POST"])
def api_v1_ingest():
    from .. import ingest as ing
    st = state()
    key = st.db.api_key_for(_bearer(), "ingest")
    if key is None:
        return jsonify(error="unauthorized", message="Send an API key with the ingest scope."), 401
    max_mb = int(st.config.get("ingest_max_mb") or 300)
    if request.content_length and request.content_length > (max_mb + 1) * (1 << 20):
        return jsonify(error="too_large", message=f"The file is larger than {max_mb} MB."), 413
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return jsonify(error="no_file", message="Send the audio as a multipart field called file."), 400
    try:
        out = ing.ingest(st, upload.stream, upload.filename, ing.clean_meta(request.form),
                         request.form.get("for_owner"))
    except ing.IngestError as e:
        return jsonify(error=e.code, message=str(e)), e.http
    log.info("Ingest via key %r (%s)", key["name"], key["prefix"])
    return jsonify(ok=True, **out), 201


def _key_or_401():
    key = state().db.api_key_for(_bearer(), "ingest")
    if key is None:
        return None, (jsonify(error="unauthorized", message="Send an API key with the ingest scope."), 401)
    return key, None


@ingest_bp.route("/api/v1/accounts")
def api_v1_accounts():
    """The accounts ``for_owner`` may name. ``whole_pool``: the account's
    library is currently the whole pool (claims are still recorded, so they
    stay if it is narrowed later)."""
    _, err = _key_or_401()
    if err:
        return err
    from ..auth import admin_username
    db = state().db
    out = [{"owner": "admin", "username": admin_username() or "admin", "role": "admin",
            "enabled": True, "whole_pool": db.library_scope("admin") is None}]
    for p in db.list_players():
        owner = f"player:{p['id']}"
        out.append({"owner": owner, "username": p["username"], "role": p["role"],
                    "enabled": p["enabled"], "whole_pool": db.library_scope(owner) is None})
    return jsonify(accounts=out)


MAX_CLAIM = 500


def _find_song(st, item: dict):
    """The pool's song for one item, or None. ``path`` wins, then ISRC, then the
    exact normalised artist + title (no fuzzy match: a wrong song is worse than
    none). A linked copy resolves to its song."""
    import os
    db = st.db
    rel = str(item.get("path") or "").strip().lstrip("/")
    if rel:
        main = db.main_folder() if hasattr(db, "main_folder") else None
        root = os.path.realpath((main or {}).get("path") or st.config.get("music_dir") or "")
        full = os.path.realpath(os.path.join(root, rel))
        if not root or os.path.commonpath([root, full]) != root:
            return None
        row = db.get_track(full)
        if row and (row.get("status") != "deleted" or row.get("canonical_id")):
            return row
        return None
    from ...integrations.music_grabber import find_in_pool
    return find_in_pool(db, title=str(item.get("title") or "").strip(),
                        artist=str(item.get("artist") or "").strip(),
                        isrc=str(item.get("isrc") or "").strip().upper())


@ingest_bp.route("/api/v1/library-items", methods=["POST"])
def api_v1_library_items():
    """``{for_owner, tracks: [{path | isrc | title + artist}, ...]}`` (or one
    track's fields at the top level). Each track answers ``added``,
    ``whole_pool`` (the shared guest: nothing to write), ``removed_by_owner`` (the
    account took it out itself; left alone) or ``not_found`` (not in the pool,
    or not scanned yet: try again later)."""
    from .. import ingest as ing
    key, err = _key_or_401()
    if err:
        return err
    st = state()
    data = request.get_json(force=True, silent=True) or {}
    try:
        owner = ing.resolve_owner(st.db, data.get("for_owner"))
    except ing.IngestError as e:
        return jsonify(error=e.code, message=str(e)), e.http
    if not owner:
        return jsonify(error="no_owner", message="Name the account in for_owner."), 400
    items = data.get("tracks")
    if items is None:
        items = [data]
    if not isinstance(items, list) or not items:
        return jsonify(error="no_tracks", message="Send tracks: a list of {path | isrc | title + artist}."), 400
    if len(items) > MAX_CLAIM:
        return jsonify(error="too_many", message=f"At most {MAX_CLAIM} tracks at once."), 400
    results, added = [], []
    for item in items:
        if not isinstance(item, dict):
            results.append({"result": "not_found"})
            continue
        row = _find_song(st, item)
        if not row:
            results.append({"result": "not_found"})
            continue
        tid = st.db.resolve_track_ids([int(row["id"])]).get(int(row["id"])) or int(row["id"])
        out = {"track_id": tid, "file_path": row["file_path"]}
        if owner == "guest":
            out["result"] = "whole_pool"
        elif st.db.library_item_state(owner, tid) == "removed":
            out["result"] = "removed_by_owner"
        else:
            out["result"] = "added"
            added.append(tid)
        results.append(out)
    if added:
        st.db.set_library_items(owner, added, "added", via="request")
        log.info("Library items for %s via key %r: %d added", owner, key["name"], len(added))
    return jsonify(ok=True, owner=owner, results=results)


def _admin_only():
    if session.get("role") != "admin":
        return jsonify(error="forbidden"), 403
    return None


@ingest_bp.route("/api/api-keys", methods=["GET", "POST"])
@login_required
def api_keys():
    denied = _admin_only()
    if denied:
        return denied
    st = state()
    if request.method == "GET":
        from ...db.api_keys import SCOPES
        return jsonify(keys=st.db.list_api_keys(), scopes=list(SCOPES))
    _check_csrf()
    data = request.get_json(force=True, silent=True) or {}
    try:
        row, key = st.db.create_api_key(str(data.get("name") or ""), data.get("scopes") or ["ingest"],
                                        data.get("expires_in_hours"))
    except ValueError as e:
        return jsonify(error="bad_request", message=str(e)), 400
    return jsonify(key=row, secret=key), 201


@ingest_bp.route("/api/api-keys/<int:key_id>/revoke", methods=["POST"])
@login_required
def api_key_revoke(key_id: int):
    denied = _admin_only()
    if denied:
        return denied
    _check_csrf()
    if not state().db.revoke_api_key(key_id):
        return jsonify(error="not_found"), 404
    return jsonify(ok=True, keys=state().db.list_api_keys())
