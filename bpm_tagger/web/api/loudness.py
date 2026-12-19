"""Loudness endpoints: the bulk back-fill job + a single-track re-measure.

New scans measure loudness inline (scanner → `analyze_loudness`), so the back-fill
exists for libraries scanned before the feature landed, or with it off: it walks
every track with no `loudness_lufs` yet and measures it. The job itself is
``bulk_fill.LOUDNESS``, so it can also run on a schedule or from an API key
(``web/api/jobs.py``); these routes are the Settings button.
"""

import logging
from pathlib import Path

from flask import Blueprint, jsonify, request

from ...activity import track as track_activity
from ...bpm.loudness import analyze_loudness
from ...integrations import bulk_fill
from ..auth import _check_csrf, login_required
from ..state import _assert_in_music_dir, state

log = logging.getLogger(__name__)

loudness_bp = Blueprint("api_loudness", __name__)


@loudness_bp.route("/api/loudness/fill/start", methods=["POST"])
@login_required
def api_loudness_fill_start():
    _check_csrf()
    st = state()
    if not bulk_fill.LOUDNESS.start(st.db, st.config):
        return jsonify(ok=False, error="already_running"), 409
    return jsonify(ok=True)


@loudness_bp.route("/api/loudness/fill/cancel", methods=["POST"])
@login_required
def api_loudness_fill_cancel():
    _check_csrf()
    bulk_fill.LOUDNESS.cancel()
    return jsonify(ok=True)


@loudness_bp.route("/api/loudness/fill/status")
@login_required
def api_loudness_fill_status():
    st = state()
    s = bulk_fill.LOUDNESS.snapshot()
    remaining = st.db.count_unmeasured_loudness() if st.db else 0
    return jsonify(running=s["running"], total=s["total"], done=s["done"], measured=s["measured"],
                   tagged=s["tagged"], failed=s["failed"], remaining=remaining)


@loudness_bp.route("/api/track/loudness/measure", methods=["POST"])
@login_required
def api_track_loudness_measure():
    """Force a fresh measurement for one track, ignoring any ReplayGain tag.

    The per-track escape hatch for a value that looks wrong — e.g. a file whose
    RG1-era tag read a few LU off the real gated loudness.
    """
    _check_csrf()
    st = state()
    path = (request.get_json(force=True, silent=True) or {}).get("file_path", "")
    if not path:
        return jsonify(ok=False, error="file_path required"), 400
    _assert_in_music_dir(path)
    if not st.db.get_track(path):
        return jsonify(ok=False, error="not found"), 404
    with track_activity(f"loudness:{path}", f"Measuring loudness of {Path(path).name}"):
        lufs, source = analyze_loudness(path, prefer_tag=False)
    if lufs is None:
        return jsonify(ok=False, error="Could not measure this file's loudness."), 500
    st.db.save_loudness(path, lufs, source)
    log.info("UI: measured loudness for %s → %.2f LUFS", Path(path).name, lufs)
    return jsonify(ok=True, loudness_lufs=lufs, loudness_source=source)
