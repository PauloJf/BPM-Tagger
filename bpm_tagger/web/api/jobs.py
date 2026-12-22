"""The bulk jobs and their schedules.

* ``GET /api/jobs`` and ``POST /api/settings/jobs``: the Settings card (admin session).
* ``/api/v1/jobs``: the same jobs for scripts (cron, n8n, Home Assistant…), with an
  API key that has the ``jobs`` scope. Such a key can start, watch and cancel these
  jobs and nothing else. No session, no CSRF token.
"""

import logging

from flask import Blueprint, jsonify, request

from ...config import save_settings
from ...integrations import bulk_fill, job_schedule
from ..auth import _check_csrf, login_required
from ..state import state
from .ingest import _bearer

log = logging.getLogger(__name__)

jobs_bp = Blueprint("api_jobs", __name__)

# The longest "look again after" the settings take, in days.
MAX_RETRY_DAYS = 365


def job_view(st, name: str) -> dict:
    """One job: live counters, its last run, its schedule."""
    job = bulk_fill.JOBS[name]
    live = job.snapshot()
    last = st.db.get_job_state(name)
    due = job_schedule.next_run(st.config, name, last)
    if last:
        # Still "running" in the database but not here: a restart cut it short.
        status = "interrupted" if last["status"] == "running" and not live["running"] else last["status"]
        last = {"started_at": last["started_at"], "finished_at": last["finished_at"],
                "started_by": last["started_by"], "status": status, "result": last["result"]}
    return {"name": name, "label": job.label, "running": live.pop("running"), "progress": live,
            "last_run": last, "schedule": job_schedule.schedule_of(st.config, name),
            "next_run": due.isoformat() if due else None}


def add_fill_routes(bp, kind: str, job, extra=None) -> None:
    """The three routes behind a job's own Settings card:
    ``/api/<kind>/fill/{start,cancel,status}``. ``extra(db)`` adds to the status."""

    @bp.route(f"/api/{kind}/fill/start", methods=["POST"], endpoint=f"api_{kind}_fill_start")
    @login_required
    def start():
        _check_csrf()
        st = state()
        body = request.get_json(force=True, silent=True)
        retry = isinstance(body, dict) and bool(body.get("retry_not_found"))
        if not job.start(st.db, st.config, retry_not_found=retry):
            return jsonify(ok=False, error="already_running"), 409
        return jsonify(ok=True)

    @bp.route(f"/api/{kind}/fill/cancel", methods=["POST"], endpoint=f"api_{kind}_fill_cancel")
    @login_required
    def cancel():
        _check_csrf()
        job.cancel()
        return jsonify(ok=True)

    @bp.route(f"/api/{kind}/fill/status", endpoint=f"api_{kind}_fill_status")
    @login_required
    def status():
        return jsonify(**job.snapshot(), **(extra(state().db) if extra else {}))


# ── Settings (admin session) ─────────────────────────────────────────────────

@jobs_bp.route("/api/jobs")
@login_required
def api_jobs():
    st = state()
    return jsonify(jobs=[job_view(st, n) for n in bulk_fill.JOBS])


@jobs_bp.route("/api/settings/jobs", methods=["POST"])
@login_required
def api_settings_jobs():
    """Save the schedules; they apply at once, no restart."""
    _check_csrf()
    st = state()
    data = request.get_json(force=True, silent=True) or {}
    updates: dict = {}
    for key in job_schedule.SCHEDULE_KEYS.values():
        if key in data:
            value = str(data[key]).strip().lower()
            if value != "off" and value not in job_schedule.INTERVALS:
                return jsonify(ok=False, error="A schedule is off, daily, weekly or monthly."), 400
            updates[key] = value
    if "fill_retry_days" in data:
        try:
            updates["fill_retry_days"] = max(0, min(MAX_RETRY_DAYS, int(data["fill_retry_days"])))
        except (TypeError, ValueError):
            return jsonify(ok=False, error="Enter a number of days (0 = never)."), 400
    if "fill_notify" in data:
        updates["fill_notify"] = bool(data["fill_notify"])
    st.config.update(updates)
    save_settings(st.settings_path, updates)
    job_schedule.ensure_started(st.db, st.config)
    return jsonify(ok=True, jobs=[job_view(st, n) for n in bulk_fill.JOBS])


# ── API keys ─────────────────────────────────────────────────────────────────

def _gate(name=None):
    """(the key, None) when the request may go on, else (None, response)."""
    key = state().db.api_key_for(_bearer(), "jobs")
    if key is None:
        return None, (jsonify(error="unauthorized", message="Send an API key with the jobs scope."),
                      401, {"WWW-Authenticate": 'Bearer realm="bpm-tagger"'})
    if name is not None and name not in bulk_fill.JOBS:
        return None, (jsonify(error="unknown_job",
                              message=f"No job called {name!r}; GET /api/v1/jobs lists them."), 404)
    return key, None


@jobs_bp.route("/api/v1/jobs", methods=["GET"])
def api_v1_jobs():
    _key, denied = _gate()
    if denied:
        return denied
    return jsonify(jobs=[job_view(state(), n) for n in bulk_fill.JOBS])


@jobs_bp.route("/api/v1/jobs/<name>", methods=["POST"])
def api_v1_job_start(name: str):
    """Start a job: 202, or 409 when it is already running. Body (optional):
    ``{"retry_not_found": true}`` also looks again at earlier misses."""
    key, denied = _gate(name)
    if denied:
        return denied
    body = request.get_json(force=True, silent=True) if request.get_data().strip() else {}
    if not isinstance(body, dict) or not isinstance(body.get("retry_not_found", False), bool):
        return jsonify(error="bad_request",
                       message="Send a JSON object; retry_not_found is true or false."), 400
    st = state()
    if not bulk_fill.JOBS[name].start(st.db, st.config, "api",
                                      retry_not_found=body.get("retry_not_found", False)):
        return jsonify(error="already_running", message=f"{name} is already running."), 409
    log.info("Job %s started via key %r (%s)", name, key["name"], key["prefix"])
    return jsonify(ok=True, name=name), 202


@jobs_bp.route("/api/v1/jobs/<name>/status", methods=["GET"])
def api_v1_job_status(name: str):
    _key, denied = _gate(name)
    return denied or jsonify(job_view(state(), name))


@jobs_bp.route("/api/v1/jobs/<name>/cancel", methods=["POST"])
def api_v1_job_cancel(name: str):
    """Ask a running job to stop after the track it is on."""
    _key, denied = _gate(name)
    if denied:
        return denied
    bulk_fill.JOBS[name].cancel()
    return jsonify(ok=True, name=name)
