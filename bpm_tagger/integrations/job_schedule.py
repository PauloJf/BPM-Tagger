"""Schedules for the bulk jobs (``bulk_fill.py``): off, daily, weekly or monthly.

One thread looks once a minute at what is due. It counts from the job's last run
as stored in the database, whoever started it, so a container that restarts
every night still gets its weekly run. A run cut short by a restart starts again
(it carries on where it was: tracks already checked are skipped), and one that
stopped because a service was down is tried again after ``RETRY_AFTER``.

Settings are read live, so a change in the UI needs no restart. The thread only
exists once a schedule is set (``ensure_started``).
"""

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Optional

from .bulk_fill import JOBS, retry_cutoff

log = logging.getLogger(__name__)

INTERVALS = {"daily": timedelta(days=1), "weekly": timedelta(days=7), "monthly": timedelta(days=30)}
SCHEDULE_KEYS = {"lyrics-fill": "lyrics_fill_schedule", "isrc-fill": "isrc_fill_schedule",
                 "loudness-fill": "loudness_fill_schedule", "waveform-fill": "waveform_fill_schedule"}
RETRY_AFTER = timedelta(hours=6)
TICK_S = 60


def schedule_of(config: dict, job: str) -> str:
    value = str(config.get(SCHEDULE_KEYS[job]) or "off").strip().lower()
    return value if value in INTERVALS else "off"


def any_scheduled(config: dict) -> bool:
    return any(schedule_of(config, job) != "off" for job in SCHEDULE_KEYS)


def next_run(config: dict, job: str, last: Optional[dict], now: Optional[datetime] = None) -> Optional[datetime]:
    """When the job is due next; None when it isn't scheduled. A time that has
    passed means "at the next tick"."""
    every = INTERVALS.get(schedule_of(config, job))
    if every is None:
        return None
    if not last or not last.get("started_at") or not last.get("finished_at"):
        return now or datetime.now(timezone.utc)     # never ran, or cut short
    if last.get("status") in ("stopped", "error"):
        return datetime.fromisoformat(last["finished_at"]) + min(RETRY_AFTER, every)
    return datetime.fromisoformat(last["started_at"]) + every


class JobScheduler(threading.Thread):
    def __init__(self, db, config: dict):
        super().__init__(daemon=True, name="JobScheduler")
        self.db, self.config = db, config
        self._halt = threading.Event()

    def stop(self) -> None:
        self._halt.set()

    def run(self) -> None:
        log.info("Job schedules: %s", ", ".join(f"{j} {schedule_of(self.config, j)}" for j in SCHEDULE_KEYS))
        while not self._halt.wait(TICK_S):
            try:
                self.tick()
            except Exception as exc:      # never let the loop die
                log.exception("Job schedule check failed: %s", exc)

    def tick(self) -> list[str]:
        """Start whatever is due; returns the names started."""
        started = []
        for name, job in JOBS.items():
            if job.running:
                continue
            now = datetime.now(timezone.utc)
            due = next_run(self.config, name, self.db.get_job_state(name), now)
            if due is not None and due <= now and job.start(
                    self.db, self.config, "schedule", retry_before=retry_cutoff(self.config)):
                started.append(name)
        return started


_lock = threading.Lock()
_scheduler: Optional[JobScheduler] = None


def ensure_started(db, config: dict) -> None:
    """Start the scheduler thread if a schedule is set and it isn't running yet."""
    global _scheduler
    if not any_scheduled(config):
        return
    with _lock:
        if _scheduler is None or not _scheduler.is_alive():
            _scheduler = JobScheduler(db, config)
            _scheduler.start()
