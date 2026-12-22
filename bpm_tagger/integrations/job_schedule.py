"""Schedules for the bulk jobs (``bulk_fill.py``).

A schedule is one string per job (``<job>_fill_schedule``), in one of two shapes:

* ``daily`` / ``weekly`` / ``monthly``: counted from the job's last run, however it
  was started (every 1, 7 or 30 days).
* the same with a time, in the container's time zone (``TZ``):
  ``daily 03:00``, ``weekly mon 03:00``, ``monthly 1 03:00`` (day 1–28). The job
  runs at the first such time after its last run ended, so a manual run doesn't
  move it. A time missed while the container was down is caught up when it comes
  back.

One thread looks once a minute at what is due. It reads the last run from the
database, so a container that restarts every night still gets its weekly run. A
run cut short by a restart starts again (it carries on where it was: tracks
already done are skipped), and one that stopped because a service was down is
tried again after ``RETRY_AFTER``.

Settings are read live, so a change in the UI needs no restart. The thread only
exists once a schedule is set (``ensure_started``).
"""

import logging
import os
import re
import threading
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from typing import Optional

from .bulk_fill import JOBS, retry_cutoff

log = logging.getLogger(__name__)

INTERVALS = {"daily": timedelta(days=1), "weekly": timedelta(days=7), "monthly": timedelta(days=30)}
SCHEDULE_KEYS = {name: name.replace("-", "_") + "_schedule" for name in JOBS}   # "isrc-fill" -> "isrc_fill_schedule"
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MAX_MONTH_DAY = 28          # every month has it
RETRY_AFTER = timedelta(hours=6)
TICK_S = 60

FORMAT_HELP = ("A schedule is off, daily, weekly or monthly, optionally with a time: "
               "daily 03:00, weekly mon 03:00 or monthly 1 03:00 (day 1-28).")

_SHAPE = re.compile(r"^(daily|weekly|monthly)(?:\s+(?:(\w+)\s+)?(\d{1,2}):(\d{2}))?$")


@dataclass(frozen=True)
class Schedule:
    every: str                          # daily | weekly | monthly
    at: Optional[time] = None           # None: counted from the last run
    weekday: int = 0                    # weekly: 0 = Monday
    day: int = 1                        # monthly: day of the month

    def __str__(self) -> str:
        if self.at is None:
            return self.every
        hhmm = self.at.strftime("%H:%M")
        return {"daily": f"daily {hhmm}", "weekly": f"weekly {WEEKDAYS[self.weekday]} {hhmm}",
                "monthly": f"monthly {self.day} {hhmm}"}[self.every]


def parse(value) -> Optional[Schedule]:
    """The schedule a setting holds; None for off. ValueError when it isn't one."""
    text = " ".join(str(value or "off").strip().lower().split())
    if text in ("", "off"):
        return None
    m = _SHAPE.match(text)
    if not m:
        raise ValueError(FORMAT_HELP)
    every, extra, hh, mm = m.groups()
    if hh is None:
        return Schedule(every)
    if not (int(hh) < 24 and int(mm) < 60):
        raise ValueError(FORMAT_HELP)
    at = time(int(hh), int(mm))
    if every == "daily":
        if extra:
            raise ValueError(FORMAT_HELP)
        return Schedule(every, at)
    if every == "weekly":
        if not extra or extra[:3] not in WEEKDAYS:
            raise ValueError(FORMAT_HELP)
        return Schedule(every, at, weekday=WEEKDAYS.index(extra[:3]))
    if not extra or not extra.isdigit() or not 1 <= int(extra) <= MAX_MONTH_DAY:
        raise ValueError(FORMAT_HELP)
    return Schedule(every, at, day=int(extra))


def schedule_for(config: dict, job: str) -> Optional[Schedule]:
    """The job's schedule; None when it is off or the setting can't be read."""
    try:
        return parse(config.get(SCHEDULE_KEYS[job]))
    except ValueError:
        return None


def schedule_of(config: dict, job: str) -> str:
    """The job's schedule as a normalized string ("off" when off or unreadable)."""
    s = schedule_for(config, job)
    return str(s) if s else "off"


def any_scheduled(config: dict) -> bool:
    return any(schedule_for(config, job) for job in SCHEDULE_KEYS)


def local_zone() -> tzinfo:
    """The container's time zone: ``TZ`` when it names one, else the system's."""
    name = os.environ.get("TZ", "").strip()
    if name:
        try:
            from zoneinfo import ZoneInfo
            return ZoneInfo(name)
        except Exception:
            pass
    return datetime.now().astimezone().tzinfo or timezone.utc


def zone_name() -> str:
    return os.environ.get("TZ", "").strip() or datetime.now().astimezone().tzname() or "UTC"


def next_slot(s: Schedule, after: datetime, zone: Optional[tzinfo] = None) -> datetime:
    """The first time after ``after`` that a timed schedule names, in UTC."""
    zone = zone or local_zone()
    local = after.astimezone(zone)

    def at(d: date) -> datetime:
        return datetime.combine(d, s.at, tzinfo=zone)

    if s.every == "daily":
        slot = at(local.date())
        if slot <= local:
            slot = at(local.date() + timedelta(days=1))
    elif s.every == "weekly":
        slot = at(local.date() + timedelta(days=(s.weekday - local.weekday()) % 7))
        if slot <= local:
            slot = at(slot.date() + timedelta(days=7))
    else:
        slot = at(local.date().replace(day=s.day))
        if slot <= local:
            y, m = (local.year + 1, 1) if local.month == 12 else (local.year, local.month + 1)
            slot = at(date(y, m, s.day))
    return slot.astimezone(timezone.utc)


def next_run(config: dict, job: str, last: Optional[dict], now: Optional[datetime] = None,
             zone: Optional[tzinfo] = None) -> Optional[datetime]:
    """When the job is due next; None when it isn't scheduled. A time that has
    passed means "at the next tick"."""
    s = schedule_for(config, job)
    if s is None:
        return None
    now = now or datetime.now(timezone.utc)
    every = INTERVALS[s.every]
    if last and last.get("started_at") and not last.get("finished_at"):
        return now                                      # cut short by a restart
    failed = bool(last) and last.get("status") in ("stopped", "error")
    if s.at is None:
        if not last or not last.get("started_at"):
            return now                                  # never ran
        if failed:
            return datetime.fromisoformat(last["finished_at"]) + min(RETRY_AFTER, every)
        return datetime.fromisoformat(last["started_at"]) + every
    # Timed: the first slot after the last run ended (a run still going at a slot
    # covers it). Never ran: the next slot from now.
    ended = datetime.fromisoformat(last["finished_at"]) if last and last.get("finished_at") else now
    slot = next_slot(s, ended, zone)
    return min(slot, ended + RETRY_AFTER) if failed else slot


class JobScheduler(threading.Thread):
    def __init__(self, db, config: dict):
        super().__init__(daemon=True, name="JobScheduler")
        self.db, self.config = db, config
        self._halt = threading.Event()

    def stop(self) -> None:
        self._halt.set()

    def run(self) -> None:
        log.info("Job schedules (%s): %s", zone_name(),
                 ", ".join(f"{j} {schedule_of(self.config, j)}" for j in SCHEDULE_KEYS))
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
