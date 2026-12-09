"""Linked copies (docs/plans/users-and-libraries.md, step 4): the review list on
the Duplicates page, a manual link from a duplicate group, undo, and choosing
which copy is the song. Admin only (the Duplicates page is an admin tool)."""

import threading

from flask import Blueprint, jsonify, request, session

from ...bpm import fingerprint as fpmod
from ..auth import _check_csrf, login_required
from ..state import state

dedup_bp = Blueprint("api_dedup", __name__)

_run_lock = threading.Lock()
_last_run: dict = {}


def _admin():
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    return None


def _body() -> dict:
    return request.get_json(force=True, silent=True) or {}


@dedup_bp.route("/api/dedup")
@login_required
def api_dedup():
    if (err := _admin()):
        return err
    st = state()
    return jsonify(ok=True, copies=st.db.list_linked_copies(),
                   fingerprints={**st.db.fingerprint_counts(),
                                 "available": fpmod.available(),
                                 "enabled": bool(st.config.get("fingerprint_enabled", True))},
                   last_run=_last_run or None)


@dedup_bp.route("/api/dedup/run", methods=["POST"])
@login_required
def api_dedup_run():
    """Run the linking pass now (it also runs after every scan)."""
    if (err := _admin()):
        return err
    _check_csrf()
    st = state()
    if not _run_lock.acquire(blocking=False):
        return jsonify(ok=False, error="Linking is already running."), 409
    try:
        use_fp = fpmod.enabled(st.config) and st.db.fingerprint_counts()["left"] == 0
        res = st.db.run_linking(use_fingerprints=use_fp)
    finally:
        _run_lock.release()
    _last_run.clear()
    _last_run.update(res, fingerprints=use_fp)
    return jsonify(ok=True, **res, fingerprints=use_fp)


@dedup_bp.route("/api/dedup/link", methods=["POST"])
@login_required
def api_dedup_link():
    """Link a duplicate group by hand: ``keep`` is the song, the other
    ``paths`` become its copies. The kept copy is pinned as the song."""
    if (err := _admin()):
        return err
    _check_csrf()
    data = _body()
    db = state().db
    keep = db.track_id_for_path(str(data.get("keep") or ""))
    others = [db.track_id_for_path(str(p)) for p in data.get("paths") or [] if p != data.get("keep")]
    if keep is None or not others or None in others:
        return jsonify(ok=False, error="Unknown track."), 400
    db.make_canonical(keep, pinned=True)
    for tid in others:
        db.link_copy(tid, keep, "manual")
    return jsonify(ok=True, linked=len(others))


@dedup_bp.route("/api/dedup/unlink", methods=["POST"])
@login_required
def api_dedup_unlink():
    if (err := _admin()):
        return err
    _check_csrf()
    try:
        copy_id = int(_body().get("copy_id"))
    except (TypeError, ValueError):
        return jsonify(ok=False, error="copy_id is required."), 400
    if not state().db.unlink_copy(copy_id):
        return jsonify(ok=False, error="That track is not a linked copy."), 404
    return jsonify(ok=True)


@dedup_bp.route("/api/dedup/canonical", methods=["POST"])
@login_required
def api_dedup_canonical():
    """Make this copy the song (pinned, so later passes keep it)."""
    if (err := _admin()):
        return err
    _check_csrf()
    try:
        tid = int(_body().get("track_id"))
        state().db.make_canonical(tid, pinned=True)
    except (TypeError, ValueError):
        return jsonify(ok=False, error="track_id is required."), 400
    except LookupError as exc:
        return jsonify(ok=False, error=str(exc)), 404
    return jsonify(ok=True)
