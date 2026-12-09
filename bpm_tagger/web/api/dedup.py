"""Linked copies (docs/plans/users-and-libraries.md, step 4): the review list on
the Duplicates page, a manual link from a duplicate group, undo, and choosing
which copy is the song. Admin only (the Duplicates page is an admin tool)."""

import threading

from flask import Blueprint, jsonify, request, session

from ... import hooks
from ...bpm import fingerprint as fpmod
from .. import dedup_workbench as wb
from ..auth import _check_csrf, login_required
from ..state import _assert_in_music_dir, state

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


# -- the workbench (step 7): actions that move files ------------------------------
def _tid(value):
    """A track id from an id or a library path."""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        pass
    _assert_in_music_dir(str(value))
    return state().db.track_id_for_path(str(value))


def _row(m: dict) -> dict:
    return {"id": m["id"], "file_path": m["file_path"], "title": m.get("title"),
            "artist": m.get("artist")}


def _changed():
    try:
        hooks.library_changed(state().config)
    except Exception:
        pass


@dedup_bp.route("/api/dedup/compare")
@login_required
def api_dedup_compare():
    if (err := _admin()):
        return err
    ids = [_tid(v) for v in request.args.getlist("id") + request.args.getlist("path")]
    return jsonify(ok=True, files=wb.compare(state().db, [i for i in ids if i]))


@dedup_bp.route("/api/dedup/keep", methods=["POST"])
@login_required
def api_dedup_keep():
    """Keep one file as the song and trash the other copies. ``link`` adds
    files from a possible-duplicate group (linked first). ``dry_run`` answers
    what would happen and changes nothing."""
    if (err := _admin()):
        return err
    _check_csrf()
    data = _body()
    keep = _tid(data.get("keep"))
    links = [_tid(v) for v in data.get("link") or []]
    if keep is None or None in links:
        return jsonify(ok=False, error="Unknown track."), 400
    links = [i for i in links if i != keep]
    st = state()
    try:
        if data.get("dry_run"):
            plan = wb.plan_keep(st.db, keep, links)
            return jsonify(ok=True, dry_run=True, **plan["summary"],
                           trash=[_row(m) for m in plan["trash"]],
                           locked_files=[_row(m) for m in plan["locked"]])
        res = wb.do_keep(st, keep, links)
    except LookupError as exc:
        return jsonify(ok=False, error=str(exc)), 404
    _changed()
    return jsonify(ok=True, **res)


@dedup_bp.route("/api/dedup/consolidate", methods=["POST"])
@login_required
def api_dedup_consolidate():
    """Move the song's file into the main folder (path template)."""
    if (err := _admin()):
        return err
    _check_csrf()
    data = _body()
    tid = _tid(data.get("track_id") or data.get("path"))
    if tid is None:
        return jsonify(ok=False, error="Unknown track."), 400
    st = state()
    try:
        if data.get("dry_run"):
            plan = wb.plan_consolidate(st, tid)
            return jsonify(ok=True, dry_run=True, **plan["summary"],
                           from_path=plan["song"]["file_path"], to=plan["to"])
        res = wb.do_consolidate(st, tid)
    except LookupError as exc:
        return jsonify(ok=False, error=str(exc)), 404
    except (ValueError, OSError) as exc:
        return jsonify(ok=False, error=str(exc)), 400
    _changed()
    return jsonify(ok=True, **res)


@dedup_bp.route("/api/dedup/cleanup", methods=["POST"])
@login_required
def api_dedup_cleanup():
    """Keep the song's file in every linked group and trash the copies."""
    if (err := _admin()):
        return err
    _check_csrf()
    st = state()
    if _body().get("dry_run"):
        return jsonify(ok=True, dry_run=True, **wb.plan_cleanup(st.db)["summary"])
    res = wb.do_cleanup(st)
    _changed()
    return jsonify(ok=True, **res)


@dedup_bp.route("/api/dedup/trash")
@login_required
def api_dedup_trash():
    """Files the app moved to the trash, newest first (each one restorable)."""
    if (err := _admin()):
        return err
    return jsonify(ok=True, items=state().db.list_trash_items())


@dedup_bp.route("/api/dedup/trash/restore", methods=["POST"])
@login_required
def api_dedup_restore():
    if (err := _admin()):
        return err
    _check_csrf()
    try:
        res = wb.restore(state(), int(_body().get("id")))
    except (TypeError, ValueError):
        return jsonify(ok=False, error="id is required."), 400
    except LookupError as exc:
        return jsonify(ok=False, error=str(exc)), 404
    except FileExistsError as exc:
        return jsonify(ok=False, error=str(exc)), 409
    _changed()
    return jsonify(ok=True, **res)
