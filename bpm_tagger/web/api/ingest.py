"""Ingest API and its keys (step 10 of docs/plans/users-and-libraries.md).

``POST /api/v1/ingest`` takes a multipart ``file``, optional metadata fields
(title, artist, album, album_artist, track_no, disc_no, year, isrc) and an
optional ``for_owner`` (an account's username, ``player:<id>`` or ``admin``).
It authenticates with an API key that has the ``ingest`` scope, sent as
``Authorization: Bearer <key>``: no session, no CSRF token. The admin creates
and revokes keys in Settings (``/api/api-keys``); a key is shown once.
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
