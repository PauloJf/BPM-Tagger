"""One poll for "what is the app doing in the background?" (the sidebar's activity list).

The scan has its own card (``/api/progress``). This lists everything else that can run
for a while: the bulk fills (``integrations/bulk_fill.py``) and the Navidrome syncs,
which register in ``bpm_tagger.activity``.
Admin-only: it is not on the player allowlist.
"""

from flask import Blueprint, jsonify

from ... import activity
from ...integrations.bulk_fill import JOBS
from ..auth import login_required

activity_bp = Blueprint("api_activity", __name__)


def _fills() -> list[dict]:
    return [{"id": name.removesuffix("-fill"), "label": job.activity, "done": f["done"],
             "total": f["total"] or None}     # None: still counting, show no bar
            for name, job in JOBS.items() if (f := job.snapshot())["running"]]


@activity_bp.route("/api/activity")
@login_required
def api_activity():
    items = _fills() + [{"id": a["id"], "label": a["label"], "done": None, "total": None}
                        for a in activity.snapshot()]
    return jsonify(items=items)
