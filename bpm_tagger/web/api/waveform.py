"""Routes of the waveform back-fill job (`integrations/bulk_fill.py`).

A scan only stores waveform peaks when something will show them
(``COMPUTE_WAVEFORMS``; ``auto`` = UI on — see ``config.waveforms_enabled``), so a
library scanned headless has none. ``/api/waveform`` already recomputes a single
track on demand; the job fills every missing one up front, for people who want
them all ready before they press play.
"""

from flask import Blueprint

from ...integrations import bulk_fill
from .jobs import add_fill_routes

waveform_bp = Blueprint("api_waveform", __name__)

add_fill_routes(waveform_bp, "waveform", bulk_fill.WAVEFORMS,
                lambda db: {"remaining": db.count_missing_waveforms()})
