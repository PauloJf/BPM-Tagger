"""Music folders: Settings → Library → Folders (docs/plans/users-and-libraries.md,
step 3). Reading the list is open to every signed-in role (the Library page's
folder filter); changing it is admin-only."""

import os

from flask import Blueprint, jsonify, request, session

from ..auth import _check_csrf, login_required
from ..state import state

folders_bp = Blueprint("api_folders", __name__)


def _view(f: dict) -> dict:
    return {"id": f["id"], "name": f["name"], "path": f["path"], "is_main": bool(f["is_main"]),
            "enabled": bool(f["enabled"]), "online": bool(f["online"]),
            "tracks": f.get("tracks", 0), "from_env": f["id"] == 1}


def _admin():
    if session.get("role") != "admin":
        return jsonify(ok=False, error="Forbidden."), 403
    return None


def _after_change():
    from ..subsonic.dirs import _roots_cache
    _roots_cache.clear()   # folder views pick the change up at once


@folders_bp.route("/api/folders")
@login_required
def api_folders():
    rows = state().db.list_folders()
    if session.get("role") != "admin":   # members: names for the filter, no paths
        return jsonify(ok=True, folders=[{"id": f["id"], "name": f["name"]}
                                         for f in rows if f["enabled"]])
    return jsonify(ok=True, folders=[_view(f) for f in rows])


@folders_bp.route("/api/folders", methods=["POST"])
@login_required
def api_folders_add():
    if (err := _admin()):
        return err
    _check_csrf()
    data = request.get_json(force=True, silent=True) or {}
    try:
        f = state().db.add_folder(data.get("name", ""), data.get("path", ""))
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    _after_change()
    return jsonify(ok=True, folder=_view({**f, "tracks": 0}),
                   hint="Run a scan to add its files. Watch mode starts watching it within a minute.")


@folders_bp.route("/api/folders/<int:folder_id>", methods=["POST"])
@login_required
def api_folders_update(folder_id: int):
    if (err := _admin()):
        return err
    _check_csrf()
    data = request.get_json(force=True, silent=True) or {}
    db = state().db
    try:
        if "name" in data:
            db.rename_folder(folder_id, data["name"])
        if data.get("enabled") is not None:
            db.set_folder_enabled(folder_id, bool(data["enabled"]))
        if data.get("main"):
            db.set_main_folder(folder_id)
    except LookupError as exc:
        return jsonify(ok=False, error=str(exc)), 404
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    _after_change()
    row = next((f for f in db.list_folders() if f["id"] == folder_id), None)
    return jsonify(ok=True, folder=_view(row) if row else None)


@folders_bp.route("/api/folders/<int:folder_id>/forget", methods=["POST"])
@login_required
def api_folders_forget(folder_id: int):
    """Final: the folder goes and its tracks become ordinary missing files (their
    plays stay in the history). Files on disk are never touched."""
    if (err := _admin()):
        return err
    _check_csrf()
    data = request.get_json(force=True, silent=True) or {}
    if data.get("confirm") is not True:
        return jsonify(ok=False, error="Confirm to forget this folder."), 400
    try:
        n = state().db.forget_folder(folder_id)
    except LookupError as exc:
        return jsonify(ok=False, error=str(exc)), 404
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    _after_change()
    return jsonify(ok=True, tracks=n)


@folders_bp.route("/api/folders/check")
@login_required
def api_folders_check():
    """Does this path exist on the server? (the add form's live hint)"""
    if (err := _admin()):
        return err
    path = request.args.get("path", "").strip()
    return jsonify(ok=True, exists=bool(path) and os.path.isabs(path) and os.path.isdir(path))
