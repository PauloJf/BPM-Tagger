"""Waveform back-fill job: start/cancel/status.

A scan only stores waveform peaks when something will show them
(``COMPUTE_WAVEFORMS``; ``auto`` = UI on — see ``config.waveforms_enabled``), so a
library scanned headless has none. ``/api/waveform`` already recomputes a single
track on demand; this job fills every missing one up front, for people who
want them all ready before they press play.

The job itself is ``bulk_fill.WAVEFORMS``, so it can also run on a schedule or from
an API key (``web/api/jobs.py``); these routes are the Settings button.
"""

from flask import Blueprint, jsonify

from ...integrations import bulk_fill
from ..auth import _check_csrf, login_required
from ..state import state

waveform_bp = Blueprint("api_waveform", __name__)


@waveform_bp.route("/api/waveform/fill/start", methods=["POST"])
@login_required
def api_waveform_fill_start():
    _check_csrf()
    st = state()
    if not bulk_fill.WAVEFORMS.start(st.db, st.config):
        return jsonify(ok=False, error="already_running"), 409
    return jsonify(ok=True)


@waveform_bp.route("/api/waveform/fill/cancel", methods=["POST"])
@login_required
def api_waveform_fill_cancel():
    _check_csrf()
    bulk_fill.WAVEFORMS.cancel()
    return jsonify(ok=True)


@waveform_bp.route("/api/waveform/fill/status")
@login_required
def api_waveform_fill_status():
    st = state()
    s = bulk_fill.WAVEFORMS.snapshot()
    remaining = st.db.count_missing_waveforms() if st.db else 0
    return jsonify(running=s["running"], total=s["total"], done=s["done"],
                   filled=s["filled"], failed=s["failed"], remaining=remaining)
